"""Empty simulated blocks keep their overrides. A block with no calls is not
sent to ``eth_simulateV1``, so whatever was set on it (a funded address, a
time shift) folds into the next block that is sent: an address funded before
``next_block`` must still be funded when it first acts."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from eth_abi import encode
from eth_utils import function_signature_to_4byte_selector
from web3 import Web3

from ipor_fusion import FuseAction, SimulationRunError, VaultSimulator
from ipor_fusion.core.contract import Call

VAULT = Web3.to_checksum_address("0x" + "11" * 20)
ALPHA = Web3.to_checksum_address("0x" + "22" * 20)
PAYER = Web3.to_checksum_address("0x" + "33" * 20)
BASELINE = 1_790_000_000


class RecordingProvider:
    def __init__(self) -> None:
        self.payloads: list = []

    def make_request(self, method, params):
        assert method == "eth_simulateV1"
        self.payloads.append(params)
        calls = [c for block in params[0]["blockStateCalls"] for c in block["calls"]]
        ok = {"status": "0x1", "returnData": "0x", "gasUsed": "0x0", "logs": []}
        return {"result": [{"calls": [dict(ok) for _ in calls]}]}


def _simulator() -> tuple[VaultSimulator, RecordingProvider]:
    web3 = MagicMock()
    web3.provider = RecordingProvider()
    web3.eth.get_block.return_value = {"timestamp": BASELINE}
    return VaultSimulator(web3, vault=VAULT, alpha=ALPHA, block=100), web3.provider


def _read() -> Call:
    return Call(to=VAULT, data=b"\x00" * 4, output_types=["uint256"])


def _sent_blocks(provider: RecordingProvider) -> list[dict]:
    return provider.payloads[0][0]["blockStateCalls"]


def test_run_rejects_missing_call_result():
    sim, provider = _simulator()
    sim.observe(_read())
    provider.make_request = MagicMock(return_value={"result": [{"calls": []}]})

    with pytest.raises(
        SimulationRunError,
        match="eth_simulateV1 returned 0 call results for 1 queued calls",
    ):
        sim.run()


def test_run_reports_a_provider_error_as_a_run_error():
    sim, provider = _simulator()
    sim.observe(_read())
    provider.make_request = MagicMock(return_value={"error": {"code": -32601}})

    with pytest.raises(SimulationRunError, match="eth_simulateV1 failed"):
        sim.run()


def test_overrides_on_an_empty_block_fold_into_the_next_sent_block():
    sim, provider = _simulator()
    sim.with_state_override(PAYER, balance=hex(10**18))
    sim.next_block(time_shift_seconds=60)
    sim.observe(_read())
    sim.run()
    (entry,) = _sent_blocks(provider)
    assert entry["stateOverrides"] == {PAYER: {"balance": hex(10**18)}}
    assert entry["blockOverrides"] == {"time": hex(BASELINE + 60)}


def test_the_sent_block_wins_and_addresses_merge():
    sim, provider = _simulator()
    sim.with_state_override(PAYER, balance=hex(1), nonce=hex(7))
    sim.with_block_time_shift(10)
    sim.next_block(time_shift_seconds=60)
    sim.with_state_override(PAYER, balance=hex(2))
    sim.observe(_read())
    sim.run()
    (entry,) = _sent_blocks(provider)
    assert entry["stateOverrides"] == {PAYER: {"balance": hex(2), "nonce": hex(7)}}
    assert entry["blockOverrides"] == {"time": hex(BASELINE + 10 + 60)}


STORAGE_A = "0x" + "01" * 32
STORAGE_B = "0x" + "02" * 32
VALUE_A = "0x" + "0a" * 32
VALUE_B = "0x" + "0b" * 32


@pytest.mark.parametrize(
    ("earlier", "later", "expected"),
    [
        (
            {"stateDiff": {STORAGE_A: VALUE_A}},
            {"stateDiff": {STORAGE_B: VALUE_B}},
            {"stateDiff": {STORAGE_A: VALUE_A, STORAGE_B: VALUE_B}},
        ),
        (
            {"state": {STORAGE_A: VALUE_A}},
            {"stateDiff": {STORAGE_B: VALUE_B}},
            {"state": {STORAGE_A: VALUE_A, STORAGE_B: VALUE_B}},
        ),
        (
            {"stateDiff": {STORAGE_A: VALUE_A}},
            {"state": {STORAGE_B: VALUE_B}},
            {"state": {STORAGE_B: VALUE_B}},
        ),
        (
            {"state": {STORAGE_A: VALUE_A}},
            {"state": {STORAGE_B: VALUE_B}},
            {"state": {STORAGE_B: VALUE_B}},
        ),
    ],
)
def test_storage_overrides_compose_when_an_empty_block_folds_forward(
    earlier, later, expected
):
    sim, provider = _simulator()
    sim.with_state_override(TOKEN, **earlier)
    sim.next_block()
    sim.with_state_override(TOKEN, **later)
    sim.observe(_read())
    sim.run()
    (entry,) = _sent_blocks(provider)
    assert entry["stateOverrides"][TOKEN] == expected


def test_one_account_override_cannot_mix_state_and_state_diff():
    sim, _ = _simulator()
    with pytest.raises(ValueError, match="cannot contain both state and stateDiff"):
        sim.with_state_override(TOKEN, state={}, stateDiff={})


def test_a_sent_block_does_not_leak_its_overrides_forward():
    sim, provider = _simulator()
    sim.with_state_override(PAYER, balance=hex(1))
    sim.observe(_read())
    sim.next_block()
    sim.observe(_read())
    sim.run()
    first, second = _sent_blocks(provider)
    assert first["stateOverrides"] == {PAYER: {"balance": hex(1)}}
    assert "stateOverrides" not in second
    assert first["blockOverrides"] == {"time": hex(BASELINE + 12)}
    assert second["blockOverrides"] == {"time": hex(BASELINE + 24)}


def test_default_block_times_are_explicit_and_increase_by_twelve_seconds():
    sim, provider = _simulator()
    sim.observe(_read())
    sim.next_block()
    sim.observe(_read())

    sim.run()

    first, second = _sent_blocks(provider)
    assert first["blockOverrides"]["time"] == hex(BASELINE + 12)
    assert second["blockOverrides"]["time"] == hex(BASELINE + 24)


def test_explicit_shift_after_default_block_uses_modeled_client_time():
    sim, provider = _simulator()
    sim.observe(_read())
    sim.next_block(time_shift_seconds=1)
    sim.observe(_read())

    sim.run()

    first, second = _sent_blocks(provider)
    assert first["blockOverrides"]["time"] == hex(BASELINE + 12)
    assert second["blockOverrides"]["time"] == hex(BASELINE + 13)


@pytest.mark.parametrize("shift", (0, -1))
def test_next_block_rejects_non_increasing_time(shift):
    sim, _ = _simulator()
    sim.observe(_read())

    with pytest.raises(ValueError, match="strictly increasing"):
        sim.next_block(time_shift_seconds=shift)


def test_folded_empty_block_does_not_consume_a_default_time_increment():
    sim, provider = _simulator()
    sim.next_block()
    sim.observe(_read())
    sim.next_block()
    sim.observe(_read())

    sim.run()

    first, second = _sent_blocks(provider)
    assert first["blockOverrides"]["time"] == hex(BASELINE + 12)
    assert second["blockOverrides"]["time"] == hex(BASELINE + 24)


def test_run_rejects_absolute_time_that_moves_backwards():
    sim, _ = _simulator()
    sim.with_block_time_shift(60).observe(_read())
    sim.next_block()
    sim.with_block_time_shift(5).observe(_read())

    with pytest.raises(ValueError, match="strictly increasing"):
        sim.run()


def test_current_time_and_block_number_follow_only_sent_blocks():
    sim, _ = _simulator()
    assert sim.current_time == BASELINE
    assert sim.current_block_number == 100
    sim.next_block()
    sim.observe(_read())
    assert sim.current_time == BASELINE + 12
    assert sim.current_block_number == 101
    sim.next_block(time_shift_seconds=1)
    sim.observe(_read())
    assert sim.current_time == BASELINE + 13
    assert sim.current_block_number == 102


def test_current_block_number_requires_numeric_pin():
    web3 = MagicMock()
    web3.provider = RecordingProvider()
    web3.eth.get_block.return_value = {"timestamp": BASELINE}
    sim = VaultSimulator(web3, vault=VAULT, alpha=ALPHA, block="latest")

    with pytest.raises(ValueError, match="numeric pinned block"):
        _ = sim.current_block_number


def test_deploy_contract_serializes_creation_and_predicts_address():
    sim, provider = _simulator()
    init_code = bytes.fromhex("6001600c60003960016000f300")

    deployed = sim.deploy_contract(
        init_code,
        from_=PAYER,
        nonce=7,
        value=11,
        gas=500_000,
        label="deploy",
    )
    result = sim.run()

    assert deployed == Web3.to_checksum_address(
        "0x729683F8328f2FEA0d38FDCd26fad9fD8A07c876"
    )
    (entry,) = _sent_blocks(provider)
    (call,) = entry["calls"]
    assert call == {
        "input": "0x" + init_code.hex(),
        "from": PAYER,
        "nonce": "0x7",
        "value": "0xb",
        "gas": "0x7a120",
    }
    assert result.calls[0].predicted_address == deployed


def test_deploy_contract_omits_zero_value_and_optional_gas():
    sim, provider = _simulator()
    sim.deploy_contract(b"\x00", from_=PAYER, nonce=0)
    sim.run()
    (entry,) = _sent_blocks(provider)
    (call,) = entry["calls"]
    assert "value" not in call
    assert "gas" not in call


def test_add_call_serializes_an_explicit_gas_cap():
    sim, provider = _simulator()
    call = Call(to=VAULT, data=b"\x12\x34")

    sim.add_call(call, from_=PAYER, label="capped", gas=20_000_000)
    sim.add_call(call, from_=PAYER, label="default")
    sim.run()

    (entry,) = _sent_blocks(provider)
    capped, default = entry["calls"]
    assert capped["gas"] == hex(20_000_000)
    assert "gas" not in default
    with pytest.raises(ValueError, match="gas must be positive"):
        sim.add_call(call, from_=PAYER, gas=0)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"init_code": b""}, "init_code must not be empty"),
        ({"init_code": b"\x00", "nonce": -1}, "nonce must be non-negative"),
        ({"init_code": b"\x00", "value": -1}, "value must be non-negative"),
        ({"init_code": b"\x00", "gas": 0}, "gas must be positive"),
    ],
)
def test_deploy_contract_rejects_invalid_input(kwargs, message):
    sim, _ = _simulator()
    params = {"from_": PAYER, "nonce": 0, **kwargs}
    with pytest.raises(ValueError, match=message):
        sim.deploy_contract(**params)


TOKEN = Web3.to_checksum_address("0x" + "aa" * 20)
PROBE = 0x1234_5678_9ABC


def _mapping_key(holder: str, slot: int) -> str:
    from eth_abi import encode
    from eth_utils import keccak

    return "0x" + keccak(encode(["address", "uint256"], [holder, slot])).hex()


class FiatTokenProvider(RecordingProvider):
    """A token whose balances live at storage slot 9: ``balanceOf`` answers
    the overridden value only when the stateDiff key is the slot-9 entry."""

    def make_request(self, method, params):
        self.payloads.append(params)
        results = []
        for block in params[0]["blockStateCalls"]:
            diff = block.get("stateOverrides", {}).get(TOKEN, {}).get("stateDiff", {})
            for call in block["calls"]:
                holder = Web3.to_checksum_address("0x" + call["input"][-40:])
                value = int(diff.get(_mapping_key(holder, 9), "0x0"), 16)
                results.append(
                    {
                        "status": "0x1",
                        "returnData": "0x" + value.to_bytes(32, "big").hex(),
                        "gasUsed": "0x0",
                        "logs": [],
                    }
                )
        return {"result": [{"calls": results}]}


def test_with_erc20_balance_overrides_the_mapping_entry_and_keeps_other_fields():
    sim, provider = _simulator()
    sim.with_state_override(TOKEN, balance=hex(1))
    sim.with_erc20_balance(TOKEN, PAYER, 5, slot=9)
    sim.with_erc20_balance(TOKEN, ALPHA, 7, slot=9)
    sim.observe(_read())
    sim.run()
    (entry,) = _sent_blocks(provider)
    assert entry["stateOverrides"][TOKEN] == {
        "balance": hex(1),
        "stateDiff": {
            _mapping_key(PAYER, 9): "0x" + (5).to_bytes(32, "big").hex(),
            _mapping_key(ALPHA, 9): "0x" + (7).to_bytes(32, "big").hex(),
        },
    }


def test_same_block_state_overrides_compose_without_mutating_inputs():
    sim, provider = _simulator()
    initial_state = {STORAGE_A: VALUE_A}
    sim.with_state_override(TOKEN, state=initial_state, balance=hex(1))
    sim.with_erc20_balance(TOKEN, PAYER, 5, slot=9)
    sim.with_state_override(TOKEN, balance=hex(2), code="0x6000")
    assert initial_state == {STORAGE_A: VALUE_A}
    initial_state[STORAGE_B] = VALUE_B
    sim.observe(_read())
    sim.run()

    (entry,) = _sent_blocks(provider)
    assert entry["stateOverrides"][TOKEN] == {
        "state": {
            STORAGE_A: VALUE_A,
            _mapping_key(PAYER, 9): "0x" + (5).to_bytes(32, "big").hex(),
        },
        "balance": hex(2),
        "code": "0x6000",
    }
    assert initial_state == {STORAGE_A: VALUE_A, STORAGE_B: VALUE_B}


def test_same_block_state_replaces_an_earlier_state_diff():
    sim, provider = _simulator()
    sim.with_erc20_balance(TOKEN, PAYER, 5, slot=9)
    sim.with_state_override(TOKEN, state={STORAGE_B: VALUE_B})
    sim.observe(_read())
    sim.run()

    (entry,) = _sent_blocks(provider)
    assert entry["stateOverrides"][TOKEN] == {"state": {STORAGE_B: VALUE_B}}


def test_erc20_balance_slot_batches_every_candidate_in_one_request():
    from ipor_fusion import BalanceSlotNotFoundError, erc20_balance_slot

    web3 = MagicMock()
    web3.provider = FiatTokenProvider()
    web3.eth.get_block.return_value = {"timestamp": BASELINE}
    assert erc20_balance_slot(web3, TOKEN, block=100) == 9
    assert len(web3.provider.payloads) == 1
    (entry,) = web3.provider.payloads[0][0]["blockStateCalls"]
    assert len(entry["calls"]) == 33
    assert len(entry["stateOverrides"][TOKEN]["stateDiff"]) == 33
    holders = [call["input"][-40:] for call in entry["calls"]]
    assert len(set(holders)) == 33

    with pytest.raises(BalanceSlotNotFoundError, match="no balances mapping slot"):
        erc20_balance_slot(web3, TOKEN, block=100, max_slot=8)
    assert len(web3.provider.payloads) == 2
    (entry,) = web3.provider.payloads[1][0]["blockStateCalls"]
    assert len(entry["calls"]) == 9

    with pytest.raises(ValueError, match="max_slot must be non-negative"):
        erc20_balance_slot(web3, TOKEN, block=100, max_slot=-1)
    assert len(web3.provider.payloads) == 2


def test_override_provider_sees_each_sent_block_and_survives_a_swap():
    sim, provider = _simulator()
    seen: list[int] = []

    def first(n: int) -> dict:
        seen.append(n)
        return {PAYER: {"balance": hex(100 + n), "nonce": hex(1)}}

    sim.with_state_override_provider(first)
    sim.observe(_read())
    # An empty block takes no index; the next sent block is n = 1.
    sim.next_block(time_shift_seconds=10)
    sim.next_block(time_shift_seconds=10)
    sim.observe(_read())
    sim.next_block(time_shift_seconds=10)
    # The block's own override wins over the provider's for the same field.
    sim.with_state_override_provider(lambda n: {PAYER: {"balance": hex(200 + n)}})
    sim.with_state_override(PAYER, balance=hex(7))
    sim.observe(_read())
    sim.run()
    entries = _sent_blocks(provider)
    assert seen == [0, 1]
    assert [e["stateOverrides"][PAYER]["balance"] for e in entries] == [
        hex(100),
        hex(101),
        hex(7),
    ]
    # Each sent block carries only what its provider returns; state set by an
    # earlier block's override persists inside the simulated chain itself.
    assert "nonce" not in entries[2]["stateOverrides"][PAYER]


def _built_transaction(**overrides) -> dict:
    # The shape Web3Context.build_transaction returns, plus optional fields.
    return {
        "chainId": 8453,
        "gas": 1_250_000,
        "maxFeePerGas": 2_000_000,
        "maxPriorityFeePerGas": 1_000,
        "to": VAULT.lower(),
        "from": ALPHA,
        "nonce": 7,
        "data": "0x1234",
        **overrides,
    }


def test_add_transaction_sends_every_field_and_counts_as_execute():
    sim, provider = _simulator()
    key = "0x" + "ab" * 32
    sim.add_transaction(
        _built_transaction(
            value=0,
            type=2,
            accessList=[
                {"address": VAULT.lower(), "storageKeys": [bytes.fromhex("ab" * 32)]}
            ],
        ),
        label="proposal",
    )
    sim.observe(_read())
    provider.make_request = MagicMock(
        wraps=provider.make_request,
        side_effect=lambda method, params: (
            provider.payloads.append(params)
            or {
                "result": [
                    {
                        "calls": [
                            {
                                "status": "0x1",
                                "returnData": "0x",
                                "gasUsed": "0x10",
                                "logs": [],
                            },
                            {
                                "status": "0x1",
                                "returnData": "0x" + "00" * 32,
                                "gasUsed": "0x1",
                                "logs": [],
                            },
                        ]
                    }
                ]
            }
        ),
    )

    result = sim.run()

    (entry,) = _sent_blocks(provider)
    assert entry["calls"][0] == {
        "from": ALPHA,
        "to": VAULT,
        "input": "0x1234",
        "nonce": hex(7),
        "gas": hex(1_250_000),
        "value": hex(0),
        "chainId": hex(8453),
        "type": hex(2),
        "maxFeePerGas": hex(2_000_000),
        "maxPriorityFeePerGas": hex(1_000),
        "accessList": [{"address": VAULT, "storageKeys": [key]}],
    }
    assert result.success
    assert result.gas_used == 0x10
    assert result.calls[0].label == "proposal"


def test_add_transaction_failure_marks_the_run_unsuccessful():
    sim, provider = _simulator()
    sim.add_transaction(_built_transaction())
    provider.make_request = MagicMock(
        return_value={
            "result": [
                {
                    "calls": [
                        {
                            "status": "0x0",
                            "returnData": "0x",
                            "gasUsed": "0x5",
                            "logs": [],
                        }
                    ]
                }
            ]
        }
    )

    result = sim.run()

    assert not result.success
    assert not result.all_success


_NOPE = Web3.to_hex(
    function_signature_to_4byte_selector("Error(string)") + encode(["string"], ["nope"])
)


def _answer(provider: RecordingProvider, *succeeded: bool) -> None:
    """Answer the run with one call result per flag, a revert where it is false."""
    calls = [
        {"status": "0x1" if ok else "0x0", "returnData": "0x" if ok else _NOPE}
        | {"gasUsed": "0x5", "logs": []}
        for ok in succeeded
    ]
    provider.make_request = MagicMock(return_value={"result": [{"calls": calls}]})


def test_an_execute_free_run_fails_when_a_call_reverts():
    sim, provider = _simulator()
    sim.add_call(Call(to=PAYER, data=b"\x01"), from_=PAYER, label="setup")
    _answer(provider, False)

    result = sim.run()

    assert not result.success
    assert not result.all_success
    assert result.gas_used == 0
    assert result.revert_reason == "nope"


def test_an_observation_only_run_succeeds_when_every_read_does():
    sim, provider = _simulator()
    sim.observe(_read())
    sim.observe(_read())
    _answer(provider, True, True)

    result = sim.run()

    assert result.success
    assert result.all_success


def test_a_reverted_read_does_not_fail_a_successful_execute():
    sim, provider = _simulator()
    sim.execute([FuseAction(PAYER, b"\xaa")])
    sim.observe(_read())
    _answer(provider, True, False)

    result = sim.run()

    assert result.success
    assert not result.all_success
    assert result.gas_used == 5


def test_add_transaction_accepts_input_and_hex_quantities():
    sim, provider = _simulator()
    tx = _built_transaction(nonce="0x7")
    tx["input"] = tx.pop("data")
    sim.add_transaction(tx)
    sim.run()

    (entry,) = _sent_blocks(provider)
    assert entry["calls"][0]["input"] == "0x1234"
    assert entry["calls"][0]["nonce"] == "0x7"
    assert "data" not in entry["calls"][0]


@pytest.mark.parametrize(
    ("transaction", "message"),
    [
        (_built_transaction(blobVersionedHashes=[]), "unsupported transaction fields"),
        (_built_transaction(input="0x"), "both data and input"),
        ({**_built_transaction(), "from": None}, "requires from and to"),
        (
            {k: v for k, v in _built_transaction().items() if k != "to"},
            "requires from and to",
        ),
    ],
)
def test_add_transaction_rejects_what_it_cannot_send_faithfully(transaction, message):
    sim, _ = _simulator()
    with pytest.raises(ValueError, match=message):
        sim.add_transaction(transaction)


def test_a_simulator_without_vault_or_alpha_observes_but_cannot_execute():
    sim = VaultSimulator(MagicMock(), block=100)
    call = Call(to=PAYER, data=b"\x01")
    with pytest.raises(ValueError, match="vault= and alpha="):
        sim.execute([])
    with pytest.raises(ValueError, match="from_ or"):
        sim.execute_call(call)
    sim.execute_call(call, from_=PAYER)
    assert sim.has_calls


_REQUEST_FIXTURE = Path(__file__).parent / "fixtures" / "simulate_v1_request.json"


def test_a_rich_run_sends_the_pinned_request_bytes():
    """Every queuing and override path, serialized: the eth_simulateV1 request
    is pinned byte for byte, key order included."""
    token = Web3.to_checksum_address("0x" + "44" * 20)
    slot_1, slot_2, word = "0x" + "01" * 32, "0x" + "02" * 32, "0x" + "ff" * 32
    web3 = MagicMock()
    web3.provider = RecordingProvider()
    web3.eth.get_block.return_value = {"timestamp": BASELINE}
    sim = VaultSimulator(web3, vault=VAULT, alpha=ALPHA, block=100, validation=True)
    read = Call(to=VAULT, data=b"\x01\x02\x03\x04", output_types=["uint256"])
    sim.with_state_override(PAYER, balance=hex(10**18), nonce=hex(7))
    sim.with_state_override(token, state={slot_1: word})
    sim.with_state_override(token, stateDiff={slot_2: word}, code="0x6000")
    sim.with_erc20_balance(token, PAYER, 5, slot=9)
    sim.with_block_override(
        gasLimit=30_000_000, feeRecipient=ALPHA, baseFeePerGas="0x7"
    )
    sim.with_state_override_provider(
        lambda n: {PAYER: {"code": f"0x60{n:02x}", "balance": hex(1)}}
    )
    sim.execute([FuseAction(token, b"\xaa\xbb")])
    sim.add_call(Call(to=token, data=b"\x09"), from_=PAYER, label="setup", gas=90_000)
    sim.deploy_contract(b"\x60\x00", from_=PAYER, nonce=7, value=3, gas=1_000_000)
    sim.observe(read, label="r0")
    sim.add_transaction(
        _built_transaction(
            maxPriorityFeePerGas="0x3e8",
            value=0,
            type=2,
            accessList=[
                {"address": VAULT.lower(), "storageKeys": [bytes.fromhex("ab" * 32)]}
            ],
        ),
        label="tx",
    )
    sim.next_block(time_shift_seconds=60)
    sim.with_state_override(PAYER, balance=hex(2))
    sim.next_block(time_shift_seconds=5)
    sim.with_block_override(number=200)
    sim.observe(read)
    sim.next_block()
    sim.with_block_time_shift(1000)
    sim.add_transaction({"from": ALPHA, "to": VAULT, "input": "0x", "nonce": "0x8"})

    sim.run()

    sent = json.dumps(web3.provider.payloads[0])
    assert sent == _REQUEST_FIXTURE.read_text().strip()


def test_a_block_override_must_be_an_int_or_a_string():
    sim, _ = _simulator()
    with pytest.raises(TypeError, match="block override gasLimit"):
        sim.with_block_override(gasLimit=1.5)
