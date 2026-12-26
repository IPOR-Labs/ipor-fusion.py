"""The transport seam: how outbound crosschain messages are found in
simulation logs and replayed as inbound calls on the destination chain.

The contracts abstract the bridge behind executor/dispatcher pairs; the SDK
mirrors that with ``CrosschainTransport``. An implementation knows, per chain,
which contract emits the outbound event (LayerZero ``EndpointV2`` or a CCIP
``OnRamp``), how to decode the message, and which contract the destination
receiver expects as ``msg.sender`` on delivery (the endpoint or the Router).
``eth_simulateV1`` accepts any ``from``, so a delivery is just a call from that
address; no bridge, relayer or mock bytecode is involved and the real
executor, dispatcher and factory code runs on both sides.

Token legs (Stargate taxi, CCIP token transfer) also credit the receiver by an
impersonated ``transfer`` from a ``token_source`` that holds the asset on the
destination chain, in place of the pool release or CCTP mint the bridge would
do.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass
from typing import ClassVar

from eth_typing import ChecksumAddress
from eth_utils import to_checksum_address

from ipor_fusion.core.contract import _encode_calldata
from ipor_fusion.core.logs import RawLog
from ipor_fusion.crosschain.contracts import CrosschainDispatcher, CrosschainExecutor
from ipor_fusion.crosschain.messages import CrosschainTransportKind
from ipor_fusion.types import Amount, ChainId, MessageId


@dataclass(frozen=True, slots=True)
class OutboundMessage:
    """One crosschain message found in a source chain's simulation logs.

    ``payload`` is the application envelope (``CrosschainMessages`` or
    ``CcipMessages`` bytes); ``token_amount`` is the asset credit the delivery
    carries, in the destination's local decimals (0 for a plain message).
    ``raw`` keeps the decoded transport frame for inspection.
    """

    transport_kind: CrosschainTransportKind
    message_id: MessageId
    src_chain_id: ChainId
    dst_chain_id: ChainId
    sender: ChecksumAddress
    receiver: ChecksumAddress
    payload: bytes
    token_amount: Amount = Amount(0)
    raw: object = None


@dataclass(frozen=True, slots=True)
class DeliveryCall:
    """One call to queue on the destination chain to deliver a message.

    ``gas`` is the transaction gas limit of the call; ``None`` leaves it to the
    node, whose default depends on the other calls in the block (reth splits
    the unclaimed block gas evenly between the calls that name none)."""

    to: ChecksumAddress
    data: bytes
    from_: ChecksumAddress
    label: str
    gas: int | None = None


class CrosschainTransport(ABC):
    """A bridge as seen by the simulation relay and the wrappers."""

    transport_kind: ClassVar[CrosschainTransportKind]

    @property
    @abstractmethod
    def chain_ids(self) -> frozenset[ChainId]:
        """The chains this transport is configured for."""

    @abstractmethod
    def outbound_messages(
        self, src_chain_id: ChainId, logs: Iterable[RawLog]
    ) -> list[OutboundMessage]:
        """Every message this transport sent from ``src_chain_id`` in ``logs``
        (raw log dicts, as ``SimulatedCallResult.logs`` carries them)."""

    @abstractmethod
    def delivery_calls(self, message: OutboundMessage) -> list[DeliveryCall]:
        """The calls that deliver ``message`` on its destination, in order."""

    def synthetic_credit_tokens(self, chain_id: ChainId) -> tuple[ChecksumAddress, ...]:
        """Tokens credited on ``chain_id`` from ``SYNTHETIC_TOKEN_SOURCE``
        because the chain names no real holder to impersonate."""
        return ()

    @abstractmethod
    def executor(self, address: ChecksumAddress) -> CrosschainExecutor:
        """Wrap an executor of this transport."""

    @abstractmethod
    def dispatcher(self, address: ChecksumAddress) -> CrosschainDispatcher:
        """Wrap a dispatcher of this transport."""


#: The address impersonated to credit delivered tokens when a chain names no
#: ``token_source``; ``CrosschainSimulator`` funds it by a storage override.
SYNTHETIC_TOKEN_SOURCE: ChecksumAddress = to_checksum_address(
    "0x0000000000000000000000000000000000c0ffee"
)


def transfer_call(
    token: ChecksumAddress, source: ChecksumAddress, to: ChecksumAddress, amount: Amount
) -> DeliveryCall:
    return DeliveryCall(
        to=token,
        data=_encode_calldata("transfer(address,uint256)", to, amount),
        from_=source,
        label=f"token_credit:{to}",
    )


def gas_for_exact_call(call_gas: int, data: bytes) -> int:
    """The transaction gas limit that leaves exactly ``call_gas`` to the
    callee's top-level frame: ``call_gas`` plus the intrinsic gas of ``data``
    (21,000 plus 4 per zero and 16 per nonzero calldata byte, EIP-2028)."""
    zeros = data.count(0)
    return call_gas + 21_000 + 4 * zeros + 16 * (len(data) - zeros)
