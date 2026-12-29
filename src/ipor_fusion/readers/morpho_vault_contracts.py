"""Contract views and event decoding shared by the MetaMorpho V1 and Morpho
Vault V2 readers (`ipor_fusion.readers.morpho_vault`)."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import NewType, TypeVar

from eth_abi import decode
from eth_abi.exceptions import DecodingError
from eth_typing import ChecksumAddress, HexStr
from eth_utils import keccak, to_checksum_address
from hexbytes import HexBytes

from ipor_fusion.core.context import Web3Context
from ipor_fusion.core.contract import MAX_DECIMALS, Call, ContractWrapper
from ipor_fusion.core.erc20 import ERC20
from ipor_fusion.core.multicall import Multicall3
from ipor_fusion.core.rpc_types import BlockId, RpcLog
from ipor_fusion.errors import BlockNotCanonicalError, BlockNotFoundError, LogScanError
from ipor_fusion.onchain_text import sanitize_onchain_text
from ipor_fusion.types import (
    ZERO_ADDRESS,
    Decimals,
    MorphoBlueMarketId,
    Timestamp,
    morpho_market_id_bytes,
    parse_morpho_market_id,
)

# A Vault V2 cap key: keccak256 of the cap's id data.
VaultV2CapId = NewType("VaultV2CapId", bytes)

SET_IS_ALLOCATOR = bytes(keccak(text="SetIsAllocator(address,bool)"))
SET_IS_SENTINEL = bytes(keccak(text="SetIsSentinel(address,bool)"))
# Vault V2: an increase names the cap id in topic 1, a decrease (which also
# indexes its sender) in topic 2; both carry (bytes idData, uint256 cap).
CAP_ID_TOPIC: Mapping[bytes, int] = {
    bytes(keccak(text="IncreaseAbsoluteCap(bytes32,bytes,uint256)")): 1,
    bytes(keccak(text="IncreaseRelativeCap(bytes32,bytes,uint256)")): 1,
    bytes(keccak(text="DecreaseAbsoluteCap(address,bytes32,bytes,uint256)")): 2,
    bytes(keccak(text="DecreaseRelativeCap(address,bytes32,bytes,uint256)")): 2,
}


def checksum(value: str) -> ChecksumAddress:
    return to_checksum_address(value)


def optional_address(value: ChecksumAddress) -> ChecksumAddress | None:
    return None if value == ZERO_ADDRESS else value


class MorphoVaultContract(ContractWrapper):
    """The views MetaMorpho V1, Vault V2 and their adapters are read by."""

    def text(self, getter: str) -> Call[str]:
        return self._view(
            f"{getter}()", output_types=["string"], decoder=sanitize_onchain_text
        )

    def address_of(self, getter: str) -> Call[ChecksumAddress]:
        return self._view(f"{getter}()", output_types=["address"], decoder=checksum)

    def uint(self, getter: str) -> Call[int]:
        return self._view(f"{getter}()", output_types=["uint256"])

    def raw(self, getter: str) -> Call[bytes]:
        return self._view(f"{getter}()", output_types=["bytes"])

    def address_at(self, getter: str, index: int) -> Call[ChecksumAddress]:
        return self._view(
            f"{getter}(uint256)", index, output_types=["address"], decoder=checksum
        )

    def withdraw_queue(self, index: int) -> Call[MorphoBlueMarketId]:
        return self.market_id_at("withdrawQueue", index)

    def market_id_at(self, getter: str, index: int) -> Call[MorphoBlueMarketId]:
        """The Morpho Blue market id at ``index`` of a ``bytes32[]`` getter:
        a V1's ``withdrawQueue``, a market adapter's ``marketIds``."""
        return self._view(
            f"{getter}(uint256)",
            index,
            output_types=["bytes32"],
            decoder=parse_morpho_market_id,
        )

    def config(self, market_id: MorphoBlueMarketId) -> Call[tuple[int, bool, int]]:
        """MetaMorpho V1 `config(id)`: (cap, enabled, removableAt)."""
        return self._view(
            "config(bytes32)",
            morpho_market_id_bytes(market_id),
            output_types=["uint184", "bool", "uint64"],
        )

    def has_role(self, getter: str, account: ChecksumAddress) -> Call[bool]:
        """``isAllocator`` or ``isSentinel`` of ``account``."""
        return self._view(f"{getter}(address)", account, output_types=["bool"])

    def by_cap_id(self, getter: str, cap_id: VaultV2CapId) -> Call[int]:
        """Vault V2 ``absoluteCap``, ``relativeCap`` or ``allocation`` of a cap."""
        return self._view(f"{getter}(bytes32)", cap_id, output_types=["uint256"])

    def of_account(self, getter: str, account: ChecksumAddress) -> Call[int]:
        """An ERC-4626 per-account view such as ``maxWithdraw``."""
        return self._view(f"{getter}(address)", account, output_types=["uint256"])

    def of_shares(self, getter: str, shares: int) -> Call[int]:
        return self._view(f"{getter}(uint256)", shares, output_types=["uint256"])


class PublicAllocatorContract(ContractWrapper):
    def fee(self, vault: ChecksumAddress) -> Call[int]:
        return self._view("fee(address)", vault, output_types=["uint256"])

    def admin(self, vault: ChecksumAddress) -> Call[ChecksumAddress]:
        return self._view(
            "admin(address)", vault, output_types=["address"], decoder=checksum
        )

    def flow_caps(
        self, vault: ChecksumAddress, market_id: MorphoBlueMarketId
    ) -> Call[tuple[int, int]]:
        """(maxIn, maxOut) of ``vault`` in ``market_id``."""
        return self._view(
            "flowCaps(address,bytes32)",
            vault,
            morpho_market_id_bytes(market_id),
            output_types=["uint128", "uint128"],
        )


@dataclass(slots=True)
class Token:
    symbol: str
    decimals: Decimals


def read_tokens(
    ctx: Web3Context,
    required: Iterable[ChecksumAddress],
    optional: Iterable[ChecksumAddress] = (),
) -> dict[ChecksumAddress, Token]:
    """Symbol and decimals of each token. The decimals of a ``required``
    token (one amounts are scaled by) must be read; an ``optional`` token
    (a collateral, shown by symbol only, the zero address of an idle market
    among them) gets 0 where the read fails. A symbol that cannot be read is
    ``""`` for both."""
    needed = set(required)
    unique = sorted(needed | set(optional))
    batch = Multicall3(ctx).batch()
    reads = [
        (
            batch.try_add(ERC20(t).symbol()),
            batch.add(ERC20(t).decimals())
            if t in needed
            else batch.try_add(ERC20(t).decimals()),
        )
        for t in unique
    ]
    batch.run()
    return {
        token: Token(
            symbol.value or "", _decimals(token, decimals.value, token in needed)
        )
        for token, (symbol, decimals) in zip(unique, reads, strict=True)
    }


def checked_decimals(token: ChecksumAddress, decimals: int) -> Decimals:
    """``decimals`` of ``token``, refused when a uint8 cannot hold it: an
    amount is never scaled by a power of ten a malformed token chose."""
    if decimals > MAX_DECIMALS:
        raise ValueError(
            f"{token} answers decimals() = {decimals}, more than a uint8 holds"
        )
    return Decimals(decimals)


# More than any vault holds: a bogus list length must not turn into millions
# of reads.
_MAX_LISTED = 1_000


def checked_length(vault: ChecksumAddress, getter: str, length: int) -> int:
    """The ``length`` a vault claims for a list, refused past `_MAX_LISTED`."""
    if length > _MAX_LISTED:
        raise ValueError(
            f"{vault} answers {getter}() = {length}, more than the "
            f"{_MAX_LISTED} entries this reader lists"
        )
    return length


def _decimals(token: ChecksumAddress, decimals: int | None, required: bool) -> Decimals:
    if decimals is not None and (required or decimals <= MAX_DECIMALS):
        return checked_decimals(token, decimals)
    return Decimals(0)


T = TypeVar("T")


def snapshot(ctx: Web3Context, read: Callable[[Web3Context, Timestamp], T]) -> T:
    """``read`` on ``ctx`` pinned to one block, with that block's timestamp:
    every call and every event scan of one snapshot sees the same block, and
    interest is accrued to its time.

    A tag is resolved to its number once and read by number, which every RPC
    serves; a context pinned to a block hash calls that hash. Event scans run
    by number and only find candidates the calls then confirm. Once the read
    is done, the block is checked to still be canonical at its height: a read
    whose block left the chain (whatever it raised) raises
    `BlockNotCanonicalError`. A reorg that leaves and returns to the same
    block while a number is read is not detected.

    A pending block, which has no number or hash yet, and bytes that are not a
    32-byte hash raise `ValueError`."""
    by_hash = _is_hash(ctx.default_block)
    block = ctx.get_block()
    number = block.get("number")
    if number is None or block.get("hash") is None:
        raise ValueError("a pending block has no number or hash to pin a snapshot to")
    block_hash = HexBytes(block["hash"])
    at: BlockId = HexStr(block_hash.to_0x_hex()) if by_hash else number
    pinned = ctx.at_block(at)
    try:
        result = read(pinned, Timestamp(block["timestamp"]))
    except Exception as exc:
        _check_canonical(ctx, number, block_hash, exc)
        raise
    _check_canonical(ctx, number, block_hash, None)
    return result


def _check_canonical(
    ctx: Web3Context, number: int, block_hash: HexBytes, cause: Exception | None
) -> None:
    try:
        canonical = HexBytes(ctx.at_block(number).get_block()["hash"])
    except BlockNotFoundError:  # a reorg shortened the chain below it
        canonical = None
    if canonical != block_hash:
        raise BlockNotCanonicalError(
            f"block {block_hash.to_0x_hex()} is no longer the canonical block "
            f"{number}: read again"
        ) from cause


def _is_hash(block: BlockId) -> bool:
    if isinstance(block, bytes):
        if len(block) != 32:
            raise ValueError(f"a block hash is 32 bytes, not {len(block)}")
        return True
    if not isinstance(block, str):
        return False
    digits = block[2:] if block[:2].lower() == "0x" else block
    return len(digits) == 64 and all(c in "0123456789abcdefABCDEF" for c in digits)


def vault_logs(
    ctx: Web3Context, vault: ChecksumAddress, topics: Iterable[bytes]
) -> tuple[list[RpcLog], str | None]:
    """Every log of ``vault`` whose topic 0 is one of ``topics``, and ``None``;
    or no log and why, when the scan could not finish (a provider that caps
    `eth_getLogs` at a few thousand blocks, on an old vault): what the
    snapshot reads from events is then left out, not the snapshot."""
    try:
        return ctx.get_logs(
            contract_address=vault,
            topics=[[HexBytes(t).to_0x_hex() for t in topics]],
        ), None
    except LogScanError as exc:
        return [], str(exc)


def _topic(log: RpcLog, index: int) -> bytes:
    return bytes(HexBytes(log["topics"][index]))


def logged_accounts(logs: Iterable[RpcLog], topic0: bytes) -> list[ChecksumAddress]:
    """The accounts the logs with ``topic0`` index in topic 1, once each, in
    address order."""
    accounts = {
        checksum("0x" + _topic(log, 1)[-20:].hex())
        for log in logs
        if len(log["topics"]) > 1 and _topic(log, 0) == topic0
    }
    return sorted(accounts)


def logged_caps(logs: Iterable[RpcLog]) -> dict[VaultV2CapId, bytes]:
    """Every cap id the Vault V2 cap events name, with the id data they
    carry. An entry whose data does not decode or does not hash to its id
    is not a cap of this vault and is dropped."""
    caps: dict[VaultV2CapId, bytes] = {}
    for log in logs:
        position = CAP_ID_TOPIC.get(_topic(log, 0)) if log["topics"] else None
        if position is None or len(log["topics"]) <= position:
            continue
        cap_id = VaultV2CapId(_topic(log, position))
        try:
            (id_data, _cap) = decode(["bytes", "uint256"], bytes(log["data"]))
        except (DecodingError, OverflowError):
            continue
        if bytes(keccak(id_data)) == cap_id:
            caps[cap_id] = id_data
    return caps


def confirmed(
    ctx: Web3Context,
    contract: MorphoVaultContract,
    getter: str,
    candidates: Sequence[ChecksumAddress],
) -> list[ChecksumAddress]:
    """The ``candidates`` for which ``contract`` answers true to ``getter``
    (``isAllocator``, ``isSentinel``) at the context's block."""
    batch = Multicall3(ctx).batch()
    reads = [batch.add(contract.has_role(getter, a)) for a in candidates]
    batch.run()
    return [a for a, read in zip(candidates, reads, strict=True) if read.value]
