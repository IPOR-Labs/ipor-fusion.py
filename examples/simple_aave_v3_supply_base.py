"""Build a simple Fusion vault from scratch on Base and supply USDC to Aave V3.

This is the canonical starting example. It shows, end to end and without reading
the test suite, how to:

  1. connect a ``Web3Context`` to Base;
  2. preview a vault deployment with ``FusionFactory.clone(...).call(ctx)`` to learn
     its state-dependent CREATE addresses for the atomic simulation;
  3. obtain the unsigned creation calldata via ``.calldata``;
  4. bootstrap the vault's roles in the correct order;
  5. pair the Aave V3 supply (functional) fuse with its balance fuse;
  6. grant only the USDC substrate (no unrelated permissions);
  7. verify oracle coverage for USDC;
  8. deposit USDC and run an alpha-driven Aave V3 supply;
  9. confirm the vault NAV is preserved across the supply;
 10. confirm the vault's Aave valuation against the aToken balance.

Everything runs inside a single ``eth_simulateV1`` batch against a pinned Base
block -- nothing is signed or broadcast. To put a flow on-chain, hand the
``.calldata`` each builder produces to your own signer -- each step signed by the
role authorized for it (see the simulation->production mapping in
``run_simulation``); this example never does.

Run it (the shell snippets assume a POSIX shell -- bash or zsh):

    export BASE_PROVIDER_URL="https://base-mainnet.g.alchemy.com/v2/YOUR_KEY"
    uv run python examples/simple_aave_v3_supply_base.py

The provider must be an archive node that implements ``eth_simulateV1`` (Alchemy
and other geth/reth-based providers do).
"""

from __future__ import annotations

import logging
import os
import sys
from typing import TypedDict

import requests
from eth_typing import ChecksumAddress

from ipor_fusion import (
    ERC20,
    AaveV3FuseReader,
    AaveV3Reader,
    AccessManager,
    FuseAction,
    FusionFactory,
    PlasmaVault,
    PriceOracleMiddlewareManager,
    Roles,
    SimulationResult,
    VaultSimulator,
    Web3Context,
    is_simulate_v1_supported,
    parse_checksum_address,
    parse_fuse_address,
)
from ipor_fusion.core.rpc import RpcClient
from ipor_fusion.fuses import AaveV3SupplyFuse
from ipor_fusion.market_ids import IporFusionMarkets
from ipor_fusion.types import Amount, ChainId, Period

log = logging.getLogger("simple_aave_v3_supply_base")

# ── Live IPOR / Base infrastructure (do NOT change) ──────────────────────────
# Every address below is a live, canonical deployment. Provenance for all IPOR
# Fusion addresses: https://github.com/IPOR-Labs/ipor-abi
#   mainnet/mainnet-base-fusion/addresses.json

BASE_CHAIN_ID = ChainId(8453)

# IporFusionFactoryProxy on Base. Its clone(...) takes the six arguments
# assembled in clone_args() below.
BASE_FUSION_FACTORY = parse_checksum_address(
    "0x1455717668fA96534f675856347A973fA907e922"
)

# Native (Circle-issued) USDC on Base, 6 decimals. Not the bridged USDbC, a
# distinct ERC-20 with its own Aave market and price feed.
BASE_USDC = parse_checksum_address("0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913")

# Aave V3 market (IporFusionMarkets.AAVE_V3).
AAVE_MARKET = IporFusionMarkets.AAVE_V3

# Aave V3 *supply* fuse (registry name SupplyFuseAaveV3) -- the functional fuse
# that encodes supply/withdraw.
BASE_AAVE_V3_SUPPLY_FUSE = parse_fuse_address(
    "0x425683fA12d0B062A2b087a1625f7d1602b43804"
)
# Aave V3 *balance* fuse (registry name AaveV3WithPriceOracleMiddlewareBalanceFuse)
# -- distinct from the supply fuse; this is what lets
# total_assets_in_market(AAVE_MARKET) value the position.
BASE_AAVE_V3_BALANCE_FUSE = parse_fuse_address(
    "0x952573Ec1B6895a88a95CA523097083d4da4D8e5"
)

# ── Simulation parameters (safe to adjust) ───────────────────────────────────
#
# OWNER, ALPHA, DEPOSITOR and BASE_USDC_WHALE are impersonated simulation
# actors: the simulator runs with validation disabled, so it can act as any
# address without its key. They are NOT accounts you control -- there is nothing
# to replace and nothing to broadcast here.
#
# They are kept as three distinct addresses on purpose, because they are three
# distinct roles that must NOT share an address in production:
#   OWNER    -- governance/atomist; can reconfigure the whole vault. A cold key
#               or multisig. (OWNER grants itself ATOMIST here, so one key
#               grants every role; in production OWNER can grant ATOMIST to a
#               separate address.)
#   ALPHA    -- the online operator; drives execute(), refreshes market
#               balances (update_markets_balances) and releases withdrawal
#               requests (WithdrawManager.releaseFunds) -- least-privilege, it
#               cannot reconfigure the vault. Collapsing it into OWNER means a
#               compromised alpha key becomes full governance control.
#   DEPOSITOR-- an end user; only ever holds and deposits funds.

# Governance/atomist. Any address; here it happens to be a random EOA.
OWNER = parse_checksum_address("0x533ac556E288625B267bD71B7928E0a8B46DcE82")

# The alpha operator. Anvil account #0, a well-known test address.
ALPHA = parse_checksum_address("0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266")

# The depositor -- the end user putting funds in. Never drives execute() and
# never holds a governance role. Anvil account #1, the natural sibling to the
# alpha's Anvil account #0.
DEPOSITOR = parse_checksum_address("0x70997970C51812dc3A010C7d01b50e0d17dc79C8")

# A Base address holding ample USDC, used to fund the depositor via an
# impersonated transfer inside the simulation. This is the Morpho Blue core
# contract (~150M USDC) -- deliberately a different protocol from Aave, so
# funding does not perturb the market the strategy supplies into.
BASE_USDC_WHALE = parse_checksum_address("0xBBBBBbbBBb9cC5e90e3b3Af64bdAF62C37EEFFCb")

# Pinned Base block. Pinning makes the simulation deterministic and immune to
# mainnet state drift. It requires an archive node that can serve state at this
# height -- if your provider cannot (an error mentioning missing trie/state, or
# a pruned block), BUMP THIS to a recent Base block your node can reach.
PINNED_BLOCK = 71135535  # Base, ~2026-12-16

ONE_YEAR_SECONDS = 365 * 24 * 3600
DEPOSIT_AMOUNT = Amount(1_000_000_000)  # 1,000 USDC (6 decimals)
# Idle-USDC buffer kept back from the supply to avoid dust-rounding reverts.
SUPPLY_BUFFER = Amount(1_000_000)  # 1 USDC
# NAV must be conserved across the supply up to Aave's scaled-balance dust.
NAV_DUST_TOLERANCE = Amount(100)  # 0.0001 USDC


# ── Inlined helpers (kept local so this file is self-contained) ──────────────


def _address_substrate(addr: str) -> bytes:
    """Pad an EVM address into a 32-byte substrate value (left-zero-padded)."""
    return bytes.fromhex(addr.removeprefix("0x").lower().rjust(64, "0"))


def _check(condition: bool, message: str) -> None:
    """Fail loud unconditionally -- unlike ``assert``, survives ``python -O``."""
    if not condition:
        raise AssertionError(message)


def _assert_all_success(result: SimulationResult) -> None:
    """Raise with a readable summary if any simulated call reverted."""
    if result.all_success:
        return
    failed = [(c.label, c.error) for c in result.failed_calls]
    raise AssertionError(f"simulation calls failed: {failed}")


def _connected_rpc() -> RpcClient:
    """An `RpcClient` of the node in BASE_PROVIDER_URL, or exit with a clear message."""
    url = os.environ.get("BASE_PROVIDER_URL")
    if not url:
        sys.exit("BASE_PROVIDER_URL is not set -- export your Base RPC URL first.")
    rpc = RpcClient(url)
    try:
        supported = is_simulate_v1_supported(rpc)
    except requests.RequestException:
        sys.exit("cannot reach the RPC at BASE_PROVIDER_URL -- check the endpoint.")
    if not supported:
        sys.exit(
            "the provider does not implement eth_simulateV1 -- use an archive node."
        )
    return rpc


# ── Pure builders (no chain access -- safe to import and unit-test offline) ───


class CloneKwargs(TypedDict):
    """The keyword arguments of ``FusionFactory.clone``."""

    asset_name: str
    asset_symbol: str
    underlying_token: ChecksumAddress
    redemption_delay_seconds: Period
    owner: ChecksumAddress
    dao_fee_package_index: int


def clone_args() -> CloneKwargs:
    """Arguments for FusionFactory.clone(...).

    The preview and the in-batch create MUST use identical args: same args plus
    the same factory state yields the same CREATE addresses in one simulation.
    """
    return {
        "asset_name": "IPOR USDC Vault (example)",
        "asset_symbol": "ipUSDCex",
        "underlying_token": BASE_USDC,
        "redemption_delay_seconds": Period(0),
        "owner": OWNER,
        "dao_fee_package_index": 0,
    }


def unsigned_clone_calldata() -> bytes:
    """Unsigned creation calldata (selector + ABI-encoded args) for the deploy.

    Built from an address-only wrapper, so it needs no provider. Hand these bytes to
    an external signer / multisig instead of calling ``.send(ctx)``. NOTE: the owner
    encoded here is the simulation ``OWNER`` (a throwaway EOA) -- set your real
    owner in ``clone_args()`` before deploying, or the vault is owned by it.
    """
    return FusionFactory(BASE_FUSION_FACTORY).clone(**clone_args()).calldata


def build_supply_action(amount: Amount) -> FuseAction:
    """Encode the alpha's Aave V3 supply of ``amount`` USDC.

    A fuse method is a pure encoder: it returns a FuseAction and touches no
    chain. Nothing happens until PlasmaVault.execute([...]) runs the batch.
    """
    return AaveV3SupplyFuse(BASE_AAVE_V3_SUPPLY_FUSE).supply(
        asset=BASE_USDC, amount=amount
    )


# ── Simulation (the whole build + strategy, no broadcast) ────────────────────


def run_simulation(rpc: RpcClient) -> SimulationResult:
    """Build, fund, deposit and supply -- all in one eth_simulateV1 batch."""
    ctx = Web3Context(rpc=rpc, chain_id=BASE_CHAIN_ID, signer=OWNER).at_block(
        PINNED_BLOCK
    )
    factory = FusionFactory(BASE_FUSION_FACTORY)

    # 1. Predict the stack's addresses (eth_call, no gas, no state change). The
    #    prediction holds only if no other clone lands first; see below.
    preview = factory.clone(**clone_args()).call(ctx)
    log.info(
        "predicted vault=%s access_manager=%s price_manager=%s (index=%d)",
        preview.plasma_vault,
        preview.access_manager,
        preview.price_manager,
        preview.index,
    )
    # 2. The unsigned creation calldata (external-signer path).
    log.info("unsigned clone calldata: 0x%s", unsigned_clone_calldata().hex())

    plasma_vault = PlasmaVault(preview.plasma_vault)
    access_manager = AccessManager(preview.access_manager)
    price_manager = PriceOracleMiddlewareManager(preview.price_manager)
    usdc = ERC20(BASE_USDC)

    # The aToken that holds the supplied USDC, read from the supply fuse's Aave
    # deployment, so it follows the fuse. Both exist before the clone, so plain
    # reads at the pinned block are sound.
    aave_pool = AaveV3FuseReader(BASE_AAVE_V3_SUPPLY_FUSE).read_pool(ctx)
    a_usdc = ERC20(AaveV3Reader(aave_pool).reserve_tokens(BASE_USDC).call(ctx).a_token)

    # The whole flow runs as ONE eth_simulateV1 batch; nothing here is signed or
    # broadcast (see the module docstring). Each simulator primitive stands in for
    # a production action, read as "simulation -> production":
    #   - sim.add_call(call=X, from_=OWNER) -> X.send(ctx) by the owner/atomist
    #     (or X.calldata to a multisig / timelock).
    #   - sim.execute([action]) -> plasma_vault.execute([action]).send(ctx) by the alpha.
    #   - read = sim.observe(X), then read.value -> X.call(ctx), a plain read.
    # SIMULATION ONLY (per-call senders): `from_` lets one process act as all three
    # actors, because in simulation they are addresses with no keys. In production
    # they are three separate signers on separate systems, and that separation is
    # what keeps a compromised alpha key from becoming governance.
    sim = VaultSimulator(
        rpc=rpc, vault=preview.plasma_vault, alpha=ALPHA, block=PINNED_BLOCK
    )
    plan: list[str] = []

    # The clone MUST be the first queued call. The sub-factories deploy each
    # component with plain CREATE (`Clones.clone`), so its address follows the
    # sub-factory's nonce, not the clone's arguments: any earlier call that makes
    # them deploy anything shifts every address previewed above.
    sim.add_call(call=factory.clone(**clone_args()), from_=OWNER, label="clone")
    plan.append("deploy the vault stack (clone)")

    # Role bootstrap order: a fresh clone grants OWNER only OWNER_ROLE. OWNER
    # administers ATOMIST, and ATOMIST the operational roles, so OWNER must
    # self-grant ATOMIST before it can grant the ones this example needs: ALPHA,
    # FUSE_MANAGER, WHITELIST and UPDATE_MARKETS_BALANCES. OWNER is its own
    # admin, and `clone` leaves ADMIN_ROLE -- the one role that could re-point
    # it -- unheld: OWNER is the root of the vault, and a lost owner key has no
    # higher authority to recover it. (`cloneSupervised` gives ADMIN_ROLE to its
    # caller.) Role admins: ipor.io/docs -> build-on-fusion -> atomists ->
    # vault-configuration-step-by-step -> access-management. ADMIN_ROLE on a
    # clone: ipor-fusion, contracts/factory/lib/FusionFactoryLogicLib.sol,
    # _resolveAdmins.
    #
    # Each grant uses Period(0), no execution delay. Production vaults put
    # delays on their governance roles, which the simulation skips to stay
    # legible. timelocked_bootstrap_base.py grants the roles with their delays
    # on a fresh vault. Each grantor there makes its grants before its own delay
    # goes up, since the delay then applies to every further grant it makes.
    # A delayed holder must schedule each restricted call, wait out the delay
    # and execute it: see timelocked_governance_arbitrum.py.
    sim.add_call(
        call=access_manager.grant_role(Roles.ATOMIST_ROLE, OWNER, Period(0)),
        from_=OWNER,
    )
    # FUSE_MANAGER installs fuses, and a malicious fuse can drain the vault: it is
    # as sensitive as ATOMIST. Colocating it on the owner adds no power the owner
    # lacks; the documented preference is a dedicated time-locked account, since
    # fuses shape the strategy. Never an online key.
    sim.add_call(
        call=access_manager.grant_role(Roles.FUSE_MANAGER_ROLE, OWNER, Period(0)),
        from_=OWNER,
    )
    # ALPHA must stay a separate address from OWNER in production (see the actor
    # notes above): a compromised alpha key must not equal governance.
    sim.add_call(
        call=access_manager.grant_role(Roles.ALPHA_ROLE, ALPHA, Period(0)),
        from_=OWNER,
    )
    # A fresh clone is WHITELIST-gated (private), so the depositor needs WHITELIST.
    sim.add_call(
        call=access_manager.grant_role(Roles.WHITELIST_ROLE, DEPOSITOR, Period(0)),
        from_=OWNER,
    )
    sim.add_call(
        call=access_manager.grant_role(
            Roles.UPDATE_MARKETS_BALANCES_ROLE, ALPHA, Period(0)
        ),
        from_=OWNER,
    )
    plan.append(
        "grant roles: ATOMIST, FUSE_MANAGER, ALPHA, WHITELIST, UPDATE_MARKETS_BALANCES"
    )

    # Wire the Aave market: functional fuse + its balance fuse + the USDC
    # substrate. Granting only USDC keeps the vault from touching other assets.
    sim.add_call(call=plasma_vault.add_fuses([BASE_AAVE_V3_SUPPLY_FUSE]), from_=OWNER)
    sim.add_call(
        call=plasma_vault.add_balance_fuse(AAVE_MARKET, BASE_AAVE_V3_BALANCE_FUSE),
        from_=OWNER,
    )
    sim.add_call(
        call=plasma_vault.grant_market_substrates(
            AAVE_MARKET, [_address_substrate(BASE_USDC)]
        ),
        from_=OWNER,
    )
    plan.append("add Aave V3 supply fuse + balance fuse, grant the USDC substrate")

    # Read the granted substrate set back so we can assert it is EXACTLY USDC.
    granted_substrates = sim.observe(plasma_vault.get_market_substrates(AAVE_MARKET))
    plan.append("read the granted substrate set back")

    # Oracle coverage: the vault must be able to price USDC. A fresh vault's
    # price manager delegates to the global middleware for assets without an
    # override, so this reads the effective price.
    usdc_price_obs = sim.observe(price_manager.get_asset_price(BASE_USDC))
    plan.append("verify oracle coverage for USDC")

    # Fund the depositor, then deposit into the vault. The whale -> depositor
    # transfer is SIMULATION ONLY (impersonated, validation disabled) and has NO
    # production equivalent -- a real depositor already holds their USDC. The
    # approve + deposit that follow are exactly what a real depositor signs.
    sim.add_call(call=usdc.transfer(DEPOSITOR, DEPOSIT_AMOUNT), from_=BASE_USDC_WHALE)
    sim.add_call(
        call=usdc.approve(preview.plasma_vault, DEPOSIT_AMOUNT), from_=DEPOSITOR
    )
    sim.add_call(call=plasma_vault.deposit(DEPOSIT_AMOUNT, DEPOSITOR), from_=DEPOSITOR)
    plan.append("fund the depositor and deposit 1,000 USDC")

    total_assets_after_deposit = sim.observe(plasma_vault.total_assets())
    vault_usdc_after_deposit = sim.observe(usdc.balance_of(preview.plasma_vault))

    # Strategy: the alpha supplies the deposited USDC to Aave V3, keeping a small
    # idle buffer back to avoid dust-rounding reverts.
    supply_amount = Amount(DEPOSIT_AMOUNT - SUPPLY_BUFFER)
    sim.execute([build_supply_action(supply_amount)])
    plan.append("alpha supplies ~999 USDC to Aave V3")

    total_assets_after_supply = sim.observe(plasma_vault.total_assets())
    aave_value_t0 = sim.observe(plasma_vault.total_assets_in_market(AAVE_MARKET))
    vault_usdc_after_supply_obs = sim.observe(usdc.balance_of(preview.plasma_vault))
    # What Aave itself holds for the vault, independent of the balance fuse.
    a_usdc_t0 = sim.observe(a_usdc.balance_of(preview.plasma_vault))

    # SIMULATION ONLY (time advancement): next_block shifts block.timestamp so a
    # year of Aave interest accrues inside one batch. There is no production
    # equivalent -- you wait, then re-read the position from a later block.
    # The update_markets_balances call below is NOT simulation-only: it is a real alpha
    # transaction, needed because the market value is cached and advancing time
    # alone would not move the vault's stored NAV.
    sim.next_block(time_shift_seconds=ONE_YEAR_SECONDS)
    sim.add_call(call=plasma_vault.update_markets_balances([AAVE_MARKET]), from_=ALPHA)
    aave_value_t1 = sim.observe(plasma_vault.total_assets_in_market(AAVE_MARKET))
    total_assets_t1 = sim.observe(plasma_vault.total_assets())
    a_usdc_t1 = sim.observe(a_usdc.balance_of(preview.plasma_vault))
    plan.append("advance one year and re-value the Aave position")
    plan.append("check the Aave valuation against the aToken balance")

    log.info("transaction plan:")
    for i, step in enumerate(plan, start=1):
        log.info("  %d. %s", i, step)

    result = sim.run()
    _assert_all_success(result)

    # ── Simulation done. Everything above only *described* the batch; sim.run()
    # is the single eth_simulateV1 call that executed it. From here we read the
    # recorded observations back and verify the outcome, failing loud on any
    # mismatch. ─────────────────────────────────────────────────────────────
    supply_amount_int = int(supply_amount)
    usdc_price = usdc_price_obs.value
    total_after_deposit = total_assets_after_deposit.value
    total_after_supply = total_assets_after_supply.value
    vault_usdc_after_supply = vault_usdc_after_supply_obs.value

    _check(usdc_price.amount > 0, "USDC has no oracle price -- vault cannot value it")
    # No unrelated permissions: the granted set is EXACTLY the USDC substrate, and
    # nothing else. Compare as sets (grant order is not guaranteed).
    granted = {bytes(s) for s in granted_substrates.value}
    _check(
        granted == {_address_substrate(BASE_USDC)},
        f"unexpected market substrates granted: {sorted(s.hex() for s in granted)}",
    )
    # Deposit credited the vault with the underlying.
    _check(
        total_after_deposit >= DEPOSIT_AMOUNT,
        f"deposit not credited to NAV: {total_after_deposit}",
    )
    _check(
        vault_usdc_after_deposit.value >= DEPOSIT_AMOUNT,
        "vault did not receive the deposited USDC",
    )
    # NAV is preserved across the supply: USDC moves into an Aave position ~1:1,
    # so the total may only move by Aave's scaled-balance dust, not by a real
    # gain or loss. Compare against the pre-supply NAV, not a loose lower bound.
    _check(
        abs(total_after_supply - total_after_deposit) <= NAV_DUST_TOLERANCE,
        f"supply moved NAV beyond dust: {total_after_deposit} -> {total_after_supply}",
    )
    # Exactly the buffered amount stayed behind as idle vault USDC.
    _check(
        vault_usdc_after_supply == DEPOSIT_AMOUNT - supply_amount_int,
        f"unexpected idle USDC after supply: {vault_usdc_after_supply}",
    )
    # A year of interest grows the position by at least 1%. The pinned block
    # yields about 3.1%; the margin allows a re-pin to a block with a lower rate.
    # A bare increase would also pass for a time shift of seconds.
    aave_growth = aave_value_t1.value - aave_value_t0.value
    _check(
        aave_value_t1.value * 100 >= aave_value_t0.value * 101,
        f"Aave position grew by less than 1% over the year: {aave_value_t0.value}"
        f" -> {aave_value_t1.value}",
    )
    # NAV grows by what the Aave position earned, within dust.
    nav_growth = total_assets_t1.value - total_after_supply
    _check(
        abs(nav_growth - aave_growth) <= NAV_DUST_TOLERANCE,
        f"NAV grew by {nav_growth}, the Aave position by {aave_growth}",
    )
    # The supplied USDC landed in the aToken (Aave's scaled-balance math rounds it
    # down by dust).
    _check(
        a_usdc_t0.value >= supply_amount_int - NAV_DUST_TOLERANCE,
        f"aToken balance below the supplied amount: {a_usdc_t0.value}",
    )
    # The balance fuse values what Aave holds. One that values another pool or
    # asset than the supply fuse uses would still pass every NAV check above, but
    # not this one (the tolerance covers the oracle round trip).
    for label, valued, held in (
        ("t0", aave_value_t0.value, a_usdc_t0.value),
        ("t1", aave_value_t1.value, a_usdc_t1.value),
    ):
        _check(
            abs(valued - held) <= NAV_DUST_TOLERANCE,
            f"Aave valuation {valued} != aToken balance {held} at {label}",
        )

    log.info(
        "OK -- USDC price=%s (dec=%s), NAV t0=%s -> t1=%s, gas_used=%s",
        usdc_price.amount,
        usdc_price.decimals,
        total_after_supply,
        total_assets_t1.value,
        result.gas_used,
    )
    return result


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    run_simulation(_connected_rpc())


if __name__ == "__main__":
    main()
