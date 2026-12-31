"""Morpho vault snapshots (`VaultV1Info`, `VaultV2Info`) and the deprecated
client for the Morpho public GraphQL API (`blue-api.morpho.org`).

Morpho retires that API on 2027-01-31 and has already removed fields the
MetaMorpho V1 query needs, so `fetch_vault` fails for V1 vaults. Read vaults
from the chain with `ipor_fusion.read_morpho_vault`, which returns the same
snapshots. `fetch_market` and `fetch_vault` warn and will be removed in a
future major release. Stdlib-only.
"""

from __future__ import annotations

import json
import math
import warnings
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from eth_abi import decode
from eth_typing import ChecksumAddress
from eth_utils import is_address, keccak, to_checksum_address

from ipor_fusion.abi_encoding import encode
from ipor_fusion.core.contract import decode_decimals
from ipor_fusion.errors import MorphoApiError
from ipor_fusion.types import (
    Amount,
    ChainId,
    Decimals,
    MorphoBlueMarketId,
    Timestamp,
    parse_morpho_market_id,
)

MORPHO_API_URL = "https://blue-api.morpho.org/graphql"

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

_MARKET_QUERY = """
query MarketWithVaults($marketId: String!, $chainId: Int!) {
  marketById(marketId: $marketId, chainId: $chainId) {
    marketId
    lltv
    loanAsset { address symbol decimals }
    collateralAsset { address symbol decimals }
    oracle { address }
    irmAddress
    state {
      supplyAssets
      borrowAssets
      liquidityAssets
      utilization
      supplyApy
      borrowApy
      fee
      timestamp
    }
    supplyingVaults {
      address
      symbol
      name
      asset { symbol decimals }
      state {
        totalAssets
        allocation { market { marketId } supplyAssets supplyCap }
      }
      allocators { address }
      publicAllocatorConfig {
        fee
        admin
        flowCaps {
          market { marketId }
          maxIn
          maxOut
        }
      }
    }
  }
}
"""


@dataclass(slots=True)
class VaultFlowCap:
    """PublicAllocator flow caps for a (vault, market) pair."""

    fee_wei: int
    max_in: Amount
    max_out: Amount
    admin: ChecksumAddress | None  # the address that can configure these flow caps


@dataclass(slots=True)
class VaultAllocation:
    """A MetaMorpho vault's exposure to a single Morpho Blue market."""

    vault_address: ChecksumAddress
    vault_name: str
    vault_symbol: str
    asset_symbol: str
    asset_decimals: Decimals
    total_assets: Amount
    supply_assets: Amount  # currently allocated to *this* market
    supply_cap: Amount  # cap configured by curator for *this* market
    allocators: list[ChecksumAddress]  # addresses with ALLOCATOR_ROLE on the vault
    flow_cap: VaultFlowCap | None  # None if PublicAllocator not configured


@dataclass(slots=True)
class MorphoApiMarket:
    """Snapshot of a Morpho Blue market plus the vaults supplying to it."""

    market_id: MorphoBlueMarketId
    lltv: int
    loan_token: ChecksumAddress
    loan_symbol: str
    loan_decimals: Decimals
    collateral_token: ChecksumAddress
    collateral_symbol: str
    collateral_decimals: Decimals
    oracle: ChecksumAddress
    irm: ChecksumAddress
    supply_assets: Amount
    borrow_assets: Amount
    liquidity_assets: Amount
    utilization: float
    supply_apy: float
    borrow_apy: float
    fee_wad: int
    timestamp: Timestamp
    vaults: list[VaultAllocation]


@contextmanager
def _response_shape() -> Iterator[None]:
    """Report any failure to read the answer's shape as `MorphoApiError`."""
    try:
        yield
    except MorphoApiError:
        raise
    except (
        KeyError,
        IndexError,
        TypeError,
        ValueError,
        AttributeError,
        OverflowError,  # int() of a JSON number beyond float range (inf)
    ) as exc:
        raise MorphoApiError(
            f"Morpho API returned an unexpected response: {type(exc).__name__}: {exc}"
        ) from exc


def _object(value: object) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise TypeError(f"expected a JSON object, got {type(value).__name__}")
    return value


def _array(value: object) -> list[object]:
    if not isinstance(value, list):
        raise TypeError(f"expected a JSON array, got {type(value).__name__}")
    return value


def _text(value: object) -> str:
    if not isinstance(value, str):
        raise TypeError(f"expected a JSON string, got {type(value).__name__}")
    return value


def _integer(value: object) -> int:
    """A non-negative JSON integer, or the string of decimal digits the API
    serves big integers as. A fraction, a boolean or a sign is refused rather
    than rounded into an amount."""
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return int(value)
    if type(value) is int and value >= 0:
        return value
    raise TypeError(f"expected a non-negative integer, got {value!r:.80}")


def _decimals(value: object) -> Decimals:
    return decode_decimals(_integer(value))


def _number(value: object) -> float:
    if isinstance(value, int | float | str) and not isinstance(value, bool):
        number = float(value)
        if math.isfinite(number):
            return number
    raise TypeError(f"expected a finite number, got {value!r:.80}")


def _post_query(
    query: str,
    variables: Mapping[str, object],
    timeout: float,
    *,
    tolerate_not_found: bool = True,
) -> Mapping[str, object]:
    """POST a GraphQL query and return the decoded JSON object. GraphQL errors
    raise, except NOT_FOUND ones when ``tolerate_not_found``: those come back
    with ``data: null`` and the caller decides."""
    payload = json.dumps({"query": query, "variables": variables}).encode()
    req = Request(  # noqa: S310  # fixed https endpoint, not user input
        MORPHO_API_URL,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(req, timeout=timeout) as resp:  # noqa: S310 — fixed URL
            raw = resp.read()
    except HTTPError as exc:
        raise MorphoApiError(
            f"Morpho API rejected the query (HTTP {exc.code}): {_error_detail(exc)}"
        ) from exc
    except (OSError, HTTPException) as exc:
        raise MorphoApiError(f"Morpho API unreachable: {exc}") from exc
    try:
        body: object = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise MorphoApiError(f"Morpho API returned invalid JSON: {exc}") from exc
    if not isinstance(body, dict):
        raise MorphoApiError(
            f"Morpho API returned {type(body).__name__}, not a JSON object"
        )
    answer = _object(body)
    with _response_shape():
        if errors := answer.get("errors"):
            statuses = {_object(e).get("status") for e in _array(errors)}
            if not tolerate_not_found or statuses - {"NOT_FOUND"}:
                raise MorphoApiError(f"Morpho API error: {errors}")
    return answer


def _error_detail(exc: HTTPError) -> str:
    """The messages of a GraphQL error body, or the HTTP reason without one;
    cut to 500 characters."""
    try:
        body: object = json.loads(exc.read())
        errors = _array(_object(body).get("errors") or [])
        detail = "; ".join(str(_object(e).get("message", "")) for e in errors)
    except (OSError, HTTPException, ValueError, RecursionError, MorphoApiError):
        detail = ""
    return (detail or str(exc.reason))[:500]


_DEPRECATED = (
    "{name} reads the Morpho GraphQL API, which Morpho retires on 2027-01-31; "
    "{instead}. It will be removed in a future major release."
)


def fetch_market(
    market_id: MorphoBlueMarketId, chain_id: ChainId, *, timeout: float = 10.0
) -> MorphoApiMarket:
    """Fetch a Morpho Blue market with its supplying vaults from the public API.

    `market_id` is the 0x-prefixed market unique key. `chain_id` is the EVM chain
    ID (1 = mainnet, 8453 = base, ...). Raises `MorphoApiError` on network failure
    or if the market is not indexed, and on a response it cannot parse.

    Deprecated: Morpho retires the API on 2027-01-31. Read the market with
    `MorphoReader`; the vaults supplying a market have no public source left.
    """
    warnings.warn(
        _DEPRECATED.format(
            name="fetch_market",
            instead="read the market with MorphoReader",
        ),
        FutureWarning,
        stacklevel=2,
    )
    body = _post_query(
        _MARKET_QUERY,
        {"marketId": market_id, "chainId": chain_id},
        timeout,
        tolerate_not_found=False,
    )
    with _response_shape():
        market = _object(body.get("data") or {}).get("marketById")
        if not market:
            raise MorphoApiError(
                f"Market {market_id} not found on chain {chain_id} in Morpho index."
            )
        parsed = _parse_market(_object(market))
        if parsed.market_id != parse_morpho_market_id(market_id):
            raise MorphoApiError(
                f"Morpho API answered market {parsed.market_id}, not {market_id}"
            )
        return parsed


def _parse_market(raw: Mapping[str, object]) -> MorphoApiMarket:
    state = _object(raw.get("state") or {})
    loan = _object(raw["loanAsset"])
    collateral = _object(raw["collateralAsset"])
    market_id = _api_market_id(raw.get("marketId"))
    return MorphoApiMarket(
        market_id=market_id,
        lltv=_integer(raw["lltv"]),
        loan_token=_api_address(loan["address"]),
        loan_symbol=_text(loan["symbol"]),
        loan_decimals=_decimals(loan["decimals"]),
        collateral_token=_api_address(collateral["address"]),
        collateral_symbol=_text(collateral["symbol"]),
        collateral_decimals=_decimals(collateral["decimals"]),
        oracle=_api_address(_object(raw["oracle"])["address"]),
        irm=_api_address(raw["irmAddress"]),
        supply_assets=Amount(_integer(state.get("supplyAssets") or 0)),
        borrow_assets=Amount(_integer(state.get("borrowAssets") or 0)),
        liquidity_assets=Amount(_integer(state.get("liquidityAssets") or 0)),
        utilization=_number(state.get("utilization") or 0.0),
        supply_apy=_number(state.get("supplyApy") or 0.0),
        borrow_apy=_number(state.get("borrowApy") or 0.0),
        fee_wad=_integer(state.get("fee") or 0),
        timestamp=Timestamp(_integer(state.get("timestamp") or 0)),
        vaults=[
            _parse_vault(_object(v), market_id)
            for v in _array(raw.get("supplyingVaults") or [])
        ],
    )


_VAULT_V2_QUERY = """
query VaultV2($address: String!, $chainId: Int!) {
  vaultV2ByAddress(address: $address, chainId: $chainId) {
    address name symbol
    asset { address symbol decimals }
    totalAssets idleAssets liquidity sharePrice
    performanceFee performanceFeeRecipient
    managementFee managementFeeRecipient
    maxApy
    owner { address }
    curator { address }
    allocators { allocator { address } }
    sentinels { sentinel { address } }
    liquidityAdapter {
      __typename
      ... on MorphoMarketV1Adapter { address type assets }
      ... on MetaMorphoAdapter { address type assets metaMorpho { address symbol } }
    }
    adapters {
      items {
        __typename
        ... on MorphoMarketV1Adapter { address type assets }
        ... on MetaMorphoAdapter { address type assets metaMorpho { address symbol } }
      }
    }
    caps {
      items { id idData type absoluteCap relativeCap allocation }
    }
  }
}
"""

_VAULT_V1_QUERY = """
query VaultV1($address: String!, $chainId: Int!) {
  vaultByAddress(address: $address, chainId: $chainId) {
    address name symbol
    asset { address symbol decimals }
    state {
      totalAssets fee owner curator guardian feeRecipient
      allocation {
        market {
          marketId lltv
          loanAsset { symbol decimals }
          collateralAsset { symbol }
          state { supplyAssets borrowAssets supplyApy }
        }
        supplyAssets supplyCap
      }
    }
    allocators { address }
    publicAllocatorConfig {
      fee admin
      flowCaps { market { marketId } maxIn maxOut }
    }
  }
}
"""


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


def fetch_vault(
    address: ChecksumAddress, chain_id: ChainId, *, timeout: float = 10.0
) -> VaultV2Info | VaultV1Info:
    """Fetch a Morpho vault by address. Tries V2 first, falls back to V1.

    Raises `MorphoApiError` if the address is not a Morpho vault on this chain,
    and on a response it cannot parse.

    Deprecated: Morpho retires the API on 2027-01-31 and the V1 query already
    fails. `read_morpho_vault` returns the same snapshots from the chain.
    """
    warnings.warn(
        _DEPRECATED.format(name="fetch_vault", instead="use read_morpho_vault"),
        FutureWarning,
        stacklevel=2,
    )
    address = to_checksum_address(address)
    v2_body = _post_query(
        _VAULT_V2_QUERY, {"address": address, "chainId": chain_id}, timeout
    )
    with _response_shape():
        v2 = _object(v2_body.get("data") or {}).get("vaultV2ByAddress")
        if v2:
            return _parse_vault_v2(_object(v2))
    v1_body = _post_query(
        _VAULT_V1_QUERY, {"address": address, "chainId": chain_id}, timeout
    )
    with _response_shape():
        v1 = _object(v1_body.get("data") or {}).get("vaultByAddress")
        if v1:
            return _parse_vault_v1(_object(v1))
    raise MorphoApiError(
        f"Vault {address} not found on chain {chain_id} (neither V1 nor V2)."
    )


def _role_addresses(raw: object, role: str) -> list[ChecksumAddress]:
    """The addresses of ``[{role: {address}}]`` entries, skipping empty ones."""
    addresses = []
    for entry in _array(raw or []):
        if address := _object(_object(entry).get(role) or {}).get("address"):
            addresses.append(_api_address(address))
    return addresses


def _parse_vault_v2(raw: Mapping[str, object]) -> VaultV2Info:
    asset = _object(raw.get("asset") or {})
    liq_adapter = _object(raw.get("liquidityAdapter") or {})
    adapters = [
        _parse_v2_adapter(_object(a))
        for a in _array(_object(raw.get("adapters") or {}).get("items", []))
        if a
    ]
    caps = [
        _parse_v2_cap(_object(c))
        for c in _array(_object(raw.get("caps") or {}).get("items", []))
        if c
    ]
    return VaultV2Info(
        address=_api_address(raw.get("address")),
        name=_text(raw.get("name") or ""),
        symbol=_text(raw.get("symbol") or ""),
        asset_address=_api_address(asset.get("address")),
        asset_symbol=_text(asset.get("symbol") or ""),
        asset_decimals=_decimals(asset.get("decimals") or 0),
        total_assets=Amount(_integer(raw.get("totalAssets") or 0)),
        idle_assets=Amount(_integer(raw.get("idleAssets") or 0)),
        liquidity=Amount(_integer(raw.get("liquidity") or 0)),
        share_price=_number(raw.get("sharePrice") or 0.0),
        max_apy=_number(raw.get("maxApy") or 0.0),
        performance_fee=_number(raw.get("performanceFee") or 0.0),
        performance_fee_recipient=_api_optional_address(
            raw.get("performanceFeeRecipient")
        ),
        management_fee=_number(raw.get("managementFee") or 0.0),
        management_fee_recipient=_api_optional_address(
            raw.get("managementFeeRecipient")
        ),
        owner=_api_address(_object(raw.get("owner") or {}).get("address")),
        curator=_api_optional_address(_object(raw.get("curator") or {}).get("address")),
        allocators=_role_addresses(raw.get("allocators"), "allocator"),
        sentinels=_role_addresses(raw.get("sentinels"), "sentinel"),
        liquidity_adapter=_parse_v2_adapter(liq_adapter) if liq_adapter else None,
        adapters=adapters,
        caps=caps,
    )


def _parse_v2_adapter(raw: Mapping[str, object]) -> VaultV2Adapter:
    return VaultV2Adapter(
        address=_api_address(raw.get("address")),
        adapter_type=_text(raw.get("type") or raw.get("__typename") or ""),
        assets=Amount(_integer(raw.get("assets") or 0)),
        inner_vault=_api_optional_address(
            _object(raw.get("metaMorpho") or {}).get("address")
        ),
    )


def _parse_v2_cap(raw: Mapping[str, object]) -> VaultV2Cap:
    return decode_vault_v2_cap(
        cap_id=_text(raw.get("id") or ""),
        id_data=_text(raw.get("idData") or "0x"),
        absolute_cap=Amount(_integer(raw.get("absoluteCap") or 0)),
        relative_cap_wad=_integer(raw.get("relativeCap") or 0),
        allocation=Amount(_integer(raw.get("allocation") or 0)),
        cap_type=_text(raw.get("type") or "Unknown"),
    )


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


def _api_address(value: object) -> ChecksumAddress:
    if not isinstance(value, str) or not is_address(value):
        raise MorphoApiError(f"Morpho API returned an invalid address: {value!r}")
    return to_checksum_address(value)


def _api_optional_address(value: object) -> ChecksumAddress | None:
    return None if value is None or value == "" else _api_address(value)


def _api_market_id(value: object) -> MorphoBlueMarketId:
    try:
        return parse_morpho_market_id(str(value or ""))
    except ValueError as exc:
        raise MorphoApiError(
            f"Morpho API returned an invalid market id: {value!r}"
        ) from exc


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


def _parse_vault_v1(raw: Mapping[str, object]) -> VaultV1Info:
    asset = _object(raw.get("asset") or {})
    state = _object(raw.get("state") or {})
    allocations = []
    for item in _array(state.get("allocation") or []):
        entry = _object(item)
        market = _object(entry.get("market") or {})
        m_state = _object(market.get("state") or {})
        loan_asset = _object(market.get("loanAsset") or {})
        collat_asset = _object(market.get("collateralAsset") or {})
        allocations.append(
            VaultV1MarketAllocation(
                market_id=_api_market_id(market.get("marketId")),
                lltv=_integer(market.get("lltv") or 0),
                loan_symbol=_text(loan_asset.get("symbol") or ""),
                loan_decimals=_decimals(loan_asset.get("decimals") or 0),
                collateral_symbol=_text(collat_asset.get("symbol") or ""),
                market_supply_assets=Amount(_integer(m_state.get("supplyAssets") or 0)),
                market_borrow_assets=Amount(_integer(m_state.get("borrowAssets") or 0)),
                market_supply_apy=_number(m_state.get("supplyApy") or 0.0),
                supply_assets=Amount(_integer(entry.get("supplyAssets") or 0)),
                supply_cap=Amount(_integer(entry.get("supplyCap") or 0)),
            )
        )

    pac = raw.get("publicAllocatorConfig")
    flow_cap_summary: VaultFlowCap | None = None
    flow_caps: dict[MorphoBlueMarketId, tuple[int, int]] = {}
    if pac:
        pac = _object(pac)
        flow_cap_summary = VaultFlowCap(
            fee_wei=_integer(pac.get("fee") or 0),
            max_in=Amount(0),
            max_out=Amount(0),
            admin=_api_optional_address(pac.get("admin")),
        )
        for item in _array(pac.get("flowCaps") or []):
            fc = _object(item)
            if raw_mid := _object(fc.get("market") or {}).get("marketId"):
                flow_caps[_api_market_id(raw_mid)] = (
                    _integer(fc.get("maxIn") or 0),
                    _integer(fc.get("maxOut") or 0),
                )

    return VaultV1Info(
        address=_api_address(raw.get("address")),
        name=_text(raw.get("name") or ""),
        symbol=_text(raw.get("symbol") or ""),
        asset_address=_api_address(asset.get("address")),
        asset_symbol=_text(asset.get("symbol") or ""),
        asset_decimals=_decimals(asset.get("decimals") or 0),
        total_assets=Amount(_integer(state.get("totalAssets") or 0)),
        fee_wad=_integer(state.get("fee") or 0),
        owner=_api_address(state.get("owner")),
        curator=_api_optional_address(state.get("curator")),
        guardian=_api_optional_address(state.get("guardian")),
        fee_recipient=_api_optional_address(state.get("feeRecipient")),
        allocators=_allocator_addresses(raw.get("allocators")),
        allocations=allocations,
        public_allocator=flow_cap_summary,
        public_allocator_flow_caps=flow_caps,
    )


def _allocator_addresses(raw: object) -> list[ChecksumAddress]:
    """The addresses of ``[{address}]`` entries, skipping empty ones."""
    addresses = []
    for entry in _array(raw or []):
        if address := _object(entry).get("address"):
            addresses.append(_api_address(address))
    return addresses


def _is_market(entry: object, market_id: MorphoBlueMarketId) -> bool:
    """Whether an allocation or flow-cap ``entry`` names ``market_id``, in any
    spelling the API returns."""
    raw = _object(_object(entry).get("market") or {}).get("marketId")
    try:
        return parse_morpho_market_id(str(raw or "")) == market_id
    except ValueError:
        return False


def _parse_vault(
    raw: Mapping[str, object], market_id: MorphoBlueMarketId
) -> VaultAllocation:
    asset = _object(raw.get("asset") or {})
    state = _object(raw.get("state") or {})
    allocation_for_market = _object(
        next(
            (
                a
                for a in _array(state.get("allocation") or [])
                if _is_market(a, market_id)
            ),
            {},
        )
    )
    pac = raw.get("publicAllocatorConfig")
    flow_cap: VaultFlowCap | None = None
    if pac:
        pac = _object(pac)
        flow_for_market = next(
            (
                _object(fc)
                for fc in _array(pac.get("flowCaps") or [])
                if _is_market(fc, market_id)
            ),
            None,
        )
        if flow_for_market:
            flow_cap = VaultFlowCap(
                fee_wei=_integer(pac.get("fee") or 0),
                max_in=Amount(_integer(flow_for_market.get("maxIn") or 0)),
                max_out=Amount(_integer(flow_for_market.get("maxOut") or 0)),
                admin=_api_optional_address(pac.get("admin")),
            )
    return VaultAllocation(
        vault_address=_api_address(raw["address"]),
        vault_name=_text(raw.get("name") or ""),
        vault_symbol=_text(raw.get("symbol") or ""),
        asset_symbol=_text(asset.get("symbol") or ""),
        asset_decimals=_decimals(asset.get("decimals") or 0),
        total_assets=Amount(_integer(state.get("totalAssets") or 0)),
        supply_assets=Amount(_integer(allocation_for_market.get("supplyAssets") or 0)),
        supply_cap=Amount(_integer(allocation_for_market.get("supplyCap") or 0)),
        allocators=_allocator_addresses(raw.get("allocators")),
        flow_cap=flow_cap,
    )
