"""Bootstrap the roles of a fresh Base vault with production execution delays.

The other from-scratch examples grant every role with ``Period(0)`` to stay
legible. Production vaults put execution delays on their governance roles, and
then the order of the grants matters. A role's delay applies to every
restricted call its holder makes, ``grantRole`` included: once OWNER's delay is
14 days, each grant OWNER makes waits 14 days. Each grantor therefore makes its
grants before its own delay goes up. This example clones a vault and bootstraps
its roles in that order, and does nothing else:

  1. preview the clone's addresses and print the unsigned creation calldata;
  2. clone the vault, which grants OWNER only OWNER_ROLE, with no delay;
  3. OWNER grants GUARDIAN and ATOMIST, each to its own account;
  4. ATOMIST grants ALPHA, UPDATE_MARKETS_BALANCES and FUSE_MANAGER;
  5. OWNER sets the floors: the minimal execution delays of OWNER, ATOMIST
     and FUSE_MANAGER;
  6. ATOMIST re-grants FUSE_MANAGER with a 3-day delay;
  7. OWNER re-grants ATOMIST with a 3-day delay;
  8. OWNER re-grants itself OWNER with a 14-day delay, last;
  9. read back every holder's role and delay, and every floor, and print the
     delays next to the ones the docs recommend; check that OWNER holds
     neither ADMIN_ROLE nor any role the bootstrap gives to another account.

Steps 3 to 8 follow the docs' canonical order (ipor.io/docs -> build-on-fusion
-> atomists -> vault-configuration-step-by-step ->
timelocks-and-execution-delays -> developer reference, "Enabling Timelocks:
Canonical Call Order"): the grants, GUARDIAN's first, then the floors, then the
re-grants. The re-grants go bottom-up: FUSE_MANAGER first, then ATOMIST, then
OWNER. A floor makes the access manager refuse any later grant of its role with
a shorter delay, so the grants without a delay come before it. A floor does not
change a delay already granted: re-granting a role to its holder does, and a
raised delay applies at once. A real bootstrap configures the vault (fuses,
substrates, fees) between steps 4 and 6, while ATOMIST and FUSE_MANAGER still
act without a delay. After step 8, every further call by OWNER, ATOMIST or
FUSE_MANAGER goes through schedule, wait and execute:
``timelocked_governance_arbitrum.py`` shows that flow.

Grant delays (the time before a new member's role activates) need ADMIN_ROLE,
which ``clone`` leaves unheld; ``cloneSupervised``, which only the factory's
MAINTENANCE_MANAGER_ROLE may call, gives it to that caller. This example sets
none.

Steps 2 to 9 run as one ``eth_simulateV1`` batch against a pinned Base block --
nothing is signed or broadcast. In production each grant is a transaction its
grantor signs: OWNER's from a cold multisig, ATOMIST's from its own. So is the
floors call, which OWNER sends to the vault.

Run it (the shell snippets assume a POSIX shell -- bash or zsh):

    export BASE_PROVIDER_URL="https://base-mainnet.g.alchemy.com/v2/YOUR_KEY"
    uv run python examples/timelocked_bootstrap_base.py

The provider must be an archive node that implements ``eth_simulateV1`` (Alchemy
and other geth/reth-based providers do).
"""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import Mapping
from typing import NamedTuple, TypedDict

import requests
from eth_abi import encode
from eth_typing import ChecksumAddress
from eth_utils import function_signature_to_4byte_selector

from ipor_fusion import (
    AccessManager,
    Call,
    FusionFactory,
    PlasmaVault,
    Roles,
    RpcClient,
    SimulationResult,
    VaultSimulator,
    Web3Context,
    is_simulate_v1_supported,
    parse_checksum_address,
)
from ipor_fusion.types import ChainId, Period

log = logging.getLogger("timelocked_bootstrap_base")

# ── IPOR / Base infrastructure at PINNED_BLOCK (do NOT change) ───────────────
# Provenance: https://github.com/IPOR-Labs/ipor-abi ->
# mainnet/mainnet-base-fusion/addresses.json (the registry name is quoted next
# to each).

BASE_CHAIN_ID = ChainId(8453)

# "IporFusionFactoryProxy" on Base. Its clone(...) takes the six args in clone_args().
BASE_FUSION_FACTORY = parse_checksum_address(
    "0x1455717668fA96534f675856347A973fA907e922"
)

# "USDC" on Base, the vault's accounting asset.
BASE_USDC = parse_checksum_address("0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913")

# ── Delays the docs recommend (do NOT change) ────────────────────────────────

# From timelocks-and-execution-delays (as above): OWNER and ATOMIST in "The
# Three Shields", FUSE_MANAGER in the developer reference's canonical call
# order, GUARDIAN in "The Guardian", ALPHA in the FAQ. The docs give none for
# UPDATE_MARKETS_BALANCES. run_simulation prints these delays next to the ones
# it reads back and never asserts them: the policy belongs to the docs.
DOCS_RECOMMENDED_DELAYS: Mapping[Roles, Period] = {
    Roles.OWNER_ROLE: Period(14 * Period.DAY),
    Roles.ATOMIST_ROLE: Period(3 * Period.DAY),
    Roles.FUSE_MANAGER_ROLE: Period(3 * Period.DAY),
    Roles.GUARDIAN_ROLE: Period(0),
    Roles.ALPHA_ROLE: Period(0),
}

# ── Simulation parameters (safe to adjust) ───────────────────────────────────
#
# The four actors are impersonated simulation accounts: the simulator runs with
# validation disabled, so it can act as any address without its key. They are
# NOT accounts you control. Three of them are Anvil accounts, whose keys are
# public: replace all four with your own accounts before sending any grant.
#
# They are four distinct addresses on purpose, because no two of these roles
# may share a key in production:
#   OWNER    -- the root of the vault: administers OWNER, ATOMIST and GUARDIAN.
#               A rarely used cold multisig.
#   ATOMIST  -- configures the vault and administers the operational roles.
#               Separate from OWNER, so a compromised atomist key cannot also
#               change OWNER's, ATOMIST's or GUARDIAN's delays, nor any floor
#               (ipor.io/docs -> build-on-fusion -> atomists ->
#               vault-configuration-step-by-step -> access-management,
#               "Strict Key Separation").
#   GUARDIAN -- cancels scheduled operations, except role changes such as
#               grantRole, and pauses the vault. It must not share a key with
#               the roles whose operations it cancels.
#   ALPHA    -- the online operator; drives execute() within what the slow
#               roles allow. Collapsing it into a governance role means a
#               compromised alpha key becomes governance control.

# The owner. Any address; here it happens to be a random EOA.
OWNER = parse_checksum_address("0x533ac556E288625B267bD71B7928E0a8B46DcE82")

# The atomist, which also holds FUSE_MANAGER. Anvil account #1.
ATOMIST = parse_checksum_address("0x70997970C51812dc3A010C7d01b50e0d17dc79C8")

# The guardian. Anvil account #2.
GUARDIAN = parse_checksum_address("0x3C44CdDdB6a900fa2b585dd299e03d12FA4293BC")

# The alpha operator, which also refreshes market balances. Anvil account #0.
ALPHA = parse_checksum_address("0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266")

# The actors' constant names, for the logs.
_ACTOR_NAMES = {
    OWNER: "OWNER",
    ATOMIST: "ATOMIST",
    GUARDIAN: "GUARDIAN",
    ALPHA: "ALPHA",
}

# The delays this vault ends up with, which step 5 also sets as the roles'
# floors. Changing one later is a grant by the role's admin, scheduled when the
# admin has a delay (every admin here does after step 8). Once it executes, a
# raised delay applies at once, and a lowered one only after the difference
# between the two (timelocked_governance_arbitrum.py, module docstring). A
# delay below the floor needs the floor lowered first. The offline test holds
# these equal to DOCS_RECOMMENDED_DELAYS.
OWNER_DELAY = Period(14 * Period.DAY)
ATOMIST_DELAY = Period(3 * Period.DAY)
FUSE_MANAGER_DELAY = Period(3 * Period.DAY)

# Pinned Base block. Pinning makes the simulation deterministic and immune to
# mainnet state drift. It requires an archive node that can serve state at this
# height -- if your provider cannot (an error mentioning missing trie/state, or a
# pruned block), BUMP THIS to a recent Base block your node can reach.
PINNED_BLOCK = 46538100  # Base, ~2026-05-27


# ── Inlined helpers (kept local so this file is self-contained) ──────────────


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
        "asset_name": "IPOR USDC Timelocked Vault (example)",
        "asset_symbol": "ipUSDCtl",
        "underlying_token": BASE_USDC,
        # The redemption delay is a separate setting, outside this example: it
        # stays 0 here. The factory's NatSpec recommends a value above 0
        # (ipor-fusion, contracts/factory/FusionFactory.sol, clone).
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


def _actor(address: ChecksumAddress) -> str:
    """The constant name of a simulation actor, for the logs."""
    return _ACTOR_NAMES[address]


class RoleGrant(NamedTuple):
    """One ``grantRole``: ``sender`` grants ``role`` to ``account`` with ``delay``.

    ``sender`` must hold the role's admin role. Granting a role to an account
    that already holds it changes the account's delay.
    """

    sender: ChecksumAddress
    role: Roles
    account: ChecksumAddress
    delay: Period

    def call(self, access_manager: AccessManager) -> Call[None]:
        return access_manager.grant_role(self.role, self.account, self.delay)

    def describe(self) -> str:
        return (
            f"{_actor(self.sender)} grants {self.role.name} to "
            f"{_actor(self.account)}, delay {self.delay}s"
        )


def initial_grants() -> list[RoleGrant]:
    """Steps 3 and 4: every role to its holder, with no delay, before the floors."""
    return [
        # 3. OWNER administers ATOMIST and GUARDIAN. GUARDIAN first: it is the
        #    emergency brake, and it keeps no delay, so it can cancel and pause
        #    at once.
        RoleGrant(OWNER, Roles.GUARDIAN_ROLE, GUARDIAN, Period(0)),
        RoleGrant(OWNER, Roles.ATOMIST_ROLE, ATOMIST, Period(0)),
        # 4. ATOMIST administers the operational roles. ALPHA keeps no delay:
        #    it acts only within the bounds the slow roles set.
        RoleGrant(ATOMIST, Roles.ALPHA_ROLE, ALPHA, Period(0)),
        RoleGrant(ATOMIST, Roles.UPDATE_MARKETS_BALANCES_ROLE, ALPHA, Period(0)),
        RoleGrant(ATOMIST, Roles.FUSE_MANAGER_ROLE, ATOMIST, Period(0)),
        # A real bootstrap installs fuses and grants substrates here.
    ]


def floors() -> dict[Roles, Period]:
    """Step 5: each role's minimal execution delay.

    This vault sets each floor to the role's final delay, the strictest choice:
    no delay can drop until OWNER lowers the floor. A floor below the delay
    leaves the admin room to lower the delay down to it. The docs' canonical
    call order gives these same values as its example (step 4, "Floors").
    """
    return {
        Roles.OWNER_ROLE: OWNER_DELAY,
        Roles.ATOMIST_ROLE: ATOMIST_DELAY,
        Roles.FUSE_MANAGER_ROLE: FUSE_MANAGER_DELAY,
    }


def floors_call(vault: PlasmaVault) -> Call[None]:
    """The vault call that sets ``floors()``; OWNER sends it."""
    return vault.set_minimal_execution_delays_for_roles(list(floors().items()))


def delay_regrants() -> list[RoleGrant]:
    """Steps 6 to 8: the delays go up, each grantor's own last.

    A grantor's own delay applies to its grants, so each grantor makes all of
    its grants before its delay goes up: ATOMIST before step 7, OWNER before
    step 8. Swap steps 7 and 8 and OWNER's re-grant of ATOMIST has to be
    scheduled and wait 14 days.
    """
    return [
        # 6. FUSE_MANAGER installs fuses, and a malicious fuse can drain the
        #    vault: it gets the ATOMIST tier's delay. The docs prefer a dedicated
        #    time-locked account for it (access-management, "Fuse Manager Role");
        #    it shares ATOMIST's here to keep the example short.
        RoleGrant(ATOMIST, Roles.FUSE_MANAGER_ROLE, ATOMIST, FUSE_MANAGER_DELAY),
        # 7. ATOMIST's grants are done; its delay goes up.
        RoleGrant(OWNER, Roles.ATOMIST_ROLE, ATOMIST, ATOMIST_DELAY),
        # 8. OWNER's grants are done; its delay goes up, last.
        RoleGrant(OWNER, Roles.OWNER_ROLE, OWNER, OWNER_DELAY),
    ]


def bootstrap_grants() -> list[RoleGrant]:
    """Every grant of the bootstrap, in order; the floors go between the two parts."""
    return initial_grants() + delay_regrants()


def minimal_delay_call(
    access_manager_address: ChecksumAddress, role: Roles
) -> Call[Period]:
    """A role's floor, ``IporFusionAccessManager.getMinimalExecutionDelayForRole``.

    The SDK has no wrapper for this getter, so the example builds the ``Call``.
    """
    return Call(
        to=access_manager_address,
        data=function_signature_to_4byte_selector(
            "getMinimalExecutionDelayForRole(uint64)"
        )
        + encode(["uint64"], [role]),
        output_types=["uint256"],
        decoder=Period,
    )


def final_delays() -> dict[tuple[Roles, ChecksumAddress], Period]:
    """Each (role, holder) the bootstrap leaves behind, with its delay.

    A later grant of the same role to the same account replaces the earlier
    delay, as it does on-chain. The clone's own OWNER grant is not in
    ``bootstrap_grants``, and step 8 replaces it.
    """
    return {(g.role, g.account): g.delay for g in bootstrap_grants()}


def roles_owner_must_not_hold() -> list[Roles]:
    """ADMIN_ROLE, and every role the bootstrap gives to another account."""
    others = {role for role, account in final_delays() if account != OWNER}
    return sorted(others | {Roles.ADMIN_ROLE})


# ── Simulation (clone + role bootstrap, no broadcast) ────────────────────────


def _add_grants(
    sim: VaultSimulator,
    access_manager: AccessManager,
    grants: list[RoleGrant],
    plan: list[str],
) -> None:
    """Queue each grant from its sender, and note it in the plan."""
    for grant in grants:
        sim.add_call(
            call=grant.call(access_manager), from_=grant.sender, label=grant.describe()
        )
        plan.append(grant.describe())


def run_simulation(rpc: RpcClient) -> SimulationResult:
    """Clone a vault and bootstrap its roles with their delays in one batch."""
    ctx = Web3Context(rpc=rpc, chain_id=BASE_CHAIN_ID).at_block(PINNED_BLOCK)
    factory = FusionFactory(BASE_FUSION_FACTORY)

    # 1. Predict the stack's addresses (eth_call, no gas, no state change). The
    #    prediction holds only if no other clone lands first; see below.
    preview = factory.clone(**clone_args()).call(ctx)
    log.info(
        "predicted vault=%s access_manager=%s (index=%d)",
        preview.plasma_vault,
        preview.access_manager,
        preview.index,
    )
    log.info("unsigned clone calldata: 0x%s", unsigned_clone_calldata().hex())
    access_manager = AccessManager(preview.access_manager)

    # The whole flow runs as ONE eth_simulateV1 batch. Read it as
    # "simulation -> production":
    #   - sim.add_call(call=X, from_=S) -> a transaction with X.calldata that
    #     S signs (a multisig transaction for OWNER and ATOMIST).
    #   - read = sim.observe(X), then read.value -> X.call(ctx), a plain read.
    # SIMULATION ONLY (per-call senders): `from_` lets one process act as OWNER
    # and as ATOMIST, because in simulation they are addresses with no keys.
    # In production they are two separate signers on separate systems, and that
    # separation is what the delays protect.
    sim = VaultSimulator(rpc=rpc, block=PINNED_BLOCK)
    plan: list[str] = []

    # 2. The clone MUST be the first queued call. The sub-factories deploy each
    #    component with plain CREATE (`Clones.clone`), so its address follows the
    #    sub-factory's nonce, not the clone's arguments: any earlier call that
    #    makes them deploy anything shifts every address previewed above.
    sim.add_call(call=factory.clone(**clone_args()), from_=OWNER, label="clone")
    plan.append("deploy the vault stack (clone); OWNER holds OWNER_ROLE, delay 0")

    # 3. to 8. Every call goes out directly: each sender still has no delay
    #    when it sends one.
    _add_grants(sim, access_manager, initial_grants(), plan)
    floor_delays = floors()
    sim.add_call(
        call=floors_call(PlasmaVault(preview.plasma_vault)), from_=OWNER, label="floors"
    )
    plan.append(
        "OWNER sets the floors: "
        + ", ".join(f"{role.name} {delay}s" for role, delay in floor_delays.items())
    )
    _add_grants(sim, access_manager, delay_regrants(), plan)

    # 9. Read every holder's role and every floor back.
    expected = final_delays()
    statuses = {key: sim.observe(access_manager.has_role(*key)) for key in expected}
    floor_reads = {
        role: sim.observe(minimal_delay_call(preview.access_manager, role))
        for role in floor_delays
    }
    owner_reads = {
        role: sim.observe(access_manager.has_role(role, OWNER))
        for role in roles_owner_must_not_hold()
    }
    plan.append(
        "read back every holder's role and delay, every floor, and that OWNER "
        "holds neither ADMIN_ROLE nor any role of another account"
    )

    log.info("transaction plan:")
    for i, step in enumerate(plan, start=1):
        log.info("  %d. %s", i, step)

    result = sim.run()
    _assert_all_success(result)

    # ── Simulation done. Everything above only *described* the batch; sim.run()
    # is the single eth_simulateV1 call that executed it. From here we read the
    # recorded observations back and verify the outcome. ──────────────────────
    for (role, account), status in statuses.items():
        held = status.value
        _check(held.is_member, f"{_actor(account)} does not hold {role.name}")
        _check(
            held.execution_delay == expected[(role, account)],
            f"{_actor(account)} holds {role.name} with a delay of "
            f"{held.execution_delay}s, not {expected[(role, account)]}s",
        )
        recommended = DOCS_RECOMMENDED_DELAYS.get(role)
        log.info(
            "%s holds %s with a delay of %ss (%s)",
            _actor(account),
            role.name,
            held.execution_delay,
            "the docs give no recommendation"
            if recommended is None
            else f"docs recommend {recommended}s",
        )
    for role, read in floor_reads.items():
        _check(
            read.value == floor_delays[role],
            f"the floor of {role.name} is {read.value}s, not {floor_delays[role]}s",
        )
        log.info("the floor of %s is %ss", role.name, read.value)
    for role, read in owner_reads.items():
        _check(not read.value.is_member, f"OWNER also holds {role.name}")

    log.info(
        "OK -- %d role holders in place, each with its delay; %d floors set",
        len(expected),
        len(floor_reads),
    )
    return result


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    run_simulation(_connected_rpc())


if __name__ == "__main__":
    main()
