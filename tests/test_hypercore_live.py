"""HyperCore read side and EVM preflight against IPOR's HyperCore test vault.

Opt-in: needs ``HYPEREVM_PROVIDER_URL`` (loaded from ``.env`` by
``conftest.py``); skipped otherwise. Every read is pinned to one EVM block, but
the HyperCore precompiles answer with Core's current state there, so an
identity across two requests is retried (``_read_until``). No
``eth_simulateV1``: the HyperCore precompiles fail inside it, so an action is
preflighted as an independent ``eth_call`` plus ``eth_estimateGas`` from the
operator at the latest state. This proves EVM acceptance only: Core may later
drop a transfer or order without an EVM revert. A revert caused by the vault's
*current* pending state is a state fact (the test skips then).
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

import pytest
from _live import hypercore_context
from click.testing import CliRunner
from eth_utils import to_checksum_address
from web3.exceptions import ContractLogicError

from ipor_fusion import ERC20, PlasmaVault, UnsupportedContractVersionError
from ipor_fusion.cli import vault_cmd
from ipor_fusion.cli.config_store import FusionConfig
from ipor_fusion.cli.main import cli
from ipor_fusion.core.context import Web3Context
from ipor_fusion.core.contract import Call
from ipor_fusion.core.multicall import Multicall3
from ipor_fusion.fuses.hypercore import (
    NATIVE_PERP_DEX,
    SPOT_DEX,
    USDC_SYSTEM_ADDRESS,
    precompile_index_of,
)
from ipor_fusion.hypercore import (
    HYPERCORE_PENDING_READERS,
    ORDER_DECIMALS,
    HyperCoreCancelFuse,
    HyperCoreDepositFuse,
    HyperCoreOrderFuse,
    HyperCorePendingReader,
    HyperCorePendingState,
    HyperCoreReader,
    HyperCoreSendFuse,
    HyperCoreVaultState,
    TimeInForce,
    perp_px_decimals,
    read_hypercore_evm_exit_ceiling,
    read_hypercore_nav,
    read_hypercore_transfer_snapshot,
    read_hypercore_vault_state,
)
from ipor_fusion.mcp import server
from ipor_fusion.preflight import _precompile_probe_failure
from ipor_fusion.types import MarketId

CONTRACTS = json.loads(
    (Path(__file__).parent / "fixtures" / "hypercore_official.json").read_text()
)["contracts"]
VAULT = to_checksum_address("0x41C46C328036FA7865d5CB15d531D7C5120f05C8")
USDC = to_checksum_address("0xb88339CB7199b77E23DB6E890353E22632Ba630f")
# the vault's alpha, which also holds shares
SIGNER = to_checksum_address("0x3F48E1FfC0Ea0b1f908770Ec3372eA0F50dA2af2")
PILOT_READER = to_checksum_address("0x83F54bc9eA4Dd19cb579Daa70368562C7a7534C4")
LIVE_MARKET = MarketId(55)
# The vault's other grants can change at any time: the tests name only USDC
# (spot token 0) and this perp market.
HYPE = 159
CORE_READ_ATTEMPTS = 4
T = TypeVar("T")

deposit_fuse = HyperCoreDepositFuse(CONTRACTS["HyperCoreDepositFuse"])
send_fuse = HyperCoreSendFuse(CONTRACTS["HyperCoreSendFuse"])
order_fuse = HyperCoreOrderFuse(CONTRACTS["HyperCoreOrderFuse"])
cancel_fuse = HyperCoreCancelFuse(CONTRACTS["HyperCoreCancelFuse"])


@pytest.fixture(scope="module")
def ctx() -> Web3Context:
    pinned = hypercore_context("HYPEREVM_PROVIDER_URL")
    return Web3Context(pinned.web3, 999, signer=SIGNER).at_block(pinned.default_block)


@pytest.fixture(scope="module")
def vault() -> PlasmaVault:
    return PlasmaVault(VAULT)


@pytest.fixture(scope="module")
def pending(vault: PlasmaVault) -> HyperCorePendingReader:
    return HyperCorePendingReader(vault.address, HYPERCORE_PENDING_READERS[999])


def _read_until(read: Callable[[], T], holds: Callable[[T], bool]) -> T:
    """The first of a few reads that satisfies ``holds``, else the last one: a
    Core price can move between the requests of one read."""
    for _ in range(CORE_READ_ATTEMPTS - 1):
        value = read()
        if holds(value):
            return value
    return read()


def test_the_vault_runs_the_official_fuses(ctx: Web3Context, vault: PlasmaVault):
    action_fuses = {
        CONTRACTS[f"HyperCore{name}Fuse"]
        for name in ("Deposit", "Send", "Order", "Cancel")
    }
    assert action_fuses <= set(vault.get_fuses().call(ctx))
    balance_fuses = {
        item.market_id: item.fuse for item in vault.read_balance_fuses(ctx)
    }
    assert balance_fuses[LIVE_MARKET] == CONTRACTS["HyperCoreBalanceFuse"]


def _balance_fuse_expectation(nav_wad: int, state: HyperCorePendingState) -> int:
    """What ``HyperCoreBalanceFuse.balanceOf()`` returns: the value cached at
    enqueue while an action is pending, the live NAV otherwise."""
    return state.cached_value_wad if state.pending else nav_wad


def test_nav_identity_matches_the_balance_fuse(
    ctx: Web3Context, vault: PlasmaVault, pending: HyperCorePendingReader
):
    balance_fuse_value = vault.balance_fuse_value(CONTRACTS["HyperCoreBalanceFuse"])
    nav, on_chain, state = _read_until(
        lambda: (
            read_hypercore_nav(ctx, VAULT, LIVE_MARKET),
            balance_fuse_value.call(ctx),
            pending.pending_state().call(ctx),
        ),
        lambda read: _balance_fuse_expectation(read[0].value_wad, read[2]) == read[1],
    )
    assert _balance_fuse_expectation(nav.value_wad, state) == on_chain
    assert 0 in [leg.token_index for leg in nav.spot]


def test_vault_state_reads_everything_at_one_block(ctx: Web3Context):
    def matches(state: HyperCoreVaultState) -> bool:
        return state.pending is not None and state.balance_fuse_value_wad == (
            _balance_fuse_expectation(state.nav.value_wad, state.pending)
        )

    state = _read_until(
        lambda: read_hypercore_vault_state(
            ctx,
            VAULT,
            CONTRACTS["HyperCoreBalanceFuse"],
            LIVE_MARKET,
            pending_reader=HYPERCORE_PENDING_READERS[999],
        ),
        matches,
    )
    assert matches(state)
    assert state.pending is not None and state.pending.l1_block_available
    (hype,) = [market for market in state.perp_markets if market.asset == HYPE]
    assert (hype.dex, hype.read_index, hype.coin) == (NATIVE_PERP_DEX, HYPE, "HYPE")


def test_pending_state_reads_through_the_vault(
    ctx: Web3Context, pending: HyperCorePendingReader
):
    state = pending.pending_state().call(ctx)
    assert state.l1_block_available and state.current_l1_block > 0
    assert state.current_timestamp > 0
    assert state.pending == pending.is_action_pending().call(ctx)
    assert isinstance(pending.is_order_in_flight().call(ctx), bool)
    assert state.pending or state.settled


def test_the_pilot_reader_is_refused_by_name(ctx: Web3Context):
    """The pilot market-55 reader returns 18 words; the SDK reads only the
    released 29-word layout and names the mismatch instead of misreading."""
    pilot = HyperCorePendingReader(VAULT, PILOT_READER)
    with pytest.raises(UnsupportedContractVersionError, match="returned 576 bytes"):
        pilot.pending_state().call(ctx)


def test_the_preflight_probe_gets_an_answer(ctx: Web3Context):
    # The probe's gas (intrinsic 21000 plus HyperCoreLib.PRECOMPILE_GAS) and its
    # block (the head) are what a real node needs to answer it.
    assert _precompile_probe_failure(ctx) is None


def test_precompiles_batch_through_multicall3(ctx: Web3Context):
    reader = HyperCoreReader()
    hype = precompile_index_of(HYPE)
    batch = Multicall3(ctx).batch()
    l1_block = batch.add(reader.l1_block_number())
    exists = batch.add(reader.core_user_exists(VAULT))
    usdc = batch.add(reader.spot_balance(VAULT, 0))
    perp = batch.add(reader.account_margin_summary(NATIVE_PERP_DEX, VAULT))
    hype_info = batch.add(reader.perp_asset_info(hype))
    position = batch.add(reader.position(VAULT, hype))
    oracle_px = batch.add(reader.oracle_px(hype))
    batch.run()
    assert l1_block.value > 0 and exists.value is True
    assert usdc.value.total >= usdc.value.hold
    assert isinstance(perp.value.account_value, int)
    info = hype_info.value
    assert info.coin == "HYPE" and info.max_leverage > 0
    assert isinstance(position.value.leverage, int) and oracle_px.value > 0


def test_transfer_snapshot_and_evm_exit_ceiling(ctx: Web3Context):
    snapshot = read_hypercore_transfer_snapshot(ctx, VAULT, USDC)
    ceiling = read_hypercore_evm_exit_ceiling(ctx, VAULT, SIGNER)
    assert snapshot.vault == VAULT and snapshot.token_index == 0
    assert snapshot.core_user_exists is True
    assert snapshot.core_total_wei >= snapshot.core_hold_wei
    assert ceiling.upper_bound_assets == min(
        ceiling.share_assets, ceiling.idle_underlying
    )


def test_full_cli_and_mcp_vault_info_on_hyperevm(
    ctx: Web3Context, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cfg = FusionConfig(providers={"999": os.environ["HYPEREVM_PROVIDER_URL"]})
    monkeypatch.setattr(vault_cmd, "load_config", lambda: cfg)
    monkeypatch.setattr(vault_cmd, "save_config", lambda _cfg: None)
    monkeypatch.setattr(server, "load_config", lambda: cfg)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    block = int(ctx.default_block)
    result = CliRunner().invoke(
        cli,
        [
            "vault",
            "info",
            VAULT,
            "--chain-id",
            "999",
            "--block-number",
            str(block),
            "--json",
        ],
    )
    assert result.exit_code == 0, type(result.exception).__name__
    cli_data = json.loads(result.output[result.output.index("{") :])
    assert cli_data["chain_id"] == 999
    assert cli_data["hypercore"] is not None

    mcp_data = server.vault_info(VAULT, chain_id=999, block_number=block)
    assert mcp_data.chain_id == 999
    assert mcp_data.hypercore is not None


def _dry_run(ctx: Web3Context, call: Call) -> int:
    """``eth_call`` then ``eth_estimateGas`` from the signer at the pinned
    block. A CoreWriter action can still be dropped after both succeed."""
    tx = {"from": SIGNER, "to": call.to, "data": call.calldata}
    ctx.web3.eth.call(tx, block_identifier=ctx.default_block)
    return ctx.web3.eth.estimate_gas(tx, block_identifier=ctx.default_block)


def _skip_if_pending(ctx: Web3Context, pending: HyperCorePendingReader) -> None:
    if pending.is_action_pending().call(ctx):
        pytest.skip("the vault has a pending HyperCore action (state, not the SDK)")


ActionBuilder = Callable[[PlasmaVault, Web3Context], Call]


def _deposit_evm_to_core(vault: PlasmaVault, ctx: Web3Context) -> Call:
    idle = ERC20(USDC).balance_of(VAULT).call(ctx)
    if idle == 0:
        pytest.skip("the vault holds no EVM USDC to bridge")
    return vault.execute([deposit_fuse.enter(token_index=0, amount=min(idle, 1_000))])


def _send_core_to_evm(vault: PlasmaVault, _ctx: Web3Context) -> Call:
    return vault.execute(
        [
            send_fuse.send_asset(
                destination=USDC_SYSTEM_ADDRESS,
                source_dex=SPOT_DEX,
                destination_dex=SPOT_DEX,
                token_index=0,
                amount_wei=100_000,
            )
        ]
    )


def _send_spot_to_perp(vault: PlasmaVault, _ctx: Web3Context) -> Call:
    return vault.execute(
        [
            send_fuse.send_asset(
                destination=VAULT,
                source_dex=SPOT_DEX,
                destination_dex=NATIVE_PERP_DEX,
                token_index=0,
                amount_wei=100_000,
            )
        ]
    )


def _limit_px_above_oracle(ctx: Web3Context) -> int:
    """The HYPE oracle price plus 1%, cut to five significant figures."""
    reader = HyperCoreReader()
    index = precompile_index_of(HYPE)
    sz_decimals = reader.perp_asset_info(index).call(ctx).sz_decimals
    scale = 10 ** (ORDER_DECIMALS - perp_px_decimals(sz_decimals))
    limit = reader.oracle_px(index).call(ctx) * scale * 101 // 100
    return limit - limit % 10 ** max(len(str(limit)) - 5, 0)


def _order_ioc_buy(vault: PlasmaVault, ctx: Web3Context) -> Call:
    return vault.execute(
        [
            order_fuse.enter(
                asset=HYPE,
                is_buy=True,
                limit_px=_limit_px_above_oracle(ctx),
                sz=20_000_000,
                tif=TimeInForce.IOC,
                cloid=0x7101,
            )
        ]
    )


def _cancel_by_cloid(vault: PlasmaVault, _ctx: Web3Context) -> Call:
    return vault.execute([cancel_fuse.cancel_by_cloid(asset=HYPE, cloid=0x5102)])


def _refresh(vault: PlasmaVault, _ctx: Web3Context) -> Call:
    return vault.update_markets_balances([LIVE_MARKET])


# These independent preflights use the current state. Core acceptance and
# execution must be checked separately after the pending window.
CYCLE_ACTIONS: dict[str, ActionBuilder] = {
    "refresh": _refresh,
    "deposit_evm_to_core": _deposit_evm_to_core,
    "send_core_to_evm": _send_core_to_evm,
    "send_spot_to_perp": _send_spot_to_perp,
    "order_ioc_buy": _order_ioc_buy,
    "cancel_by_cloid": _cancel_by_cloid,
}


@pytest.mark.parametrize("name", list(CYCLE_ACTIONS))
def test_cycle_actions_evm_preflight_from_the_signer(
    name: str, ctx: Web3Context, vault: PlasmaVault, pending: HyperCorePendingReader
):
    _skip_if_pending(ctx, pending)
    gas = _dry_run(ctx, CYCLE_ACTIONS[name](vault, ctx))
    assert 100_000 < gas < 1_000_000


def test_redeem_pays_only_from_evm_usdc(ctx: Web3Context, vault: PlasmaVault):
    """Market 55 has no instant-withdraw fuse: a redeem worth more than the
    vault's EVM USDC reverts in the ERC-20 transfer, however much sits on
    Core. The spoke unwinds Core before anyone redeems."""
    shares = vault.balance_of(SIGNER).call(ctx)
    idle = ERC20(USDC).balance_of(VAULT).call(ctx)
    if shares == 0 or vault.convert_to_assets(shares).call(ctx) <= idle:
        pytest.skip("the signer's position is covered by the vault's EVM USDC")
    with pytest.raises(ContractLogicError, match="exceeds balance"):
        _dry_run(ctx, vault.redeem(shares, SIGNER, SIGNER))
