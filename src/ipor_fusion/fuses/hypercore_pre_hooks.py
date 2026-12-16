"""HyperCore pre-hooks (market 55): the vault configuration call that installs
the capital-flow and pending-action pre-hooks on their PlasmaVault selectors.

Status: preview, not production. The contracts behind it are under active development, the SDK follows only their official deployment, and interfaces may change or be removed between minor versions, with no backward compatibility; see ``ipor_fusion.about.PREVIEW_FEATURES``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from eth_typing import ChecksumAddress
from eth_utils import function_signature_to_4byte_selector, keccak

from ipor_fusion.core.contract import Call
from ipor_fusion.core.plasma_vault import PlasmaVault
from ipor_fusion.fuses.base import _validate_not_zero_address


def _selectors(*signatures: str) -> tuple[bytes, ...]:
    return tuple(function_signature_to_4byte_selector(s) for s in signatures)


#: PlasmaVault selectors ``HyperCorePendingActionPreHook`` is wired on.
HYPERCORE_PENDING_ACTION_SELECTORS: tuple[bytes, ...] = _selectors(
    "execute((address,bytes)[])",
    "updateMarketsBalances(uint256[])",
)
#: PlasmaVault selectors ``HyperCoreCapitalFlowPreHook`` is wired on: the
#: share-priced deposit and exit entry points.
HYPERCORE_CAPITAL_FLOW_SELECTORS: tuple[bytes, ...] = _selectors(
    "deposit(uint256,address)",
    "depositWithPermit(uint256,address,uint256,uint8,bytes32,bytes32)",
    "mint(uint256,address)",
    "withdraw(uint256,address,address)",
    "redeem(uint256,address,address)",
    "redeemFromRequest(uint256,address,address)",
)

#: What ``HyperCoreCapitalFlowPreHook.HYPERCORE_CAPITAL_FLOW_PRE_HOOK_ID()``
#: returns: the marker the action fuses identify the capital-flow hook by.
HYPERCORE_CAPITAL_FLOW_PRE_HOOK_ID: bytes = keccak(
    text="ipor.fusion.hypercore.CapitalFlowPreHook"
)
_CAPITAL_FLOW_MARKER_SELECTOR = function_signature_to_4byte_selector(
    "HYPERCORE_CAPITAL_FLOW_PRE_HOOK_ID()"
)


def capital_flow_pre_hook_id(hook: ChecksumAddress) -> Call[bytes]:
    """``HYPERCORE_CAPITAL_FLOW_PRE_HOOK_ID()`` on ``hook``: equal to
    :data:`HYPERCORE_CAPITAL_FLOW_PRE_HOOK_ID` on a capital-flow hook; the
    pending-action hook reverts. The decode ignores data past the first word,
    which the action fuses reject: ``read_hypercore_pre_hook_check`` compares
    the raw answer instead."""
    return Call(to=hook, data=_CAPITAL_FLOW_MARKER_SELECTOR, output_types=("bytes32",))


@dataclass(frozen=True, slots=True, kw_only=True)
class HyperCorePreHookWiring:
    """The two pre-hooks of a HyperCore vault, each on its own selectors.

    Each hook reverts ``HyperCorePreHookWrongSelector`` under the other's
    selectors. A deposit or exit selector without the capital-flow hook runs no
    HyperCore code, so the action fuses refuse to open Core exposure. Neither
    hook takes pre-hook substrates. The hook addresses are per deployment
    (``ipor-abi``).

    The capital-flow hook refreshes the market through the vault's own
    ``updateMarketsBalances``: the vault must hold
    ``Roles.UPDATE_MARKETS_BALANCES_ROLE`` itself, with no execution delay, or
    every deposit and exit reverts. The vault authorizes that self-call against
    itself, so a deposit or exit relayed through the ContextManager works like a
    direct one. A vault built from a PlasmaVault implementation older than
    that rule authorizes it against the context sender instead: there a
    relayed deposit or exit reverts unless the sender itself holds
    ``UPDATE_MARKETS_BALANCES_ROLE``, so relayed calls on those selectors are
    unsupported.
    """

    #: The pending-action selectors, then the capital-flow ones.
    selectors: ClassVar[tuple[bytes, ...]] = (
        HYPERCORE_PENDING_ACTION_SELECTORS + HYPERCORE_CAPITAL_FLOW_SELECTORS
    )

    capital_flow_hook: ChecksumAddress
    pending_action_hook: ChecksumAddress

    def __post_init__(self) -> None:
        _validate_not_zero_address(self.capital_flow_hook, "capital_flow_hook")
        _validate_not_zero_address(self.pending_action_hook, "pending_action_hook")
        # Case-insensitive: the annotation is not enforced at run time, and one
        # hook on all eight selectors would freeze the vault's flows.
        if self.capital_flow_hook.lower() == self.pending_action_hook.lower():
            raise ValueError("capital_flow_hook and pending_action_hook must differ")

    @property
    def implementations(self) -> tuple[ChecksumAddress, ...]:
        """The hook of each of :attr:`selectors`, in the same order."""
        return (self.pending_action_hook,) * len(HYPERCORE_PENDING_ACTION_SELECTORS) + (
            self.capital_flow_hook,
        ) * len(HYPERCORE_CAPITAL_FLOW_SELECTORS)

    def set_pre_hook_implementations(self, vault: PlasmaVault) -> Call[None]:
        """``setPreHookImplementations`` installing both hooks on ``vault``
        (PRE_HOOKS_MANAGER only). A selector holds one pre-hook, so this
        replaces any hook already on :attr:`selectors`."""
        selectors = self.selectors
        return vault.set_pre_hook_implementations(
            list(selectors), list(self.implementations), [[] for _ in selectors]
        )
