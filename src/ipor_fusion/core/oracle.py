from dataclasses import dataclass
from functools import partial

from eth_abi import decode
from eth_abi.exceptions import DecodingError
from eth_typing import ChecksumAddress
from eth_utils import keccak, to_checksum_address
from hexbytes import HexBytes

from ipor_fusion.core.context import Web3Context
from ipor_fusion.core.contract import Call, ContractWrapper, decode_decimals
from ipor_fusion.core.rpc_types import RpcLog
from ipor_fusion.errors import ContractRevertError, EmptyCallResultError
from ipor_fusion.types import Amount, Decimals, Price


@dataclass(slots=True)
class AssetPriceSource:
    asset: ChecksumAddress
    source: ChecksumAddress


def _price_decoder(asset: ChecksumAddress, value: tuple[int, int]) -> Price:
    amount, decimals = value
    return Price(asset=asset, amount=Amount(amount), decimals=decode_decimals(decimals))


class PriceOracleMiddleware(ContractWrapper):
    """Middleware for querying on-chain asset prices."""

    def get_source_of_asset_price(
        self, asset: ChecksumAddress
    ) -> Call[ChecksumAddress]:
        return self._view(
            "getSourceOfAssetPrice(address)",
            asset,
            output_types=["address"],
            decoder=to_checksum_address,
        )

    def chainlink_feed_registry(self) -> Call[ChecksumAddress]:
        return self._view(
            "CHAINLINK_FEED_REGISTRY()",
            output_types=["address"],
            decoder=to_checksum_address,
        )

    def get_asset_price(self, asset_address: ChecksumAddress) -> Call[Price]:
        return self._view(
            "getAssetPrice(address)",
            asset_address,
            output_types=["uint256", "uint256"],
            decoder=partial(_price_decoder, asset_address),
        )

    def base_currency_decimals(self) -> Call[Decimals]:
        """Decimals of every ``getAssetPrice`` answer. Only the middleware
        deployed before the August 2024 audit has this getter."""
        return self._view(
            "BASE_CURRENCY_DECIMALS()",
            output_types=["uint256"],
            decoder=decode_decimals,
        )

    # ── Composite read on ``ctx``: event replay ────────────────────────────

    def read_assets_price_sources(self, ctx: Web3Context) -> list[AssetPriceSource]:
        events = self._get_asset_price_source_updated_events(ctx)
        sources = []
        for event in events:
            (asset, source) = decode(["address", "address"], event["data"])
            sources.append(
                AssetPriceSource(
                    asset=to_checksum_address(asset),
                    source=to_checksum_address(source),
                )
            )
        return sources

    def _get_asset_price_source_updated_events(self, ctx: Web3Context) -> list[RpcLog]:
        event_signature_hash = HexBytes(
            keccak(text="AssetPriceSourceUpdated(address,address)")
        ).to_0x_hex()
        return list(
            ctx.get_logs(contract_address=self._address, topics=[event_signature_hash])
        )


class LegacyPriceOracleMiddleware(PriceOracleMiddleware):
    """The middleware deployed before the August 2024 audit: ``getAssetPrice``
    returns the price alone, in ``BASE_CURRENCY_DECIMALS()``, instead of
    ``(price, decimals)``."""

    def __init__(
        self,
        address: ChecksumAddress,
        base_currency_decimals: Decimals,
    ):
        super().__init__(address)
        self._base_currency_decimals = base_currency_decimals

    def get_asset_price(self, asset_address: ChecksumAddress) -> Call[Price]:
        return self._view(
            "getAssetPrice(address)",
            asset_address,
            output_types=["uint256"],
            decoder=lambda amount: Price(
                asset=asset_address,
                amount=amount,
                decimals=self._base_currency_decimals,
            ),
        )


def price_oracle_middleware(
    ctx: Web3Context, address: ChecksumAddress
) -> PriceOracleMiddleware:
    """Wrapper for the price oracle at ``address`` that decodes its
    ``getAssetPrice``: the legacy one when the oracle answers
    ``BASE_CURRENCY_DECIMALS()`` at ``ctx.default_block``.

    An eager resolver: it probes on ``ctx`` and returns a context-free wrapper
    that carries the ABI it found. That ABI holds for this chain and block;
    resolve again for another chain or an earlier snapshot."""
    oracle = PriceOracleMiddleware(address)
    try:
        decimals = oracle.base_currency_decimals().call(ctx)
    except (EmptyCallResultError, ContractRevertError, DecodingError):
        # With unusable base decimals the current ABI cannot decode a legacy
        # one-word price, so every price of such an oracle reads as unreadable.
        return oracle
    return LegacyPriceOracleMiddleware(address, decimals)


class PriceOracleMiddlewareManager(ContractWrapper):
    """Per-vault price-source overrides (`PriceOracleMiddlewareManager`).

    A zero source for an asset is not a missing price: it means "no override",
    so the read falls through to the global `PriceOracleMiddleware` this
    manager points at. Deliberately a sibling of `PriceOracleMiddleware` rather
    than a subclass — the two contracts share read signatures but emit
    different events (`AssetPriceSourceAdded`/`Removed` here), and the manager
    has no feed registry. Enumerate its overrides with `get_configured_assets`
    plus `get_source_of_asset_price`.
    """

    def set_assets_price_sources(
        self, assets: list[ChecksumAddress], sources: list[ChecksumAddress]
    ) -> Call[None]:
        """PRICE_ORACLE_MIDDLEWARE_MANAGER-only: point each asset at its price
        source. `sources[i]` overrides `assets[i]`; the contract rejects empty
        and length-mismatched arrays."""
        return self._write(
            "setAssetsPriceSources(address[],address[])", list(assets), list(sources)
        )

    def remove_assets_price_sources(self, assets: list[ChecksumAddress]) -> Call[None]:
        """PRICE_ORACLE_MIDDLEWARE_MANAGER-only inverse of
        `set_assets_price_sources`: drops the override, so the assets fall back
        to the global middleware."""
        return self._write("removeAssetsPriceSources(address[])", list(assets))

    def get_source_of_asset_price(
        self, asset: ChecksumAddress
    ) -> Call[ChecksumAddress]:
        """The override source, or the zero address when there is none."""
        return self._view(
            "getSourceOfAssetPrice(address)",
            asset,
            output_types=["address"],
            decoder=to_checksum_address,
        )

    def get_asset_price(self, asset_address: ChecksumAddress) -> Call[Price]:
        """Effective price, normalized to WAD regardless of what the feed reports."""
        return self._view(
            "getAssetPrice(address)",
            asset_address,
            output_types=["uint256", "uint256"],
            decoder=partial(_price_decoder, asset_address),
        )

    def get_configured_assets(self) -> Call[list[ChecksumAddress]]:
        """Assets carrying an override on this manager."""
        return self._view(
            "getConfiguredAssets()",
            output_types=["address[]"],
            decoder=lambda lst: [to_checksum_address(a) for a in lst],
        )

    def get_price_oracle_middleware(self) -> Call[ChecksumAddress]:
        """The global middleware that zero-source assets delegate to."""
        return self._view(
            "getPriceOracleMiddleware()",
            output_types=["address"],
            decoder=to_checksum_address,
        )
