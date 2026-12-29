"""preflight_execute over a faked chain: the static checks and how the
simulation result becomes findings."""

from unittest.mock import MagicMock

import pytest
import requests
from _multicall import decode_aggregate3, is_aggregate3, multicall_aware
from eth_abi import decode, encode
from eth_utils import function_signature_to_4byte_selector, to_checksum_address
from hexbytes import HexBytes

import ipor_fusion.preflight as preflight_module
from ipor_fusion import (
    AaveV3SupplyFuse,
    AccessManager,
    BalanceFuse,
    ExecutePreflightError,
    PlasmaVault,
    SimulatedCallResult,
    build_execute_preflight_json,
    parse_execute_actions,
    preflight_execute,
)
from ipor_fusion.errors import (
    ContractRevertError,
    MalformedRpcResponseError,
    RpcMethodUnavailableError,
    RpcResponseError,
    RpcTimeoutError,
    SimulationError,
)
from ipor_fusion.readers.hypercore import (
    CORE_USER_EXISTS_PRECOMPILE,
    HYPEREVM_CHAIN_ID,
    L1_BLOCK_NUMBER_PRECOMPILE,
)
from ipor_fusion.types import (
    Amount,
    ChainId,
    FuseAddress,
    MarketId,
    PlasmaVaultAddress,
)

VAULT = PlasmaVaultAddress(to_checksum_address("0x" + "11" * 20))
MANAGER = to_checksum_address("0x" + "22" * 20)
SENDER = to_checksum_address("0x" + "33" * 20)
ASSET = to_checksum_address("0x" + "44" * 20)
FUSE = FuseAddress(to_checksum_address("0x" + "55" * 20))
STRANGER = FuseAddress(to_checksum_address("0x" + "66" * 20))
BLOCK = 1234
BASE = ChainId(8453)


def _sel(signature: str) -> bytes:
    return function_signature_to_4byte_selector(signature)


NOW = 50_000


def _sub_calls(call) -> list[tuple[str, bytes]]:
    """The (target, calldata) pairs one ctx.call carried, unpacking Multicall3."""
    to, data = call.args[0], bytes(call.args[1])
    return decode_aggregate3(data) if is_aggregate3(to, data) else [(to, data)]


def _ctx(
    *,
    immediate=True,
    delay=0,
    fuses=(FUSE,),
    markets=None,
    graph=None,
    scheduled=0,
    chain_id=BASE,
):
    markets = {FUSE: 1} if markets is None else markets
    graph = graph or {}

    def handler(to: str, data: bytes) -> bytes:
        selector = bytes(data[:4])
        if selector == _sel("getAccessManagerAddress()"):
            return encode(["address"], [MANAGER])
        if selector == _sel("getFuses()"):
            return encode(["address[]"], [list(fuses)])
        if selector == _sel("MARKET_ID()"):
            if to not in markets:
                raise ContractRevertError("execution reverted")
            return encode(["uint256"], [markets[to]])
        if selector == _sel("canCall(address,address,bytes4)"):
            return encode(["bool", "uint32"], [immediate, delay])
        if selector == _sel("getDependencyBalanceGraph(uint256)"):
            (market,) = decode(["uint256"], data[4:])
            return encode(["uint256[]"], [graph.get(market, [])])
        if selector == _sel("getSchedule(bytes32)"):
            (operation,) = decode(["bytes32"], data[4:])
            expected = AccessManager.hash_operation(
                SENDER, VAULT, PlasmaVault(VAULT).execute([_supply()]).calldata
            )
            return encode(["uint48"], [scheduled if operation == expected else 0])
        raise AssertionError(f"unexpected call to {to}: 0x{selector.hex()}")

    ctx = MagicMock()
    ctx.default_block = BLOCK
    ctx.chain_id = chain_id
    ctx.at_block.return_value = ctx
    ctx.call.side_effect = multicall_aware(handler)
    ctx.rpc.get_block.return_value = {"number": BLOCK, "timestamp": NOW}
    return ctx


@pytest.fixture(autouse=True)
def _no_fuse_whitelist(monkeypatch):
    # The whitelist check has its own tests (test_fuse_whitelist.py); here the
    # chain publishes none, so no registry download happens.
    monkeypatch.setattr(preflight_module, "fuse_whitelist_for_chain", lambda _: None)


@pytest.fixture(autouse=True)
def _balance_fuses(monkeypatch):
    monkeypatch.setattr(
        PlasmaVault,
        "read_balance_fuses",
        lambda self, ctx: [BalanceFuse(market_id=MarketId(1), fuse=FUSE)],
    )


def _supply(fuse: FuseAddress = FUSE):
    return AaveV3SupplyFuse(fuse).supply(asset=ASSET, amount=Amount(10))


def test_a_clean_batch_passes_the_static_checks():
    result = preflight_execute(
        _ctx(), VAULT, [_supply()], sender=SENDER, simulate=False
    )

    assert result.verdict == "warning"
    assert result.block_number == BLOCK
    (skipped,) = result.findings
    assert (skipped.check, skipped.severity) == ("simulation_skipped", "warning")
    assert skipped.message == "the batch was not simulated: only the static checks ran"
    assert result.simulation is None
    (action,) = result.actions
    assert (action.registered, action.market_id) == (True, 1)
    assert "AaveV3SupplyFuse" in action.candidates
    result.raise_for_failure()


@pytest.mark.parametrize(
    ("delay", "scheduled", "message"),
    [
        (3600, 0, "no ready schedule exists"),
        (3600, NOW + 1, f"scheduled for {NOW + 1}, after this block"),
        (0, 0, "may not call execute"),
    ],
)
def test_the_sender_must_be_allowed_now(delay, scheduled, message):
    result = preflight_execute(
        _ctx(immediate=False, delay=delay, scheduled=scheduled),
        VAULT,
        [_supply()],
        sender=SENDER,
        simulate=False,
    )
    assert [f.check for f in result.findings] == [
        "execute_permission",
        "simulation_skipped",
    ]
    assert message in result.findings[0].message
    with pytest.raises(ExecutePreflightError, match=message):
        result.raise_for_failure()


def test_a_ready_scheduled_operation_may_be_executed_directly():
    result = preflight_execute(
        _ctx(immediate=False, delay=3600, scheduled=NOW),
        VAULT,
        [_supply()],
        sender=SENDER,
        simulate=False,
    )
    assert [f.check for f in result.findings] == ["simulation_skipped"]
    assert result.scheduled_at == NOW
    assert build_execute_preflight_json(result)["execute_scheduled_at"] == NOW


def test_market_zero_needs_no_balance_fuse():
    result = preflight_execute(
        _ctx(markets={FUSE: 0}), VAULT, [_supply()], sender=SENDER, simulate=False
    )
    assert [f.check for f in result.findings] == ["simulation_skipped"]


def test_dependency_markets_need_balance_fuses_once_each():
    graph = {1: [2, 0], 2: [3, 1], 3: [2]}
    result = preflight_execute(
        _ctx(graph=graph), VAULT, [_supply()], sender=SENDER, simulate=False
    )
    assert [f.message for f in result.findings if f.check != "simulation_skipped"] == [
        "market 2, a balance dependency of market 1, has no balance fuse;"
        " execute reverts AddressEmptyCode after the actions",
        "market 3, a balance dependency of market 1, has no balance fuse;"
        " execute reverts AddressEmptyCode after the actions",
    ]
    assert result.findings[-1].check == "simulation_skipped"


def test_market_zero_is_never_followed_in_the_dependency_graph():
    ctx = _ctx(graph={1: [0], 0: [2]})
    result = preflight_execute(ctx, VAULT, [_supply()], sender=SENDER, simulate=False)
    assert [f.check for f in result.findings] == ["simulation_skipped"]
    graph_reads = [
        data
        for call in ctx.call.call_args_list
        for _, data in _sub_calls(call)
        if data[:4] == _sel("getDependencyBalanceGraph(uint256)")
    ]
    assert graph_reads == [
        _sel("getDependencyBalanceGraph(uint256)") + encode(["uint256"], [1])
    ]


def test_an_unregistered_fuse_without_market_or_balance_fuse_is_critical():
    ctx = _ctx(markets={FUSE: 1, STRANGER: 7})
    result = preflight_execute(
        ctx, VAULT, [_supply(), _supply(STRANGER)], sender=SENDER, simulate=False
    )
    assert [f.check for f in result.findings] == [
        "fuse_not_registered",
        "no_balance_fuse",
        "simulation_skipped",
    ]
    assert all(
        "action 1" in f.message
        for f in result.findings
        if f.check != "simulation_skipped"
    )
    assert result.verdict == "critical"

    unreadable = preflight_execute(
        _ctx(markets={}), VAULT, [_supply()], sender=SENDER, simulate=False
    )
    assert [f.check for f in unreadable.findings] == [
        "fuse_market_unreadable",
        "simulation_skipped",
    ]


class _FakeObservation:
    def __init__(self, value):
        self._value = value

    @property
    def value(self):
        if self._value is None:
            raise SimulationError("observation failed: reverted", label=None)
        return self._value


class _FakeSimulator:
    outcome = MagicMock(success=True, revert_reason=None, gas_used=210_000)
    values = [Amount(100), Amount(110)]

    def __init__(self, rpc, *, vault, alpha, block):
        assert (vault, alpha, block) == (VAULT, SENDER, BLOCK)
        self._values = list(self.values)

    def observe(self, call, *, label):
        assert call == PlasmaVault(VAULT).total_assets()
        expected = "before" if len(self._values) == 2 else "after"
        assert label == f"totalAssets {expected}"
        return _FakeObservation(self._values.pop(0))

    def execute(self, actions):
        assert actions == [_supply()]

    def run(self):
        return self.outcome


@pytest.mark.parametrize("named", ["finalized", "safe", "0x" + "ab" * 32, "latest"])
def test_the_block_the_context_names_is_resolved_and_pinned(monkeypatch, named):
    monkeypatch.setattr(preflight_module, "simulate_v1_probe_error", lambda rpc: None)
    monkeypatch.setattr(preflight_module, "VaultSimulator", _FakeSimulator)
    ctx = _ctx()
    ctx.default_block = named

    result = preflight_execute(ctx, VAULT, [_supply()], sender=SENDER)

    ctx.rpc.get_block.assert_called_once_with(named)
    ctx.at_block.assert_called_once_with(BLOCK)
    # _FakeSimulator asserts it was built with block=BLOCK: the simulation
    # runs on top of the resolved block, not the latest.
    assert result.block_number == BLOCK


def test_the_simulation_reports_total_assets_and_a_revert(monkeypatch):
    monkeypatch.setattr(preflight_module, "simulate_v1_probe_error", lambda rpc: None)
    monkeypatch.setattr(preflight_module, "VaultSimulator", _FakeSimulator)

    passed = preflight_execute(_ctx(), VAULT, [_supply()], sender=SENDER)
    assert passed.simulation is not None
    assert passed.simulation.total_assets_after == 110
    assert passed.verdict == "ok"

    monkeypatch.setattr(
        _FakeSimulator,
        "outcome",
        MagicMock(success=False, revert_reason="UnsupportedFuse()", gas_used=1),
    )
    failed = preflight_execute(_ctx(), VAULT, [_supply()], sender=SENDER)
    assert [f.check for f in failed.findings] == ["simulation_failed"]
    assert "UnsupportedFuse()" in failed.findings[0].message
    document = build_execute_preflight_json(failed)
    assert document["verdict"] == "critical"
    assert document["simulation"] is not None
    assert document["simulation"]["revert_reason"] == "UnsupportedFuse()"


def _run_with_total_assets(monkeypatch, before, after, actions=1, **kwargs):
    monkeypatch.setattr(preflight_module, "simulate_v1_probe_error", lambda rpc: None)
    monkeypatch.setattr(preflight_module, "VaultSimulator", _FakeSimulator)
    monkeypatch.setattr(_FakeSimulator, "values", [before, after])
    batch = [_supply()] * actions

    def execute(self, queued):
        assert queued == batch

    monkeypatch.setattr(_FakeSimulator, "execute", execute)
    return preflight_execute(_ctx(), VAULT, batch, sender=SENDER, **kwargs)


@pytest.mark.parametrize(
    ("before", "after", "bps", "actions"),
    [
        (1000, 1001, 0, 1),  # a rise
        (1000, 1000, 0, 1),  # no change
        (100_000, 99_000, 100, 1),  # exactly at the tolerance
        (1_000_000, 999_990, 0, 1),  # exactly at the rounding allowance of one action
        (50_000, 49_995, 0, 1),  # exactly at the cap of 1 bps of totalAssets
        (1000, 1, 10_000, 1),  # the top tolerance flags no drop
        (0, 0, 0, 1),
    ],
)
def test_total_assets_within_the_tolerance_add_no_finding(
    monkeypatch, before, after, bps, actions
):
    result = _run_with_total_assets(
        monkeypatch,
        Amount(before),
        Amount(after),
        actions=actions,
        max_total_assets_drop_bps=bps,
    )
    assert result.findings == ()
    assert result.verdict == "ok"


@pytest.mark.parametrize(
    ("before", "after", "kwargs"),
    [
        (1_000_000, 999_989, {}),  # the default: one raw unit over the allowance
        (100_000, 98_999, {"max_total_assets_drop_bps": 100}),
    ],
)
def test_a_total_assets_drop_over_the_tolerance_is_a_warning(
    monkeypatch, before, after, kwargs
):
    bps = kwargs.get("max_total_assets_drop_bps", 0)
    result = _run_with_total_assets(
        monkeypatch, Amount(before), Amount(after), **kwargs
    )
    ((check, severity, message),) = [
        (f.check, f.severity, f.message) for f in result.findings
    ]
    assert (check, severity) == ("total_assets_dropped", "warning")
    assert f"from {before} to {after} (by {before - after} raw units" in message
    assert f"tolerance of {bps} bps" in message
    assert "a loss accrued before the batch" in message
    assert "gains accrued before it offset a loss" in message
    assert result.verdict == "warning"


@pytest.mark.parametrize(("after", "warns"), [(999_980, False), (999_979, True)])
def test_the_rounding_allowance_grows_with_the_batch(monkeypatch, after, warns):
    result = _run_with_total_assets(
        monkeypatch, Amount(1_000_000), Amount(after), actions=2
    )
    assert [f.check for f in result.findings] == (
        ["total_assets_dropped"] if warns else []
    )
    if warns:
        assert "rounding allowance of 20 raw units" in result.findings[0].message


@pytest.mark.parametrize(
    ("before", "after", "allowance"), [(50_000, 49_994, 5), (10, 0, 0)]
)
def test_the_rounding_allowance_is_at_most_1_bps(monkeypatch, before, after, allowance):
    result = _run_with_total_assets(monkeypatch, Amount(before), Amount(after))
    (finding,) = result.findings
    assert finding.check == "total_assets_dropped"
    assert (
        f"rounding allowance of {allowance} raw units"
        " (10 per action, at most 1 bps of totalAssets)"
    ) in finding.message


@pytest.mark.parametrize(
    ("before", "after"), [(None, Amount(10)), (Amount(10), None), (None, None)]
)
def test_an_unreadable_total_assets_is_a_warning(monkeypatch, before, after):
    result = _run_with_total_assets(monkeypatch, before, after)
    ((check, severity, message),) = [
        (f.check, f.severity, f.message) for f in result.findings
    ]
    assert (check, severity) == ("total_assets_unreadable", "warning")
    assert "the drop was not checked" in message


@pytest.mark.parametrize("values", [[Amount(1000), Amount(1)], [None, None]])
@pytest.mark.parametrize(
    ("hypercore", "check"),
    [(False, "simulation_failed"), (True, "simulation_inconclusive")],
)
def test_a_reverted_run_is_not_judged_by_its_total_assets(
    monkeypatch, values, hypercore, check
):
    monkeypatch.setattr(_FakeSimulator, "values", values)
    execute = _PRECOMPILE_REVERT if hypercore else _reverted("UnsupportedFuse()")
    result = _failed_run(monkeypatch, execute)
    assert [f.check for f in result.findings] == [check]


@pytest.mark.parametrize(
    ("bps", "error"),
    [
        (-1, ValueError),
        (10_001, ValueError),
        (True, TypeError),
        (1.5, TypeError),
        ("5", TypeError),
    ],
)
def test_an_invalid_drop_tolerance_raises_before_any_read(bps, error):
    ctx = _ctx()
    with pytest.raises(error, match="max_total_assets_drop_bps"):
        preflight_execute(
            ctx, VAULT, [_supply()], sender=SENDER, max_total_assets_drop_bps=bps
        )
    ctx.call.assert_not_called()
    ctx.rpc.get_block.assert_not_called()


def _reverted(
    signature: str, *args: object, label: str | None = None
) -> SimulatedCallResult:
    types = signature[signature.index("(") + 1 : -1].split(",") if args else []
    return SimulatedCallResult(
        label=label,
        success=False,
        return_data=HexBytes(_sel(signature) + encode(types, list(args))),
        gas_used=1,
        error=None,
        logs=[],
    )


_PROBE_ANSWER = HexBytes(encode(["uint64"], [123]))
_PRECOMPILE_REVERT = _reverted(
    "HyperCorePrecompileFailed(address)", CORE_USER_EXISTS_PRECOMPILE
)
_PRECOMPILE_REVERT_REASON = f"HyperCorePrecompileFailed({CORE_USER_EXISTS_PRECOMPILE})"


def _checks(result) -> list[tuple[str, str]]:
    return [(f.check, f.severity) for f in result.findings]


def _failed_run(
    monkeypatch,
    execute: SimulatedCallResult,
    after: SimulatedCallResult | None = None,
    probe: HexBytes | Exception = _PROBE_ANSWER,
    ctx: MagicMock | None = None,
):
    """A run whose execute reverts, as `SimulationResult` reports it: the
    execute's revert reason, and every failed call in queue order. ``ctx``
    defaults to a HyperEVM context; ``probe`` is what the precompile probe's
    eth_call answers or raises."""
    monkeypatch.setattr(preflight_module, "simulate_v1_probe_error", lambda rpc: None)
    monkeypatch.setattr(preflight_module, "VaultSimulator", _FakeSimulator)
    monkeypatch.setattr(
        _FakeSimulator,
        "outcome",
        MagicMock(
            success=False,
            revert_reason=execute.revert_reason,
            gas_used=1,
            failed_calls=[execute] if after is None else [execute, after],
        ),
    )
    if ctx is None:
        ctx = _ctx(chain_id=HYPEREVM_CHAIN_ID)
    if isinstance(probe, Exception):
        ctx.rpc.call.side_effect = probe
    else:
        ctx.rpc.call.return_value = probe
    return preflight_execute(ctx, VAULT, [_supply()], sender=SENDER)


def test_a_hypercore_precompile_revert_is_an_inconclusive_warning(monkeypatch):
    result = _failed_run(monkeypatch, _PRECOMPILE_REVERT)
    assert _checks(result) == [("simulation_inconclusive", "warning")]
    message = result.findings[0].message
    assert _PRECOMPILE_REVERT_REASON in message
    assert "a read that fails on its input reverts the same way" in message
    assert result.verdict == "warning"
    assert result.simulation is not None
    assert not result.simulation.success


def test_another_revert_on_hyperevm_is_critical_without_a_probe(monkeypatch):
    ctx = _ctx(chain_id=HYPEREVM_CHAIN_ID)
    result = _failed_run(monkeypatch, _reverted("UnsupportedFuse()"), ctx=ctx)
    assert _checks(result) == [("simulation_failed", "critical")]
    ctx.rpc.call.assert_not_called()


def test_the_precompile_probe_reads_the_l1_block_number_under_the_read_gas(
    monkeypatch,
):
    ctx = _ctx(chain_id=HYPEREVM_CHAIN_ID)
    _failed_run(monkeypatch, _PRECOMPILE_REVERT, ctx=ctx)
    ctx.rpc.call.assert_called_once_with(
        # the intrinsic 21000, then HyperCoreLib.PRECOMPILE_GAS for the read
        {"to": L1_BLOCK_NUMBER_PRECOMPILE, "data": b"", "gas": 21_000 + 100_000},
        # at the head, not the base block: a node refuses older precompile reads
        block="latest",
    )


@pytest.mark.parametrize(
    "probe",
    [
        HexBytes(b""),
        ContractRevertError("execution reverted"),
        # HyperEVM's answer to a probe its precompile ran out of gas in
        RpcResponseError(
            "{'code': -32003, 'message': 'out of gas: gas exhausted during"
            " precompiled contract execution: 21500'}",
            -32000,
        ),
        RpcResponseError("Out of gas", -32000),
        HexBytes(b"\x01" * 5),
        HexBytes(b"\xff" * 32),
        HexBytes(encode(["uint64"], [123]) + b"\x00" * 32),
    ],
    ids=[
        "empty",
        "reverted",
        "out-of-gas",
        "out-of-gas-capitalized",
        "short",
        "not-a-uint64",
        "trailing-bytes",
    ],
)
def test_a_precompile_revert_is_critical_when_the_probe_gets_no_answer(
    monkeypatch, probe
):
    result = _failed_run(monkeypatch, _PRECOMPILE_REVERT, probe=probe)
    assert _checks(result) == [("simulation_failed", "critical")]
    assert _PRECOMPILE_REVERT_REASON in result.findings[0].message
    assert "do not answer an eth_call" in result.findings[0].message


@pytest.mark.parametrize(
    ("probe", "error"),
    [
        (
            RpcResponseError("rate limited, https://rpc.example/?key=secret", -32000),
            "RpcResponseError",
        ),
        (requests.ConnectionError("connection reset"), "ConnectionError"),
        (MalformedRpcResponseError("not JSON-RPC"), "MalformedRpcResponseError"),
        (OSError("socket closed"), "OSError"),
    ],
    ids=["rpc-error", "transport", "bad-response", "os-error"],
)
def test_a_precompile_revert_is_critical_when_the_probe_cannot_run(
    monkeypatch, probe, error
):
    result = _failed_run(monkeypatch, _PRECOMPILE_REVERT, probe=probe)
    assert _checks(result) == [("simulation_failed", "critical")]
    (finding,) = result.findings
    assert f"probe of the HyperCore precompiles could not run ({error})" in (
        finding.message
    )
    assert "do not answer" not in finding.message
    assert "secret" not in finding.message


def test_a_hypercore_precompile_revert_off_hyperevm_is_critical(monkeypatch):
    ctx = _ctx(chain_id=BASE)
    result = _failed_run(monkeypatch, _PRECOMPILE_REVERT, ctx=ctx)
    ctx.rpc.call.assert_not_called()
    assert _checks(result) == [("simulation_failed", "critical")]
    assert _PRECOMPILE_REVERT_REASON in result.findings[0].message
    assert result.verdict == "critical"


def test_a_precompile_revert_outside_the_execute_leaves_its_revert_critical(
    monkeypatch,
):
    result = _failed_run(
        monkeypatch,
        _reverted("UnsupportedFuse()"),
        after=_reverted(
            "HyperCorePrecompileFailed(address)",
            CORE_USER_EXISTS_PRECOMPILE,
            label="totalAssets after",
        ),
    )
    assert _checks(result) == [("simulation_failed", "critical")]
    assert "UnsupportedFuse()" in result.findings[0].message


def test_a_precompile_revert_of_a_read_alone_leaves_total_assets_unreadable(
    monkeypatch,
):
    # The execute succeeds, so the run does; only the read after it reverts.
    after = _reverted(
        "HyperCorePrecompileFailed(address)",
        CORE_USER_EXISTS_PRECOMPILE,
        label="totalAssets after",
    )
    monkeypatch.setattr(preflight_module, "simulate_v1_probe_error", lambda rpc: None)
    monkeypatch.setattr(preflight_module, "VaultSimulator", _FakeSimulator)
    monkeypatch.setattr(_FakeSimulator, "values", [Amount(100), None])
    monkeypatch.setattr(
        _FakeSimulator,
        "outcome",
        MagicMock(success=True, revert_reason=None, gas_used=1, failed_calls=[after]),
    )
    ctx = _ctx(chain_id=HYPEREVM_CHAIN_ID)
    result = preflight_execute(ctx, VAULT, [_supply()], sender=SENDER)
    assert _checks(result) == [("total_assets_unreadable", "warning")]
    ctx.rpc.call.assert_not_called()


def test_another_custom_error_stays_a_critical_failure(monkeypatch):
    result = _failed_run(monkeypatch, _reverted("HyperCorePriceOverflow(uint64)", 7))
    assert [(f.check, f.severity) for f in result.findings] == [
        ("simulation_failed", "critical")
    ]
    assert "HyperCorePriceOverflow(7)" in result.findings[0].message


def test_no_simulate_v1_is_a_warning_not_a_failure(monkeypatch):
    ctx = _ctx()
    ctx.rpc.request.side_effect = RpcMethodUnavailableError("no such method", -32601)
    result = preflight_execute(ctx, VAULT, [_supply()], sender=SENDER)
    assert result.simulation is None
    assert [(f.check, f.severity) for f in result.findings] == [
        ("simulation_unavailable", "warning")
    ]
    assert result.verdict == "warning"


_KEYED_URL = "https://rpc.example/?key=secret"


@pytest.mark.parametrize(
    ("error", "said"),
    [
        (
            RpcMethodUnavailableError(f"no such method {_KEYED_URL}", -32601),
            "the provider does not support eth_simulateV1",
        ),
        (
            RpcResponseError(f"rate limited {_KEYED_URL}", -32005),
            "probe failed (RpcResponseError, code -32005)",
        ),
        (
            RpcTimeoutError(f"request timed out {_KEYED_URL}", -32603),
            "probe failed (RpcTimeoutError, code -32603)",
        ),
        (
            MalformedRpcResponseError(f"not JSON {_KEYED_URL}"),
            "probe failed (MalformedRpcResponseError)",
        ),
    ],
    ids=["method-not-found", "rate-limit", "timeout", "malformed"],
)
def test_the_unavailable_simulation_claims_only_what_the_node_said(error, said):
    ctx = _ctx()
    ctx.rpc.request.side_effect = error
    result = preflight_execute(ctx, VAULT, [_supply()], sender=SENDER)

    assert result.simulation is None
    assert _checks(result) == [("simulation_unavailable", "warning")]
    (finding,) = result.findings
    assert said in finding.message
    assert "the batch was not run" in finding.message
    assert ("does not support" in finding.message) == (
        error.__class__ is RpcMethodUnavailableError
    )
    assert "secret" not in finding.message


def _simulated(return_data: bytes) -> dict[str, str]:
    return {"status": "0x1", "gasUsed": "0x1", "returnData": "0x" + return_data.hex()}


_TOTAL = encode(["uint256"], [1000])


@pytest.mark.parametrize("bad", [b"", b"\x01" * 5], ids=["empty", "undecodable"])
@pytest.mark.parametrize("broken", ["before", "after", "both"])
def test_a_successful_total_assets_read_without_a_value_is_a_warning(broken, bad):
    before = bad if broken != "after" else _TOTAL
    after = bad if broken != "before" else _TOTAL
    ctx = _ctx()
    calls = [_simulated(before), _simulated(b""), _simulated(after)]
    ctx.rpc.request.side_effect = [[], [{"calls": calls}]]

    result = preflight_execute(ctx, VAULT, [_supply()], sender=SENDER)

    assert _checks(result) == [("total_assets_unreadable", "warning")]
    assert result.simulation is not None
    assert result.simulation.success
    assert result.simulation.total_assets_before == (
        1000 if broken == "after" else None
    )
    assert result.simulation.total_assets_after == (
        1000 if broken == "before" else None
    )


@pytest.mark.parametrize("empty", [list, lambda: iter([])], ids=["list", "iterator"])
def test_an_empty_batch_is_rejected(empty):
    with pytest.raises(ValueError, match="at least one action"):
        preflight_execute(_ctx(), VAULT, empty(), sender=SENDER)


def test_a_generator_of_actions_is_checked_like_a_list():
    actions = [_supply(), _supply(STRANGER)]
    from_list, from_generator = (
        preflight_execute(
            _ctx(markets={FUSE: 1, STRANGER: 7}),
            VAULT,
            batch,
            sender=SENDER,
            simulate=False,
        )
        for batch in (actions, (action for action in actions))
    )
    assert from_generator == from_list
    assert from_generator.verdict == "critical"


def test_execute_calldata_parses_from_hex_or_bytes():
    calldata = PlasmaVault(VAULT).execute([_supply()]).calldata
    assert parse_execute_actions(calldata) == [_supply()]
    assert parse_execute_actions(" 0x" + calldata.hex() + "\n") == [_supply()]
    with pytest.raises(ValueError, match="not hex"):
        parse_execute_actions("0xzz")
    claims = calldata.replace(calldata[:4], _sel("claimRewards((address,bytes)[])"), 1)
    with pytest.raises(ValueError, match="not a PlasmaVault.execute call"):
        parse_execute_actions(claims)
    with pytest.raises(ValueError, match="not canonically encoded"):
        parse_execute_actions(calldata + b"\x00")
