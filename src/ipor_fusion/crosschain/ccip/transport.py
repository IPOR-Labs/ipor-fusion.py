"""The Chainlink CCIP transport: ``CCIPMessageSent`` in, ``ccipReceive`` from
the Router out."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field

from eth_typing import ChecksumAddress
from eth_utils import to_checksum_address

from ipor_fusion.core.logs import RawLog
from ipor_fusion.crosschain.ccip.codec import (
    CCIP_MESSAGE_SENT_TOPIC,
    Any2EVMMessage,
    CcipMessageSent,
    EVMTokenAmount,
    MessageV1,
    ccip_receive_calldata,
    evm_address,
)
from ipor_fusion.crosschain.ccip.contracts import (
    CcipCrosschainDispatcher,
    CcipCrosschainExecutor,
)
from ipor_fusion.crosschain.logs import log_address, log_topic0
from ipor_fusion.crosschain.messages import CrosschainTransportKind
from ipor_fusion.crosschain.transport import (
    SYNTHETIC_TOKEN_SOURCE,
    CrosschainTransport,
    DeliveryCall,
    OutboundMessage,
    gas_for_exact_call,
    transfer_call,
)
from ipor_fusion.types import (
    ZERO_ADDRESS,
    Amount,
    CcipChainSelector,
    ChainId,
    Decimals,
)

_logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class CcipChain:
    """Per-chain CCIP wiring for one bridged asset. ``token_source`` is the
    address impersonated to credit delivered tokens (the real path mints
    through CCTP, which a simulation cannot drive); leave it ``None`` to have
    the simulator fund ``SYNTHETIC_TOKEN_SOURCE`` by a storage override.
    ``local_decimals`` must be explicit so the relay can reject unsafe
    cross-decimal token credits.

    ``on_ramps`` are the only contracts on this chain whose
    ``CCIPMessageSent`` logs become messages. Read them with
    ``ccip_on_ramps`` at the block of the simulation. The router names the
    current OnRamp of a lane, so to read a message sent before a lane was
    upgraded, add the earlier one::

        on_ramps=ccip_on_ramps(ctx, router, selectors) | {earlier_on_ramp}

    Take such an address from a source you trust, never from the logs being
    read."""

    chain_id: ChainId
    chain_selector: CcipChainSelector
    router: ChecksumAddress
    token: ChecksumAddress
    local_decimals: Decimals
    on_ramps: frozenset[ChecksumAddress] = field(kw_only=True)
    token_source: ChecksumAddress | None = None

    def __post_init__(self) -> None:
        if not 0 <= self.local_decimals <= 255:
            raise ValueError(
                f"local_decimals must fit uint8, got {self.local_decimals}"
            )
        on_ramps = frozenset(map(to_checksum_address, self.on_ramps))
        if not on_ramps or ZERO_ADDRESS in on_ramps:
            raise ValueError("on_ramps needs at least one address, none of them zero")
        object.__setattr__(self, "on_ramps", on_ramps)

    @property
    def credit_source(self) -> ChecksumAddress:
        return self.token_source or SYNTHETIC_TOKEN_SOURCE


class CcipTransport(CrosschainTransport):
    """The Chainlink CCIP transport (``CcipCrosschain*``)."""

    transport_kind = CrosschainTransportKind.CHAINLINK_CCIP

    def __init__(self, chains: Iterable[CcipChain]) -> None:
        self._chains: dict[ChainId, CcipChain] = {}
        self._by_selector: dict[CcipChainSelector, CcipChain] = {}
        for chain in chains:
            if chain.chain_id in self._chains:
                raise ValueError(f"duplicate CCIP chain_id {chain.chain_id}")
            if chain.chain_selector in self._by_selector:
                configured = self._by_selector[chain.chain_selector]
                raise ValueError(
                    f"CCIP chain_selector {chain.chain_selector} configured for "
                    f"chains {configured.chain_id} and {chain.chain_id}"
                )
            self._chains[chain.chain_id] = chain
            self._by_selector[chain.chain_selector] = chain

    @property
    def chain_ids(self) -> frozenset[ChainId]:
        return frozenset(self._chains)

    def chain(self, chain_id: ChainId) -> CcipChain:
        return self._chains[chain_id]

    def synthetic_credit_tokens(self, chain_id: ChainId) -> tuple[ChecksumAddress, ...]:
        chain = self._chains[chain_id]
        return () if chain.token_source else (chain.token,)

    def executor(self, address: ChecksumAddress) -> CcipCrosschainExecutor:
        return CcipCrosschainExecutor(address)

    def dispatcher(self, address: ChecksumAddress) -> CcipCrosschainDispatcher:
        return CcipCrosschainDispatcher(address)

    def outbound_messages(
        self, src_chain_id: ChainId, logs: Iterable[RawLog]
    ) -> list[OutboundMessage]:
        """The messages among ``logs`` that an OnRamp in the source chain's
        ``on_ramps`` emitted. A ``CCIPMessageSent`` log of any other contract
        is skipped with a warning, without being decoded."""
        src = self._chains[src_chain_id]
        messages = []
        for log in logs:
            if log_topic0(log) != CCIP_MESSAGE_SENT_TOPIC:
                continue
            emitter = log_address(log)
            if emitter not in src.on_ramps:
                _logger.warning(
                    "chain %s: skipping a CCIPMessageSent log emitted by %s, "
                    "which is not a configured OnRamp",
                    src.chain_id,
                    emitter,
                )
                continue
            messages.append(self._from_event(src, CcipMessageSent.from_log(log)))
        return messages

    def _from_event(self, src: CcipChain, sent: CcipMessageSent) -> OutboundMessage:
        message = sent.message
        if message.source_chain_selector != src.chain_selector:
            raise ValueError(
                f"CCIP source selector {message.source_chain_selector} != "
                f"configured {src.chain_selector}"
            )
        dst = self._by_selector.get(message.dest_chain_selector)
        if dst is None:
            raise ValueError(
                f"CCIP message to unconfigured selector {message.dest_chain_selector}"
            )
        token_amount = Amount(0)
        if message.token_transfer:
            # The codec admits at most one transfer (MAX_NUMBER_OF_TOKENS = 1).
            transfer = message.token_transfer[0]
            dest_token = evm_address(transfer.dest_token_address)
            if dest_token != dst.token:
                raise ValueError(f"CCIP transfer of {dest_token}, expected {dst.token}")
            if src.local_decimals != dst.local_decimals:
                raise ValueError(
                    "CCIP relay simulation needs equal token decimals on both "
                    f"chains (src {src.chain_id}: {src.local_decimals}, dst "
                    f"{dst.chain_id}: {dst.local_decimals})"
                )
            token_amount = transfer.amount
        return OutboundMessage(
            transport_kind=self.transport_kind,
            message_id=sent.message_id,
            src_chain_id=src.chain_id,
            dst_chain_id=dst.chain_id,
            sender=message.sender_address,
            receiver=message.receiver_address,
            payload=message.data,
            token_amount=token_amount,
            raw=message,
        )

    def delivery_calls(self, message: OutboundMessage) -> list[DeliveryCall]:
        src = self._chains[message.src_chain_id]
        dst = self._chains[message.dst_chain_id]
        calls = []
        token_amounts: tuple[EVMTokenAmount, ...] = ()
        if message.token_amount:
            calls.append(
                transfer_call(
                    dst.token, dst.credit_source, message.receiver, message.token_amount
                )
            )
            token_amounts = (EVMTokenAmount(dst.token, message.token_amount),)
        data = ccip_receive_calldata(
            Any2EVMMessage(
                message_id=message.message_id,
                source_chain_selector=src.chain_selector,
                sender=message.sender,
                data=message.payload,
                dest_token_amounts=token_amounts,
            )
        )
        calls.append(
            DeliveryCall(
                to=message.receiver,
                data=data,
                from_=dst.router,
                label=f"ccip_receive:{message.message_id.hex()[:8]}",
                gas=_receive_gas(message, data),
            )
        )
        return calls


def _receive_gas(message: OutboundMessage, data: bytes) -> int:
    """The Router calls ``ccipReceive`` with exactly the message's
    ``ccipReceiveGasLimit`` (``Router.routeMessage``, exact-gas call), and the
    receivers derive their command gas budgets from it, so the node's default
    call gas would make a delivery pass or fail by what else shares its block."""
    if not isinstance(message.raw, MessageV1):
        raise TypeError("a CCIP delivery needs the decoded MessageV1 as raw")
    return gas_for_exact_call(message.raw.ccip_receive_gas_limit, data)
