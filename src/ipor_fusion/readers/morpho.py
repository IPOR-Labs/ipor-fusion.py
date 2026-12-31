import math
from collections.abc import Sequence
from dataclasses import dataclass

from eth_typing import ChecksumAddress
from eth_utils import function_signature_to_4byte_selector, keccak, to_checksum_address

from ipor_fusion.abi_encoding import encode
from ipor_fusion.chains import CHAIN_NAMES
from ipor_fusion.core.context import Web3Context
from ipor_fusion.core.contract import Call, ContractWrapper
from ipor_fusion.core.multicall import Multicall3
from ipor_fusion.errors import MorphoMarketNotFoundError, UnsupportedChainError
from ipor_fusion.types import (
    ZERO_ADDRESS,
    Amount,
    ChainId,
    Fee,
    MorphoBlueMarketId,
    Shares,
    Timestamp,
    morpho_market_id_bytes,
    parse_morpho_market_id,
)

WAD = 10**18
SECONDS_PER_YEAR = 365 * 24 * 60 * 60  # matches Morpho IRM YEAR constant

_addr = to_checksum_address

# Morpho Blue sits at its CREATE2 address (0xBBBB…EEFFCb) on Ethereum and Base
# only; every other chain carries an independent deployment. Keyed by chain ID.
MORPHO_BLUE_ADDRESSES: dict[ChainId, ChecksumAddress] = {
    ChainId(1): _addr("0xBBBBBbbBBb9cC5e90e3b3Af64bdAF62C37EEFFCb"),  # Ethereum
    ChainId(8453): _addr("0xBBBBBbbBBb9cC5e90e3b3Af64bdAF62C37EEFFCb"),  # Base
    ChainId(42161): _addr("0x6c247b1F6182318877311737BaC0844bAa518F5e"),  # Arbitrum One
    ChainId(56): _addr("0x01b0Bd309AA75547f7a37Ad7B1219A898E67a83a"),  # BNB Smart Chain
    ChainId(130): _addr("0x8f5ae9CddB9f68de460C77730b018Ae7E04a140A"),  # Unichain
    ChainId(137): _addr("0x1bF0c2541F820E775182832f06c0B7Fc27A25f67"),  # Polygon
    ChainId(143): _addr("0xD5D960E8C380B724a48AC59E2DfF1b2CB4a1eAee"),  # Monad
    ChainId(999): _addr("0x68e37dE8d93d3496ae143F2E900490f6280C57cD"),  # HyperEVM
    ChainId(4663): _addr("0x9D53d5E3bd5E8d4Cbfa6DB1ca238AEA02E651010"),  # Robinhood
    ChainId(747474): _addr("0xD50F2DffFd62f94Ee4AEd9ca05C61d0753268aBc"),  # Katana
}


def _chain_label(chain_id: ChainId) -> str:
    name = CHAIN_NAMES.get(chain_id)
    return f"{chain_id} ({name})" if name else str(chain_id)


def morpho_blue_address(chain_id: ChainId) -> ChecksumAddress:
    """Morpho Blue core contract address for ``chain_id``.

    Raises :class:`UnsupportedChainError` when no deployment is known —
    reading the Ethereum address on such a chain hits empty code and only
    fails at ABI-decode time, with no hint about the cause.
    """
    address = MORPHO_BLUE_ADDRESSES.get(chain_id)
    if address is not None:
        return address
    known = ", ".join(_chain_label(cid) for cid in sorted(MORPHO_BLUE_ADDRESSES))
    raise UnsupportedChainError(
        f"Morpho Blue address unknown for chain {_chain_label(chain_id)}; "
        f"known chains: {known}"
    )


# Morpho Blue's SharesMathLib: virtual shares and assets offset every
# conversion, so a market's first depositor cannot inflate the share price.
VIRTUAL_SHARES = 10**6
VIRTUAL_ASSETS = 1


def to_assets_down(shares: int, total_assets: int, total_shares: int) -> Amount:
    """``SharesMathLib.toAssetsDown``: supply shares to assets, rounded down."""
    return Amount(
        shares * (total_assets + VIRTUAL_ASSETS) // (total_shares + VIRTUAL_SHARES)
    )


def to_shares_down(assets: int, total_assets: int, total_shares: int) -> int:
    """``SharesMathLib.toSharesDown``: assets to shares, rounded down."""
    return assets * (total_shares + VIRTUAL_SHARES) // (total_assets + VIRTUAL_ASSETS)


def to_assets_up(shares: int, total_assets: int, total_shares: int) -> Amount:
    """``SharesMathLib.toAssetsUp``: borrow shares to assets, rounded up."""
    numerator = shares * (total_assets + VIRTUAL_ASSETS)
    denominator = total_shares + VIRTUAL_SHARES
    return Amount((numerator + denominator - 1) // denominator)


@dataclass(slots=True)
class MorphoMarket:
    """On-chain state of a Morpho Blue lending market."""

    total_supply_assets: Amount
    total_supply_shares: Shares
    total_borrow_assets: Amount
    total_borrow_shares: Shares
    last_update: Timestamp
    fee: Fee


@dataclass(slots=True)
class MorphoPosition:
    """User position within a Morpho Blue market."""

    supply_shares: Shares
    borrow_shares: Shares
    collateral: Amount


@dataclass(slots=True)
class MorphoMarketParams:
    """Configuration parameters defining a Morpho Blue market."""

    loan_token: ChecksumAddress
    collateral_token: ChecksumAddress
    oracle: ChecksumAddress
    irm: ChecksumAddress
    lltv: int


@dataclass(slots=True)
class MorphoMarketRates:
    """Continuously-compounded APYs for a Morpho Blue market.

    `utilization` is `totalBorrowAssets / totalSupplyAssets` (0.0 if supply is 0).
    `borrow_apy` is computed from the IRM's `borrowRateView` rate-per-second using
    continuous compounding (`exp(r * YEAR) - 1`), matching what the Morpho UI shows.
    `supply_apy` accounts for utilization and the protocol fee.
    `rate_per_second_wad` is the raw rate returned by the IRM, scaled by 1e18.
    """

    rate_per_second_wad: int
    utilization: float
    borrow_apy: float
    supply_apy: float


@dataclass(slots=True)
class MorphoPositionBreakdown:
    """User position in a Morpho Blue market, expressed in asset amounts.

    `collateral` is denominated in the market's collateral token; `borrow_assets`
    and `supply_assets` are denominated in the loan token. Shares are converted
    to assets using Morpho's rounding convention (round-up for borrow, round-down
    for supply — matches what the protocol credits on redeem).
    """

    market_id: MorphoBlueMarketId
    loan_token: ChecksumAddress
    collateral_token: ChecksumAddress
    collateral: Amount
    borrow_assets: Amount
    supply_assets: Amount


def morpho_blue_market_id(params: MorphoMarketParams) -> MorphoBlueMarketId:
    """The id Morpho Blue keys ``params`` by:
    ``keccak256(abi.encode(loanToken, collateralToken, oracle, irm, lltv))``."""
    encoded = encode(
        ["address", "address", "address", "address", "uint256"],
        [
            params.loan_token,
            params.collateral_token,
            params.oracle,
            params.irm,
            params.lltv,
        ],
    )
    return parse_morpho_market_id(keccak(encoded))


def _market_decoder(value: tuple[int, int, int, int, int, int]) -> MorphoMarket:
    supply_assets, supply_shares, borrow_assets, borrow_shares, last_update, fee = value
    return MorphoMarket(
        total_supply_assets=Amount(supply_assets),
        total_supply_shares=Shares(supply_shares),
        total_borrow_assets=Amount(borrow_assets),
        total_borrow_shares=Shares(borrow_shares),
        last_update=Timestamp(last_update),
        fee=Fee(fee),
    )


def _position_decoder(value: tuple[int, int, int]) -> MorphoPosition:
    supply_shares, borrow_shares, collateral = value
    return MorphoPosition(
        supply_shares=Shares(supply_shares),
        borrow_shares=Shares(borrow_shares),
        collateral=Amount(collateral),
    )


def _market_params_decoder(
    value: tuple[str, str, str, str, int],
) -> MorphoMarketParams:
    loan, collateral, oracle, irm, lltv = value
    return MorphoMarketParams(
        loan_token=to_checksum_address(loan),
        collateral_token=to_checksum_address(collateral),
        oracle=to_checksum_address(oracle),
        irm=to_checksum_address(irm),
        lltv=lltv,
    )


class MorphoReader(ContractWrapper):
    """Reader for Morpho Blue protocol on-chain state."""

    def market(self, market_id: MorphoBlueMarketId) -> Call[MorphoMarket]:
        return self._view(
            "market(bytes32)",
            morpho_market_id_bytes(market_id),
            output_types=[
                "uint128",
                "uint128",
                "uint128",
                "uint128",
                "uint128",
                "uint128",
            ],
            decoder=_market_decoder,
        )

    def position(
        self, market_id: MorphoBlueMarketId, user: ChecksumAddress
    ) -> Call[MorphoPosition]:
        return self._view(
            "position(bytes32,address)",
            morpho_market_id_bytes(market_id),
            user,
            output_types=["uint256", "uint128", "uint128"],
            decoder=_position_decoder,
        )

    def read_position_breakdown(
        self, ctx: Web3Context, market_id: MorphoBlueMarketId, user: ChecksumAddress
    ) -> MorphoPositionBreakdown:
        """Return the user's position with shares converted to asset amounts.

        Combines `position()`, `market()`, and `market_params()` reads in one
        Multicall3 round trip.
        """
        batch = Multicall3(ctx).batch()
        pos_read = batch.add(self.position(market_id, user))
        market_read = batch.add(self.market(market_id))
        params_read = batch.add(self.market_params(market_id))
        batch.run()
        return _position_breakdown(
            market_id, pos_read.value, market_read.value, params_read.value
        )

    def read_position_breakdowns(
        self,
        ctx: Web3Context,
        market_ids: Sequence[MorphoBlueMarketId],
        user: ChecksumAddress,
    ) -> list[MorphoPositionBreakdown | None]:
        """:meth:`read_position_breakdown` for every market in one Multicall3
        batch (one round trip per batch size, or one read per call without
        Multicall3), in ``market_ids`` order.

        ``None`` for a market whose position, state or params read reverts,
        returns no data or cannot be decoded; a transport error raises.
        """
        batch = Multicall3(ctx).batch()
        reads = [
            (
                batch.try_add(self.position(market_id, user)),
                batch.try_add(self.market(market_id)),
                batch.try_add(self.market_params(market_id)),
            )
            for market_id in market_ids
        ]
        batch.run()
        breakdowns: list[MorphoPositionBreakdown | None] = []
        for market_id, (pos, market, params) in zip(market_ids, reads, strict=True):
            if pos.value is None or market.value is None or params.value is None:
                breakdowns.append(None)
            else:
                breakdowns.append(
                    _position_breakdown(
                        market_id, pos.value, market.value, params.value
                    )
                )
        return breakdowns

    def market_params(self, market_id: MorphoBlueMarketId) -> Call[MorphoMarketParams]:
        return self._view(
            "idToMarketParams(bytes32)",
            morpho_market_id_bytes(market_id),
            output_types=["address", "address", "address", "address", "uint256"],
            decoder=_market_params_decoder,
        )

    def read_existing_market(
        self, ctx: Web3Context, market_id: MorphoBlueMarketId
    ) -> tuple[MorphoMarketParams, MorphoMarket]:
        """Read `idToMarketParams` + `market`, rejecting IDs never created here.

        Morpho itself treats `lastUpdate == 0` as "market does not exist". An
        unknown ID otherwise decodes to all-zero params and state, and the
        first downstream use (e.g. calling the zero-address IRM) fails with an
        unrelated decode error.
        """
        params = self.market_params(market_id).call(ctx)
        market = self.market(market_id).call(ctx)
        if market.last_update == 0:
            raise MorphoMarketNotFoundError(
                f"Morpho Blue market {market_id} does not exist on chain "
                f"{ctx.chain_id} (Morpho at {self.address})"
            )
        return params, market

    def read_rates(
        self, ctx: Web3Context, market_id: MorphoBlueMarketId
    ) -> MorphoMarketRates:
        """Read the IRM and derive supply/borrow APYs for the market.

        Calls `borrowRateView(marketParams, market)` on the market's IRM contract.
        APY is continuously compounded using `SECONDS_PER_YEAR = 365 * 86400`,
        matching how the Morpho frontend displays rates.
        """
        market = self.market(market_id).call(ctx)
        params = self.market_params(market_id).call(ctx)
        return self.read_rates_from(ctx, market, params)

    def read_rates_from(
        self, ctx: Web3Context, market: MorphoMarket, params: MorphoMarketParams
    ) -> MorphoMarketRates:
        """Compute APYs given pre-fetched market state and params; reads the
        market's IRM (`borrowRateView`) on ``ctx`` unless it is the zero address.

        Use this when the caller has already read `market()` and `market_params()`
        to avoid two redundant RPC roundtrips.
        """
        if params.irm == ZERO_ADDRESS:
            # Morpho skips the IRM when irm == address(0) (MetaMorpho "idle"
            # markets): no interest accrues, so every rate is zero.
            rate_wad = 0
        else:
            rate_wad = irm_borrow_rate_call(params, market).call(ctx)
        return market_rates(rate_wad, market)


def w_taylor_compounded(rate_wad: int, elapsed: int) -> int:
    """``MathLib.wTaylorCompounded``: ``exp(rate * elapsed) - 1`` in WAD, to
    the third term, each rounded down as the contract does."""
    first = rate_wad * elapsed
    second = first * first // (2 * WAD)
    third = second * first // (3 * WAD)
    return first + second + third


def accrue_interest(
    market: MorphoMarket, rate_wad: int, timestamp: Timestamp
) -> MorphoMarket:
    """``market`` with the interest accrued from its last update to
    ``timestamp`` at the IRM's borrow rate ``rate_wad``, exactly as Morpho
    Blue's ``_accrueInterest`` (and ``MorphoBalancesLib``) compute it: the
    borrow and supply grow by the same interest, and the protocol fee is
    minted to the fee recipient as supply shares."""
    elapsed = timestamp - market.last_update
    if elapsed <= 0:
        return market
    interest = (
        market.total_borrow_assets * w_taylor_compounded(rate_wad, elapsed) // WAD
    )
    supply_assets = market.total_supply_assets + interest
    supply_shares = market.total_supply_shares
    if market.fee:
        fee_amount = interest * market.fee // WAD
        supply_shares += to_shares_down(
            fee_amount, supply_assets - fee_amount, supply_shares
        )
    return MorphoMarket(
        total_supply_assets=Amount(supply_assets),
        total_supply_shares=Shares(supply_shares),
        total_borrow_assets=Amount(market.total_borrow_assets + interest),
        total_borrow_shares=market.total_borrow_shares,
        last_update=timestamp,
        fee=market.fee,
    )


def market_rates(rate_wad: int, market: MorphoMarket) -> MorphoMarketRates:
    """The APYs of ``market`` at the IRM's borrow rate ``rate_wad`` (per
    second, 1e18 = 100%): continuously compounded borrow APY, and the supply
    APY it pays after utilization and the protocol fee."""
    rate = rate_wad / WAD
    borrow_apy = math.expm1(rate * SECONDS_PER_YEAR)
    if market.total_supply_assets > 0:
        utilization = market.total_borrow_assets / market.total_supply_assets
    else:
        utilization = 0.0
    fee_factor = 1.0 - market.fee / WAD
    supply_apy = borrow_apy * utilization * fee_factor
    return MorphoMarketRates(
        rate_per_second_wad=rate_wad,
        utilization=utilization,
        borrow_apy=borrow_apy,
        supply_apy=supply_apy,
    )


def irm_borrow_rate_call(params: MorphoMarketParams, market: MorphoMarket) -> Call[int]:
    """`borrowRateView((MarketParams),(Market))` on the market's IRM: the
    borrow rate per second, scaled by 1e18 (Morpho convention). Not for a
    market whose IRM is the zero address, which has no rate to read."""
    selector = function_signature_to_4byte_selector(
        "borrowRateView("
        "(address,address,address,address,uint256),"
        "(uint128,uint128,uint128,uint128,uint128,uint128)"
        ")"
    )
    payload = encode(
        [
            "(address,address,address,address,uint256)",
            "(uint128,uint128,uint128,uint128,uint128,uint128)",
        ],
        [
            (
                params.loan_token,
                params.collateral_token,
                params.oracle,
                params.irm,
                params.lltv,
            ),
            (
                market.total_supply_assets,
                market.total_supply_shares,
                market.total_borrow_assets,
                market.total_borrow_shares,
                market.last_update,
                market.fee,
            ),
        ],
    )
    return Call(to=params.irm, data=selector + payload, output_types=["uint256"])


def _position_breakdown(
    market_id: MorphoBlueMarketId,
    pos: MorphoPosition,
    market: MorphoMarket,
    params: MorphoMarketParams,
) -> MorphoPositionBreakdown:
    return MorphoPositionBreakdown(
        market_id=market_id,
        loan_token=params.loan_token,
        collateral_token=params.collateral_token,
        collateral=pos.collateral,
        borrow_assets=Amount(
            to_assets_up(
                pos.borrow_shares,
                market.total_borrow_assets,
                market.total_borrow_shares,
            )
        ),
        supply_assets=Amount(
            to_assets_down(
                pos.supply_shares,
                market.total_supply_assets,
                market.total_supply_shares,
            )
        ),
    )
