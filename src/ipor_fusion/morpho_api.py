"""Morpho vault snapshots (`VaultV1Info`, `VaultV2Info`), as
`ipor_fusion.read_morpho_vault` reads them from the chain, the Vault V2 cap
decoder and the PublicAllocator deployments.

The module keeps the name of the Morpho GraphQL API client it held before 5.0.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from eth_abi import decode
from eth_typing import ChecksumAddress
from eth_utils import keccak, to_checksum_address

from ipor_fusion.abi_encoding import encode
from ipor_fusion.types import (
    Amount,
    ChainId,
    Decimals,
    MorphoBlueMarketId,
    parse_morpho_market_id,
)

# Singleton PublicAllocator deployments per chain. Updated 2026-04 from the
# Morpho API (`publicAllocators` query). Anyone can call `reallocateTo` on
# this contract — the vault must have granted it the ALLOCATOR_ROLE for
# public reallocation to actually go through.
PUBLIC_ALLOCATOR_ADDRESSES: dict[ChainId, ChecksumAddress] = {
    ChainId(1): to_checksum_address(
        "0xfd32fA2ca22c76dD6E550706Ad913FC6CE91c75D"
    ),  # Ethereum
    ChainId(10): to_checksum_address(
        "0x0d68a97324E602E02799CD83B42D337207B40658"
    ),  # OP Mainnet
    ChainId(137): to_checksum_address(
        "0xfac15aff53ADd2ff80C2962127C434E8615Df0d3"
    ),  # Polygon
    ChainId(8453): to_checksum_address(
        "0xA090dD1a701408Df1d4d0B85b716c87565f90467"
    ),  # Base
    ChainId(42161): to_checksum_address(
        "0x769583Af5e9D03589F159EbEC31Cc2c23E8C355E"
    ),  # Arbitrum One
    ChainId(130): to_checksum_address(
        "0xB0c9a107fA17c779B3378210A7a593e88938C7C9"
    ),  # Unichain
    ChainId(480): to_checksum_address(
        "0xef9889B4e443DEd35FA0Bd060f2104Cca94e6A43"
    ),  # World Chain
    ChainId(143): to_checksum_address(
        "0xfd70575B732F9482F4197FE1075492e114E97302"
    ),  # Monad
    ChainId(999): to_checksum_address(
        "0x517505be22D9068687334e69ae7a02fC77edf4Fc"
    ),  # HyperEVM
    ChainId(988): to_checksum_address(
        "0xbCB063D4B6D479b209C186e462828CBACaC82DbE"
    ),  # Stable
    ChainId(747474): to_checksum_address(
        "0x39EB6Da5e88194C82B13491Df2e8B3E213eD2412"
    ),  # Katana
}


@dataclass(slots=True)
class VaultFlowCap:
    """A vault's PublicAllocator fee and admin. In
    `VaultV1Info.public_allocator` ``max_in`` and ``max_out`` are 0: the caps
    of each market are in `VaultV1Info.public_allocator_flow_caps`."""

    fee_wei: int
    max_in: Amount
    max_out: Amount
    admin: ChecksumAddress | None  # the address that can configure these flow caps


@dataclass(slots=True)
class VaultV2Cap:
    """A single cap entry on a Morpho Vault V2.

    `cap_id` is the bytes32 cap key (keccak256 of `id_data`). `cap_type` is one
    of `MarketV1` (Morpho Blue market), `Adapter` (per-adapter cap),
    `Collateral` (cap by collateral token across markets), or `Unknown`.
    For `MarketV1`, `market_id`/`loan_token`/`collateral_token`/`oracle`/`irm`/
    `lltv` are decoded from `id_data`; for other types they are `None`.
    """

    cap_id: str
    cap_type: str
    id_data: str
    absolute_cap: Amount
    relative_cap_wad: int
    allocation: Amount
    market_id: MorphoBlueMarketId | None
    loan_token: ChecksumAddress | None
    collateral_token: ChecksumAddress | None
    oracle: ChecksumAddress | None
    irm: ChecksumAddress | None
    lltv: int | None

    @property
    def room(self) -> Amount:
        """Free space below the absolute cap (clamped at 0)."""
        return Amount(max(self.absolute_cap - self.allocation, 0))


@dataclass(slots=True)
class VaultV2Adapter:
    """An adapter contract attached to a Vault V2 (e.g. Morpho adapter)."""

    address: ChecksumAddress
    adapter_type: str
    assets: Amount
    inner_vault: (
        ChecksumAddress | None
    )  # for MorphoVaultV2Adapter: the underlying market vault


@dataclass(slots=True)
class VaultV2Info:
    """Snapshot of a Morpho Vault V2."""

    address: ChecksumAddress
    name: str
    symbol: str
    asset_address: ChecksumAddress
    asset_symbol: str
    asset_decimals: Decimals
    total_assets: Amount
    idle_assets: Amount
    liquidity: Amount
    share_price: float
    max_apy: float
    performance_fee: float
    performance_fee_recipient: ChecksumAddress | None
    management_fee: float
    management_fee_recipient: ChecksumAddress | None
    owner: ChecksumAddress
    curator: ChecksumAddress | None
    allocators: list[ChecksumAddress]
    sentinels: list[ChecksumAddress]
    liquidity_adapter: VaultV2Adapter | None
    adapters: list[VaultV2Adapter]
    caps: list[VaultV2Cap] = field(default_factory=list)
    # Why the vault's events could not be read: allocators and sentinels are
    # then empty (unknown) and caps only those its adapters allocate under.
    event_scan_error: str | None = None


@dataclass(slots=True)
class VaultV1MarketAllocation:
    """A MetaMorpho V1 allocation entry."""

    market_id: MorphoBlueMarketId
    lltv: int
    loan_symbol: str
    loan_decimals: Decimals
    collateral_symbol: str
    market_supply_assets: Amount
    market_borrow_assets: Amount
    market_supply_apy: float
    supply_assets: Amount
    supply_cap: Amount

    @property
    def cap_room(self) -> Amount:
        return Amount(max(self.supply_cap - self.supply_assets, 0))


@dataclass(slots=True)
class VaultV1Info:
    """Snapshot of a MetaMorpho V1 vault."""

    address: ChecksumAddress
    name: str
    symbol: str
    asset_address: ChecksumAddress
    asset_symbol: str
    asset_decimals: Decimals
    total_assets: Amount
    fee_wad: int
    owner: ChecksumAddress
    curator: ChecksumAddress | None
    guardian: ChecksumAddress | None
    fee_recipient: ChecksumAddress | None
    allocators: list[ChecksumAddress]
    allocations: list[VaultV1MarketAllocation]
    public_allocator: VaultFlowCap | None  # vault-level (no flowCap filtering)
    public_allocator_flow_caps: dict[
        MorphoBlueMarketId, tuple[int, int]
    ]  # (maxIn, maxOut)
    # Why the vault's events could not be read: allocators are then empty
    # (unknown).
    event_scan_error: str | None = None


# The kind a Vault V2 cap's id data opens with (`abi.encode(string kind, ...)`),
# by the `cap_type` it is shown as.
_CAP_KINDS = {
    "this": "Adapter",
    "collateralToken": "Collateral",
    "this/marketParams": "MarketV1",
}


def vault_v2_cap_type(id_data: str) -> str:
    """The `VaultV2Cap.cap_type` of a cap's id data: ``Adapter``,
    ``Collateral`` or ``MarketV1`` by the kind string it opens with,
    ``Unknown`` for any other kind or data that does not decode."""
    try:
        (kind,) = decode(["string"], bytes.fromhex(id_data.removeprefix("0x")))
    except Exception:
        # eth_abi raises several unrelated classes for malformed data.
        return "Unknown"
    return _CAP_KINDS.get(kind, "Unknown")


def decode_vault_v2_cap(
    *,
    cap_id: str,
    id_data: str,
    absolute_cap: Amount,
    relative_cap_wad: int,
    allocation: Amount,
    cap_type: str | None = None,
) -> VaultV2Cap:
    """A `VaultV2Cap` from the cap's id, id data and values; the market fields
    are decoded from the id data of a ``MarketV1`` cap. ``cap_type`` defaults
    to the one the id data names (`vault_v2_cap_type`)."""
    kind = cap_type if cap_type is not None else vault_v2_cap_type(id_data)
    market_id, loan, collat, oracle, irm, lltv = (None, None, None, None, None, None)
    if kind == "MarketV1":
        decoded = _decode_market_v1_id_data(id_data)
        if decoded:
            loan, collat, oracle, irm, lltv = decoded
            market_id = _morpho_blue_market_id(loan, collat, oracle, irm, lltv)
    return VaultV2Cap(
        cap_id=cap_id,
        cap_type=kind,
        id_data=id_data,
        absolute_cap=absolute_cap,
        relative_cap_wad=relative_cap_wad,
        allocation=allocation,
        market_id=market_id,
        loan_token=loan,
        collateral_token=collat,
        oracle=oracle,
        irm=irm,
        lltv=lltv,
    )


def _decode_market_v1_id_data(
    id_data: str,
) -> (
    tuple[ChecksumAddress, ChecksumAddress, ChecksumAddress, ChecksumAddress, int]
    | None
):
    """Decode a Vault V2 `MarketV1`-type cap idData into MarketParams.

    Vault V2 encodes the cap idData as `abi.encode(string idType, address adapter,
    address loan, address collateral, address oracle, address irm, uint256 lltv)`,
    where `idType` is the literal string `"this/marketParams"`. Returns
    `(loan, collateral, oracle, irm, lltv)` on success, or `None` if the payload
    does not match.
    """
    raw = id_data.removeprefix("0x")
    try:
        data = bytes.fromhex(raw)
        decoded_list = list(
            decode(
                [
                    "string",
                    "address",
                    "address",
                    "address",
                    "address",
                    "address",
                    "uint256",
                ],
                data,
            )
        )
    except Exception:
        # eth_abi raises various subclasses (DecodingError, InsufficientDataBytes, ...)
        # for malformed payloads — treat them all as "not a MarketV1 cap".
        return None
    if len(decoded_list) != 7 or decoded_list[0] != "this/marketParams":
        return None
    loan, collat, oracle, irm, lltv = (
        decoded_list[2],
        decoded_list[3],
        decoded_list[4],
        decoded_list[5],
        decoded_list[6],
    )
    return (
        to_checksum_address(loan),
        to_checksum_address(collat),
        to_checksum_address(oracle),
        to_checksum_address(irm),
        int(lltv),
    )


def _morpho_blue_market_id(
    loan: str, collateral: str, oracle: str, irm: str, lltv: int
) -> MorphoBlueMarketId:
    """Compute a Morpho Blue market unique key from MarketParams.

    `marketId = keccak256(abi.encode(loanToken, collateralToken, oracle, irm, lltv))`
    — used by Morpho Blue's `idToMarketParams` mapping.
    """
    encoded = encode(
        ["address", "address", "address", "address", "uint256"],
        [loan, collateral, oracle, irm, lltv],
    )
    return parse_morpho_market_id(keccak(encoded))
