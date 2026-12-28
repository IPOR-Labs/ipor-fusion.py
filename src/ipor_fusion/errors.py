from __future__ import annotations

import logging
import re
from collections.abc import Iterable

from eth_abi import decode as abi_decode
from eth_abi import is_encodable_type
from eth_abi.grammar import normalize
from eth_typing import ChecksumAddress
from eth_utils import function_signature_to_4byte_selector, to_checksum_address
from web3 import Web3
from web3.exceptions import TimeExhausted, Web3RPCError
from web3.types import Nonce, RPCResponse, TxParams, TxReceipt

from ipor_fusion.abi_signature import split_param_types
from ipor_fusion.fusion_errors import (
    FUSION_ERROR_SIGNATURES,
    RETIRED_FUSION_ERROR_SIGNATURES,
)
from ipor_fusion.onchain_text import sanitize_onchain_text
from ipor_fusion.redaction import redact_provider_urls
from ipor_fusion.types import TxHash

log = logging.getLogger(__name__)

PANIC_CODES: dict[int, str] = {
    0x00: "generic compiler panic",
    0x01: "assert failure",
    0x11: "arithmetic overflow/underflow",
    0x12: "division or modulo by zero",
    0x21: "enum conversion out of bounds",
    0x22: "incorrectly encoded storage byte array",
    0x31: "pop on empty array",
    0x32: "array index out of bounds",
    0x41: "out of memory",
    0x51: "zero-initialized function pointer",
}

ERROR_SELECTOR = bytes.fromhex("08c379a0")
PANIC_SELECTOR = bytes.fromhex("4e487b71")

#: Registered custom errors: selector -> (name, ABI parameter types).
CUSTOM_ERRORS: dict[bytes, tuple[str, tuple[str, ...]]] = {}

_SIGNATURE_RE = re.compile(r"^(\w+)\(.*\)$")
_SPACE_AROUND_DELIMITERS = re.compile(r"\s*([(),\[\]])\s*")
# eth_abi encodes ``function`` as ``bytes24``, but the selector hashes ``function``.
_FUNCTION_TYPE = re.compile(r"\bfunction\b")


def register_custom_errors(signatures: Iterable[str]) -> None:
    """Register ``Name(type,type)`` custom error signatures so their revert
    data decodes to ``Name(arg, arg)``. A struct parameter is written as a
    tuple type, ``Name((uint256,address),bool)``, and decodes to
    ``Name((1, 0xAb...), true)``. An alias such as ``uint`` registers as its
    canonical type. A type eth_abi cannot encode raises ``ValueError``, and
    so does a ``function`` type, at any depth. A later registration of the
    same selector replaces the earlier one."""
    for signature in signatures:
        compact = _SPACE_AROUND_DELIMITERS.sub(r"\1", signature.strip())
        match = _SIGNATURE_RE.fullmatch(compact)
        if match is None or compact.endswith(",)"):
            raise ValueError(f"not a custom error signature: {signature!r}")
        name = match.group(1)
        types = tuple(split_param_types(compact))
        if not all(is_encodable_type(abi_type) for abi_type in types):
            raise ValueError(f"not a custom error signature: {signature!r}")
        if any(_FUNCTION_TYPE.search(abi_type) for abi_type in types):
            raise ValueError(f"function types are not supported: {signature!r}")
        types = tuple(normalize(abi_type) for abi_type in types)
        canonical = f"{name}({','.join(types)})"
        CUSTOM_ERRORS[function_signature_to_4byte_selector(canonical)] = (name, types)


def _register_fusion_errors(*, retired: Iterable[str], current: Iterable[str]) -> None:
    # Current last: it keeps a selector shared with a retired error.  The
    # shipped tuples share none (test_every_signature_is_canonical_and_registered
    # fails on one).
    register_custom_errors(retired)
    register_custom_errors(current)


_register_fusion_errors(
    retired=RETIRED_FUSION_ERROR_SIGNATURES, current=FUSION_ERROR_SIGNATURES
)


def decode_custom_error(selector: bytes, payload: bytes) -> str | None:
    """``Name(arg, arg)`` for a registered selector, ``None`` otherwise."""
    registered = CUSTOM_ERRORS.get(bytes(selector))
    if registered is None:
        return None
    name, types = registered
    if not types:
        return f"{name}()"
    try:
        values = abi_decode(list(types), payload)
    except Exception:
        return f"{name}(<decode failed>: 0x{payload.hex()[:64]})"
    args = ", ".join(_format_arg(t, v) for t, v in zip(types, values, strict=True))
    return f"{name}({args})"


def _format_arg(abi_type: str, value: object) -> str:
    if abi_type.endswith("]") and isinstance(value, (tuple, list)):
        element_type = abi_type[: abi_type.rindex("[")]
        return "[{}]".format(", ".join(_format_arg(element_type, v) for v in value))
    if abi_type.startswith("(") and abi_type.endswith(")") and isinstance(value, tuple):
        element_types = split_param_types(abi_type)
        return "({})".format(
            ", ".join(
                _format_arg(t, v) for t, v in zip(element_types, value, strict=True)
            )
        )
    if abi_type == "address" and isinstance(value, str):
        return to_checksum_address(value)
    if isinstance(value, (bytes, bytearray)):
        return f"0x{bytes(value).hex()}"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return f'"{sanitize_onchain_text(value)}"'
    return str(value)


def _decode_revert_reason(data: bytes) -> str:
    """Decode raw revert bytes into a human-readable string."""
    if len(data) < 4:
        if data:
            return f"0x{data.hex()}"
        return "empty revert data"

    selector = data[:4]
    payload = data[4:]

    if selector == ERROR_SELECTOR:
        try:
            (reason,) = abi_decode(["string"], payload)
            return f'Error("{sanitize_onchain_text(reason)}")'
        except Exception:
            return f"Error(<decode failed>: 0x{payload.hex()[:64]})"

    if selector == PANIC_SELECTOR:
        try:
            (code,) = abi_decode(["uint256"], payload)
            description = PANIC_CODES.get(code, "unknown panic code")
            return f"Panic(0x{code:02x}: {description})"
        except Exception:
            return f"Panic(<decode failed>: 0x{payload.hex()[:64]})"

    custom = decode_custom_error(selector, payload)
    if custom is not None:
        return custom

    # Unknown selector — show truncated hex
    hex_str = f"0x{data.hex()}"
    if len(hex_str) > 72:
        hex_str = hex_str[:72] + "..."
    return hex_str


def get_revert_reason(web3: Web3, tx_hash: TxHash, receipt: TxReceipt) -> str | None:
    """Replay a failed tx as eth_call to capture revert data."""
    try:
        tx = web3.eth.get_transaction(tx_hash)
        call_params: TxParams = {
            "from": tx["from"],
            "to": tx["to"],
            "data": tx["input"],
            "value": tx["value"],
        }
        if "gas" in tx:
            call_params["gas"] = tx["gas"]

        block_number = receipt["blockNumber"]
        web3.eth.call(
            call_params, block_identifier=block_number, ccip_read_enabled=False
        )
        return None  # replay succeeded — can't determine reason
    except Exception as exc:
        exc_data = getattr(exc, "data", None)
        if isinstance(exc_data, str) and exc_data.startswith("0x"):
            raw = str(exc_data)
            return _decode_revert_reason(bytes.fromhex(raw[2:]))
        exc_message = str(exc)
        if (
            "revert" in exc_message.lower()
            or "execution reverted" in exc_message.lower()
        ):
            return exc_message
        log.debug(
            "Could not decode revert reason: %s", redact_provider_urls(exc_message)
        )
        return None


class IporFusionError(Exception):
    """Base of every exception the SDK defines.

    The rule the SDK follows everywhere: a subclass when the chain, a provider
    or a remote API answers something it cannot use. A caller's mistake (a bad
    argument, or an operation the object was not built for, such as
    ``.call(ctx)`` on a write-only ``Call``) raises a builtin ``ValueError``
    instead, as the standard library does for an operation on a closed file;
    an argument of the wrong type raises ``TypeError`` and an unknown name in a
    mapping-style lookup ``KeyError``. A subclass that also describes bad input
    (an address that is not a vault, a chain the tooling does not cover)
    additionally derives from ``ValueError``; others keep the builtin base
    their raise sites had before 4.0 (``ValueError``, ``RuntimeError``,
    ``LookupError``) so existing handlers still catch them. A subclass that
    stands in for a web3 exception also derives from it (`TransactionTimeout`
    is a ``TimeExhausted``).
    """


class ContractNotFoundError(IporFusionError, ValueError):
    """No contract deployed at the given address.

    Also a ValueError: the address the caller passed holds nothing to read.
    """


class NotPlasmaVaultError(IporFusionError, ValueError):
    """Contract exists but does not implement the Plasma Vault interface.

    Also a ValueError: the address the caller passed is not a vault.
    """


class UnsupportedChainError(IporFusionError, ValueError):
    """Chain is not (yet) supported by the on-chain vault tooling.

    Also a ValueError: the chain the caller passed is outside what the tooling
    covers.
    """


class UnsupportedVaultVersionError(IporFusionError, ValueError):
    """A Plasma Vault predates a getter the on-chain vault tooling requires.

    Also a ValueError: the vault the caller passed cannot be read by this
    tooling.
    """


class UnsupportedContractVersionError(IporFusionError, ValueError):
    """A contract reports a version whose layout the SDK has not verified, so
    reading it further could misread its storage or return data.

    Also a ValueError, the type these failures had before 4.0.
    """


class HyperCoreValuationError(IporFusionError, ValueError):
    """The HyperCore NAV cannot be valued: a precompile read failed, the
    oracle prices no granted spot token or its price overflows, the vault
    grants a perp dex bitmap the valuation does not support, or the NAV is
    negative (where the balance fuse reverts).

    Also a ValueError, the type these failures had before 4.0.
    """


class ExternalStateError(IporFusionError, ValueError):
    """The external-state market's on-chain data is not usable: the vault's
    storage holds no executor or a malformed word, or an executor's
    ``BalanceProposed`` log is malformed or carries a hash that is not the hash
    of its own fields.

    Also a ValueError, the type these failures had before 4.0.
    """


class ExternalStateEventDecodeError(IporFusionError, ValueError):
    """A log carries a listed ExternalState topic but its data does not decode
    to the declared parameters: malformed, never a plausible event. Also a
    ValueError: the log the caller passed is not a decodable event."""


class HyperCoreEventDecodeError(IporFusionError, ValueError):
    """A log carries a listed HyperCore topic but its data does not decode to
    the declared parameters: malformed, never a plausible event. Also a
    ValueError: the log the caller passed is not a decodable event."""


class HyperCorePreHookWiringError(IporFusionError, ValueError):
    """The two HyperCore pre-hook addresses do not fit their roles: the
    capital-flow hook lacks the capital-flow marker, the pending-action hook
    carries it, or the pending-action hook has no code. Also a ValueError: the
    addresses the caller passed are wrong."""


class OwnerNotFoundError(IporFusionError, LookupError):
    """An access manager has no account holding ``OWNER_ROLE`` (every owner
    was revoked or renounced). Also a LookupError: the owner looked up is not
    there."""


class BalanceSlotNotFoundError(IporFusionError, ValueError):
    """No candidate storage slot of a token answers as its ``balances``
    mapping: its balances are not a plain address-keyed mapping, or the
    mapping lies beyond the slots searched.

    Also a ValueError, the type this failure had before 4.0.
    """


class LogScanError(IporFusionError):
    """An `eth_getLogs` scan could not cover its whole block range.

    Raised instead of returning a partial result: the provider kept rejecting
    the range even one block at a time, or the scan ran out of its time or
    request budget. ``address``, ``from_block`` and ``to_block``
    name the unscanned range.
    """

    def __init__(
        self, message: str, *, address: ChecksumAddress, from_block: int, to_block: int
    ):
        self.address = address
        self.from_block = from_block
        self.to_block = to_block
        super().__init__(message)


class LogSourceUnavailable(IporFusionError):
    """A `LogSource` could not answer completely; `Web3Context.get_logs`
    falls back to its own `eth_getLogs` scan."""


class EmptyCallResultError(IporFusionError):
    """`eth_call` returned no data for a call that declares return values.

    Almost always there is no contract at the target address on the connected
    chain (or at the requested block); a contract whose catch-all fallback
    returns nothing looks the same. Return data that is present but too short
    still raises eth_abi's own decoding error.
    """


class MorphoMarketNotFoundError(IporFusionError, ValueError):
    """Morpho Blue market ID was never created on the connected chain.

    Also a ValueError: the market id the caller passed names no market.
    """


class MorphoVaultNotFoundError(IporFusionError, ValueError):
    """The address is neither a MetaMorpho V1 nor a Morpho Vault V2 on the
    connected chain.

    Also a ValueError: the vault address the caller passed names no vault.
    """


class BlockNotCanonicalError(IporFusionError, RuntimeError):
    """The block hash a snapshot was asked at left the canonical chain (a
    reorg) while it was read: its reads may mix two blocks. Read again."""


class MorphoApiError(IporFusionError, RuntimeError):
    """The Morpho API is unreachable, returned an error, or answered with a
    response the client cannot parse (missing keys, wrong types, invalid
    addresses or market ids). Also a RuntimeError, its base before 4.0."""


class ExecutePreflightError(IporFusionError, RuntimeError):
    """A preflight of a `PlasmaVault.execute` batch found a critical problem:
    `ExecutePreflight.raise_for_failure` lists them."""


class AddressRegistryError(IporFusionError, RuntimeError):
    """The ipor-abi address registry is unreachable or its file does not parse
    as a ``{name: address}`` map."""


class AddressNotInRegistryError(IporFusionError, LookupError):
    """A chain's address registry has no contract by the requested name."""


class CrosschainDiscoveryError(IporFusionError):
    """A crosschain vault's on-chain configuration is not one discovery can
    use: a malformed or unexpected market grant, an executor managed by another
    vault or of no known transport, or a missing or duplicate lane fuse."""


class VerifierResultUnavailable(IporFusionError, LookupError):
    """No indexer could serve a verifier result for the message (not verified
    yet, the indexers were unreachable, or they answered something unreadable);
    the message says which, per indexer. Also a LookupError: the result looked
    up is not there (yet)."""


class SimulationRunError(IporFusionError, RuntimeError):
    """A simulation could not run to completion: the provider rejected
    ``eth_simulateV1`` or answered with a different number of call results than
    were queued, or a crosschain relay was still producing messages after its
    last round. Distinct from a simulated call that reverts (``SimulationError``).
    """


class SimulationError(IporFusionError):
    """A simulated call reverted; raised by ``SimulationResult.raise_for_failure``,
    by ``SimulationObservation.value`` for a reverted read and by
    ``quote_ccip_native_fee`` for a revert before the CCIP fee check."""

    def __init__(
        self,
        message: str,
        *,
        label: str | None = None,
        revert_reason: str | None = None,
    ):
        self.label = label
        self.revert_reason = revert_reason
        super().__init__(message)


class RpcError(IporFusionError):
    """A JSON-RPC node answered, but not with a usable result. A request that
    got no answer at all raises requests' own exception instead
    (``ConnectionError``, ``Timeout``, ``HTTPError``)."""


class MalformedRpcResponseError(RpcError):
    """The answer is not a JSON-RPC response to the request, or its result does
    not have the shape the method defines."""


class RpcResponseError(RpcError):
    """The node answered with a JSON-RPC error that says nothing about the
    contract: a rate limit, an outage behind a gateway, a rejected parameter.
    ``data`` is the error's ``data`` member as sent."""

    def __init__(self, message: str, code: int, data: object = None):
        self.message = message
        self.code = code
        self.data = data
        super().__init__(message, code, data)

    def __str__(self) -> str:
        return f"{self.message} (code {self.code})"


class RpcMethodUnavailableError(RpcResponseError):
    """The node does not serve the method (code -32601)."""


class RpcTimeoutError(RpcResponseError):
    """The node gave up on the request ("request timed out"). A transaction
    posted with it may still have reached the network."""


class ContractRevertError(RpcError):
    """``eth_call`` or ``eth_estimateGas`` ran the contract and it reverted.
    ``data`` is the revert data as ``0x`` hex, ``None`` when the node sent
    none."""

    def __init__(self, message: str, data: str | None = None):
        self.message = message
        self.data = data
        super().__init__(message, data)

    def __str__(self) -> str:
        return self.message


class PanicRevertError(ContractRevertError):
    """A revert with Solidity's ``Panic(uint256)``: a failed assertion, an
    arithmetic overflow, an array index out of bounds."""


class BlockNotFoundError(RpcError, LookupError):
    """The node has no block of the requested number or hash. Also a
    LookupError: the block looked up is not there."""


class TransactionNotFoundError(RpcError, LookupError):
    """The node knows no transaction of the requested hash. Also a LookupError:
    the transaction looked up is not there."""


class TransactionError(IporFusionError):
    """A sent transaction landed and reverted."""

    def __init__(
        self,
        message: str,
        tx_hash: TxHash | None = None,
        revert_reason: str | None = None,
    ):
        self.tx_hash = tx_hash
        self.revert_reason = revert_reason
        parts = [message]
        if tx_hash:
            parts.append(f"tx_hash={tx_hash}")
        if revert_reason:
            parts.append(f"reason={revert_reason}")
        super().__init__(", ".join(parts))


class TransactionOutcomeUnknown(IporFusionError):
    """A sent transaction may have reached a node and may still land.

    Raised by `Web3Context.send` when the post or the receipt wait fails
    after the transaction may have left. Look up ``tx_hash`` (or the signer's
    nonce) before sending again; a resend with ``nonce`` lets at most one of
    the lost transaction and the resend land. Kept apart from
    `TransactionError`, so a handler that resends after a revert does not
    resend a transaction that may land.
    """

    def __init__(self, message: str, tx_hash: TxHash, nonce: Nonce):
        self.message = message
        self.tx_hash = tx_hash
        self.nonce = nonce
        super().__init__(f"{message}, tx_hash={tx_hash}, nonce={nonce}")

    def __reduce__(
        self,
    ) -> tuple[type[TransactionOutcomeUnknown], tuple[str, TxHash, Nonce]]:
        # args holds only the formatted text, which __init__ cannot take back.
        return type(self), (self.message, self.tx_hash, self.nonce)


class TransactionTimeout(TransactionOutcomeUnknown, TimeExhausted):
    """The receipt wait of a sent transaction timed out; it may still land.

    Also web3's ``TimeExhausted``, so a handler for ``TimeExhausted`` catches
    it.
    """


class TransactionRejected(IporFusionError, Web3RPCError):
    """A node answered the post of a signed transaction with an error.

    Raised by `Web3Context.send` on a provider that posts once, from the
    node's error answer when web3 raises it as a plain ``Web3RPCError``; it
    keeps that error's ``message``, ``rpc_response`` and ``user_message``, and
    is a ``Web3RPCError`` too, so a handler for that catches it. ``tx_hash``
    and ``nonce`` name the transaction. The answer is usually a refusal
    ("nonce too low", "insufficient funds") but does not prove one: a gateway
    may answer with an error after forwarding the post, and one that repeats
    the post upstream may answer "nonce too low" to a post that landed. Look
    up ``tx_hash`` before sending again.
    """

    def __init__(
        self,
        message: str,
        tx_hash: TxHash,
        nonce: Nonce,
        rpc_response: RPCResponse | None = None,
        user_message: str | None = None,
    ):
        Web3RPCError.__init__(
            self,
            f"{message}, tx_hash={tx_hash}, nonce={nonce}",
            rpc_response=rpc_response,
            user_message=user_message,
        )
        self.message = message
        self.tx_hash = tx_hash
        self.nonce = nonce

    def __reduce__(
        self,
    ) -> tuple[
        type[TransactionRejected],
        tuple[str, TxHash, Nonce, RPCResponse | None, str | None],
    ]:
        # args holds only the formatted text, which __init__ cannot take back.
        return type(self), (
            self.message,
            self.tx_hash,
            self.nonce,
            self.rpc_response,
            self.user_message,
        )
