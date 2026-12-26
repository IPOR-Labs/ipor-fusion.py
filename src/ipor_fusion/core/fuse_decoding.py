"""Decode `execute` / `claimRewards` calldata into `FuseAction`s, and a
`FuseAction` into the function and arguments its fuse class encoded."""

from __future__ import annotations

from dataclasses import dataclass

from eth_abi.codec import ABIDecoder
from eth_abi.decoding import ContextFramesBytesIO
from eth_abi.exceptions import DecodingError
from eth_abi.registry import registry
from eth_utils import function_signature_to_4byte_selector
from web3 import Web3

from ipor_fusion.abi_signature import split_param_types
from ipor_fusion.core.fuse import Fuse
from ipor_fusion.core.fuse_action import FuseAction
from ipor_fusion.types import FuseAddress

_BATCH_SIGNATURES = (
    "execute((address,bytes)[])",
    "claimRewards((address,bytes)[])",
)
_BATCH_SELECTORS = {
    function_signature_to_4byte_selector(sig): sig for sig in _BATCH_SIGNATURES
}

# Offsets in calldata may point several values at one payload, and eth_abi copies
# it for each: without a bound the memory grows with the square of the length.
# Without shared payloads eth_abi reads the calldata a few times over, checking
# offsets and padding, and stays far below the bound.
_READS_PER_BYTE = 16
_MIN_READABLE = 1 << 20


class _BoundedStream(ContextFramesBytesIO):
    def __init__(self, data: bytes) -> None:
        super().__init__(data)
        self._limit = _READS_PER_BYTE * max(_MIN_READABLE, len(data))
        self._read = 0

    def read(self, size: int | None = -1, /) -> bytes:
        chunk = super().read(size)
        self._read += len(chunk)
        if self._read > self._limit:
            raise DecodingError(
                f"its values share payloads and expand to over {self._limit} bytes"
            )
        return chunk


class _BoundedDecoder(ABIDecoder):
    stream_class = _BoundedStream


_decode = _BoundedDecoder(registry).decode


@dataclass(frozen=True)
class DecodedFuseAction:
    """A `FuseAction` read as one call of ``fuse_class``: the Solidity
    ``signature`` it encodes and the ``args`` as eth_abi decodes them (tuples for
    structs and arrays, lowercase address strings, ``bytes`` for byte values).
    The class is the caller's reading; nothing checks the deployed contract."""

    fuse: FuseAddress
    fuse_class: type[Fuse]
    signature: str
    args: tuple[object, ...]

    @property
    def function(self) -> str:
        return self.signature[: self.signature.index("(")]

    @property
    def label(self) -> str:
        """``AaveV3SupplyFuse.enter`` style: the class and the function."""
        return f"{self.fuse_class.__name__}.{self.function}"


def decode_execute_calldata(data: bytes) -> list[FuseAction]:
    """The actions of a `PlasmaVault.execute` or `RewardsManager.claim_rewards`
    call's calldata; raises ``ValueError`` for any other function, for data that
    does not decode, and for data whose offsets repeat a payload so often that
    decoding it would read over 16 MiB, or 16 times a calldata longer than 1 MiB
    (offsets and padding checks count as read)."""
    signature = _BATCH_SELECTORS.get(bytes(data[:4]))
    if signature is None:
        raise ValueError(
            f"not execute or claimRewards calldata (selector 0x{bytes(data[:4]).hex()})"
        )
    try:
        (actions,) = _decode(["(address,bytes)[]"], bytes(data[4:]))
    # eth_abi raises OverflowError, not DecodingError, for a length or offset
    # past the index range.
    except (DecodingError, OverflowError) as exc:
        raise ValueError(f"{signature} calldata does not decode: {exc}") from exc
    return [
        FuseAction(fuse=FuseAddress(Web3.to_checksum_address(fuse)), data=bytes(call))
        for fuse, call in actions
    ]


def _loaded_fuse_classes() -> list[type[Fuse]]:
    found: dict[type[Fuse], None] = {}
    pending = list(Fuse.__subclasses__())
    while pending:
        cls = pending.pop()
        if cls not in found:
            found[cls] = None
            pending += cls.__subclasses__()
    return sorted(found, key=lambda c: (c.__module__, c.__qualname__))


def _signature_for(selector: bytes, fuse_class: type[Fuse]) -> str | None:
    for signature in fuse_class.signatures():
        if function_signature_to_4byte_selector(signature) == selector:
            return signature
    return None


def fuse_classes_for(action: FuseAction) -> list[type[Fuse]]:
    """Every loaded fuse class whose encoders produce ``action``'s selector.
    Several fuses share a shape (``enter((address,uint256))``), so this narrows
    the candidates; the vault's fuse list or the registry name settles them."""
    selector = bytes(action.data[:4])
    return [cls for cls in _loaded_fuse_classes() if _signature_for(selector, cls)]


def decode_fuse_action(action: FuseAction, fuse_class: type[Fuse]) -> DecodedFuseAction:
    """``action`` as a call of ``fuse_class``; raises ``ValueError`` when the
    class encodes no function with its selector or the arguments do not decode,
    within the same bound as `decode_execute_calldata`."""
    selector = bytes(action.data[:4])
    signature = _signature_for(selector, fuse_class)
    if signature is None:
        raise ValueError(
            f"{fuse_class.__name__} encodes no function with selector 0x{selector.hex()}"
        )
    try:
        args = _decode(split_param_types(signature), bytes(action.data[4:]))
    except (DecodingError, OverflowError) as exc:
        raise ValueError(f"{signature} arguments do not decode: {exc}") from exc
    return DecodedFuseAction(
        fuse=action.fuse, fuse_class=fuse_class, signature=signature, args=tuple(args)
    )
