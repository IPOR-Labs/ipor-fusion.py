"""Unit tests for reader decoding — mock _call(), verify dataclass output."""

from unittest.mock import MagicMock

import pytest
from _multicall import multicall_aware, sequenced
from eth_abi import decode, encode
from eth_utils import function_signature_to_4byte_selector
from web3 import Web3
from web3.exceptions import ContractLogicError

from ipor_fusion.errors import MorphoMarketNotFoundError, UnsupportedChainError
from ipor_fusion.readers.aave_v3 import (
    AaveV3FuseReader,
    AaveV3PositionBreakdown,
    AaveV3Reader,
    AaveV3ReserveTokens,
    AaveV3UserAccountData,
)
from ipor_fusion.readers.compound_v3 import CompoundV3FuseReader, CompoundV3Reader
from ipor_fusion.readers.euler_v2 import (
    EULER_USD_UNIT_OF_ACCOUNT,
    EulerV2AccountLiquidity,
    EulerV2VaultReader,
)
from ipor_fusion.readers.morpho import (
    MORPHO_BLUE_ADDRESSES,
    MorphoMarket,
    MorphoMarketParams,
    MorphoMarketRates,
    MorphoPosition,
    MorphoPositionBreakdown,
    MorphoReader,
    morpho_blue_address,
)
from ipor_fusion.readers.ramses_v2 import RamsesV2Position, RamsesV2Reader
from ipor_fusion.readers.uniswap_v3 import UniswapV3Position, UniswapV3Reader
from ipor_fusion.types import Amount

# Deterministic test addresses
CONTRACT_ADDR = Web3.to_checksum_address("0x1111111111111111111111111111111111111111")
USER_ADDR = Web3.to_checksum_address("0xaAaAaAaaAaAaAaaAaAAAAAAAAaaaAaAaAaaAaaAa")
TOKEN_A = Web3.to_checksum_address("0xbBbBBBBbbBBBbbbBbbBbbbbBBbBbbbbBbBbbBBbB")
TOKEN_B = Web3.to_checksum_address("0xCcCCccccCCCCcCCCCCCcCcCccCcCCCcCcccccccC")
ORACLE = Web3.to_checksum_address("0xdDdDddDdDdddDDddDDddDDDDdDdDDdDDdDDDDDDd")
IRM = Web3.to_checksum_address("0xEeeeeEeeeEeEeeEeEeEeeEEEeeeeEeeeeeeeEEeE")

MARKET_ID = "a" * 64


def _make_reader(cls):
    """Create a reader instance with a mocked Web3Context.

    Returns (reader, mock_ctx) so tests can set return values on mock_ctx
    without accessing protected attributes.
    """
    ctx = MagicMock()
    return cls(CONTRACT_ADDR), ctx


# ── Morpho ─────────────────────────────────────────────────────────────


class TestMorphoReaderMarket:
    def test_market_decodes_all_fields(self):
        reader, ctx = _make_reader(MorphoReader)
        raw = encode(
            ["uint128", "uint128", "uint128", "uint128", "uint128", "uint128"],
            [1000, 2000, 3000, 4000, 1700000000, 500],
        )
        ctx.call.return_value = raw

        result = reader.market(MARKET_ID).call(ctx)

        assert isinstance(result, MorphoMarket)
        assert result.total_supply_assets == 1000
        assert result.total_supply_shares == 2000
        assert result.total_borrow_assets == 3000
        assert result.total_borrow_shares == 4000
        assert result.last_update == 1700000000
        assert result.fee == 500


class TestMorphoReaderPosition:
    def test_position_decodes_all_fields(self):
        reader, ctx = _make_reader(MorphoReader)
        raw = encode(["uint256", "uint128", "uint128"], [5000, 100, 200])
        ctx.call.return_value = raw

        result = reader.position(MARKET_ID, USER_ADDR).call(ctx)

        assert isinstance(result, MorphoPosition)
        assert result.supply_shares == 5000
        assert result.borrow_shares == 100
        assert result.collateral == 200

    def test_position_calls_morpho_with_the_market_and_user(self):
        reader, _ = _make_reader(MorphoReader)

        call = reader.position(MARKET_ID, USER_ADDR)

        assert call.to == CONTRACT_ADDR
        assert call.calldata == function_signature_to_4byte_selector(
            "position(bytes32,address)"
        ) + encode(["bytes32", "address"], [bytes.fromhex(MARKET_ID), USER_ADDR])


class TestMorphoReaderMarketParams:
    def test_market_params_decodes_addresses_and_lltv(self):
        reader, ctx = _make_reader(MorphoReader)
        raw = encode(
            ["address", "address", "address", "address", "uint256"],
            [TOKEN_A, TOKEN_B, ORACLE, IRM, 860000000000000000],
        )
        ctx.call.return_value = raw

        result = reader.market_params(MARKET_ID).call(ctx)

        assert isinstance(result, MorphoMarketParams)
        assert result.loan_token == TOKEN_A
        assert result.collateral_token == TOKEN_B
        assert result.oracle == ORACLE
        assert result.irm == IRM
        assert result.lltv == 860000000000000000


# ── Aave V3 ────────────────────────────────────────────────────────────


class TestAaveV3Reader:
    def test_get_user_account_data_decodes_all_fields(self):
        reader, ctx = _make_reader(AaveV3Reader)
        raw = encode(
            ["uint256", "uint256", "uint256", "uint256", "uint256", "uint256"],
            [
                10_000_000_000,
                5_000_000_000,
                3_000_000_000,
                8500,
                8000,
                1_500_000_000_000_000_000,
            ],
        )
        ctx.call.return_value = raw

        result = reader.get_user_account_data(USER_ADDR).call(ctx)

        assert isinstance(result, AaveV3UserAccountData)
        assert result.total_collateral_base == 10_000_000_000
        assert result.total_debt_base == 5_000_000_000
        assert result.available_borrows_base == 3_000_000_000
        assert result.current_liquidation_threshold == 8500
        assert result.ltv == 8000
        assert result.health_factor == 1_500_000_000_000_000_000


class TestAaveV3ReaderReserveTokens:
    A_TOKEN = Web3.to_checksum_address("0x1010101010101010101010101010101010101010")
    STABLE_DEBT = Web3.to_checksum_address("0x2020202020202020202020202020202020202020")
    VARIABLE_DEBT = Web3.to_checksum_address(
        "0x3030303030303030303030303030303030303030"
    )
    IR_STRATEGY = Web3.to_checksum_address("0x4040404040404040404040404040404040404040")

    def _encode_reserve_data(self) -> bytes:
        return encode(
            [
                "uint256",
                "uint128",
                "uint128",
                "uint128",
                "uint128",
                "uint128",
                "uint40",
                "uint16",
                "address",
                "address",
                "address",
                "address",
                "uint128",
                "uint128",
                "uint128",
            ],
            [
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                self.A_TOKEN,
                self.STABLE_DEBT,
                self.VARIABLE_DEBT,
                self.IR_STRATEGY,
                0,
                0,
                0,
            ],
        )

    def test_reserve_tokens_returns_three_addresses(self):
        reader, ctx = _make_reader(AaveV3Reader)
        ctx.call.return_value = self._encode_reserve_data()

        tokens = reader.reserve_tokens(TOKEN_A).call(ctx)

        assert isinstance(tokens, AaveV3ReserveTokens)
        assert tokens.a_token == self.A_TOKEN
        assert tokens.stable_debt_token == self.STABLE_DEBT
        assert tokens.variable_debt_token == self.VARIABLE_DEBT


class TestAaveV3ReaderPositionBreakdown:
    A_TOKEN = Web3.to_checksum_address("0x1010101010101010101010101010101010101010")
    STABLE_DEBT = Web3.to_checksum_address("0x2020202020202020202020202020202020202020")
    VARIABLE_DEBT = Web3.to_checksum_address(
        "0x3030303030303030303030303030303030303030"
    )
    ZERO = Web3.to_checksum_address("0x0000000000000000000000000000000000000000")

    @staticmethod
    def _reserve_data(stable_debt_token, a_token, variable_debt_token) -> bytes:
        return encode(
            [
                "uint256",
                "uint128",
                "uint128",
                "uint128",
                "uint128",
                "uint128",
                "uint40",
                "uint16",
                "address",
                "address",
                "address",
                "address",
                "uint128",
                "uint128",
                "uint128",
            ],
            [
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                a_token,
                stable_debt_token,
                variable_debt_token,
                Web3.to_checksum_address("0x" + "44" * 20),
                0,
                0,
                0,
            ],
        )

    def test_position_breakdown_aggregates_balances(self):
        reader, ctx = _make_reader(AaveV3Reader)
        ctx.call.side_effect = sequenced(
            [
                self._reserve_data(self.STABLE_DEBT, self.A_TOKEN, self.VARIABLE_DEBT),
                encode(["uint256"], [12345]),  # aToken.balanceOf
                encode(["uint256"], [678]),  # variableDebtToken.balanceOf
                encode(["uint256"], [9]),  # stableDebtToken.balanceOf
            ]
        )

        breakdown = reader.read_position_breakdown(ctx, TOKEN_A, USER_ADDR)

        assert isinstance(breakdown, AaveV3PositionBreakdown)
        assert breakdown.asset == TOKEN_A
        assert breakdown.a_token == self.A_TOKEN
        assert breakdown.variable_debt_token == self.VARIABLE_DEBT
        assert breakdown.stable_debt_token == self.STABLE_DEBT
        assert breakdown.supply == 12345
        assert breakdown.variable_debt == 678
        assert breakdown.stable_debt == 9
        assert not breakdown.is_empty

    def test_position_breakdown_skips_stable_when_zero_address(self):
        reader, ctx = _make_reader(AaveV3Reader)
        ctx.call.side_effect = sequenced(
            [
                self._reserve_data(self.ZERO, self.A_TOKEN, self.VARIABLE_DEBT),
                encode(["uint256"], [0]),  # aToken.balanceOf
                encode(["uint256"], [0]),  # variableDebtToken.balanceOf
            ]
        )

        breakdown = reader.read_position_breakdown(ctx, TOKEN_A, USER_ADDR)

        assert breakdown.stable_debt == 0
        assert breakdown.is_empty

    def test_position_breakdown_is_empty_for_asset_not_listed_on_pool(self):
        """An unlisted asset has a zeroed ReserveData: no token is queried
        (balanceOf on the zero address returns no data and would raise)."""
        reader, ctx = _make_reader(AaveV3Reader)
        ctx.call.return_value = self._reserve_data(self.ZERO, self.ZERO, self.ZERO)

        breakdown = reader.read_position_breakdown(ctx, TOKEN_A, USER_ADDR)

        assert breakdown.is_empty
        ctx.call.assert_called_once()

    def test_position_breakdowns_read_every_asset_in_two_round_trips(self):
        """Reserve tokens for every asset, then every balance: two eth_calls. An
        asset whose reserve data or a balance fails is None, the rest stand."""
        reader, ctx = _make_reader(AaveV3Reader)
        broken_a_token = Web3.to_checksum_address("0x" + "55" * 20)
        reserve = function_signature_to_4byte_selector("getReserveData(address)")
        balance_of = function_signature_to_4byte_selector("balanceOf(address)")
        balances = {self.A_TOKEN: 7, self.VARIABLE_DEBT: 3}

        def handler(to: str, data: bytes) -> bytes:
            if data[:4] == reserve:
                asset = Web3.to_checksum_address(data[16:36])
                if asset == TOKEN_A:
                    return self._reserve_data(
                        self.ZERO, self.A_TOKEN, self.VARIABLE_DEBT
                    )
                if asset == TOKEN_B:
                    return self._reserve_data(
                        self.ZERO, broken_a_token, self.VARIABLE_DEBT
                    )
                raise ContractLogicError("execution reverted")
            assert data[:4] == balance_of
            if to not in balances:
                raise ContractLogicError("execution reverted")
            return encode(["uint256"], [balances[to]])

        ctx.call.side_effect = multicall_aware(handler)

        breakdowns = reader.read_position_breakdowns(
            ctx, [TOKEN_A, TOKEN_B, ORACLE], USER_ADDR
        )

        assert ctx.call.call_count == 2
        first, second, third = breakdowns
        assert first is not None
        assert (first.supply, first.variable_debt, first.stable_debt) == (7, 3, 0)
        assert first == reader.read_position_breakdown(ctx, TOKEN_A, USER_ADDR)
        assert second is None  # its aToken balance failed
        assert third is None  # its reserve data failed


class TestAaveV3FuseReaderPool:
    PROVIDER = Web3.to_checksum_address("0x3030303030303030303030303030303030303030")
    POOL = Web3.to_checksum_address("0x4040404040404040404040404040404040404040")

    def test_pool_reads_provider_from_fuse_then_pool_from_provider(self):
        reader, ctx = _make_reader(AaveV3FuseReader)
        ctx.call.side_effect = [
            encode(["address"], [self.PROVIDER]),
            encode(["address"], [self.POOL]),
        ]

        assert reader.read_pool(ctx) == self.POOL

        (fuse_call, provider_call) = ctx.call.call_args_list
        assert fuse_call.args == (
            CONTRACT_ADDR,
            function_signature_to_4byte_selector("AAVE_V3_POOL_ADDRESSES_PROVIDER()"),
        )
        assert provider_call.args == (
            self.PROVIDER,
            function_signature_to_4byte_selector("getPool()"),
        )


class TestEulerV2VaultReader:
    def _args(self, call, signature: str, types: list[str]) -> tuple:
        assert call.to == CONTRACT_ADDR
        assert call.data[:4] == function_signature_to_4byte_selector(signature)
        return decode(types, call.data[4:])

    def test_debt_of_encodes_account_and_decodes_amount(self):
        reader, ctx = _make_reader(EulerV2VaultReader)
        call = reader.debt_of(USER_ADDR)
        (account,) = self._args(call, "debtOf(address)", ["address"])
        assert Web3.to_checksum_address(account) == USER_ADDR
        ctx.call.return_value = encode(["uint256"], [1_234_567])

        assert call.call(ctx) == 1_234_567

    def test_account_liquidity_full_asks_for_liquidation_values(self):
        reader, ctx = _make_reader(EulerV2VaultReader)
        call = reader.account_liquidity_full(USER_ADDR)
        account, liquidation = self._args(
            call, "accountLiquidityFull(address,bool)", ["address", "bool"]
        )
        assert Web3.to_checksum_address(account) == USER_ADDR
        assert liquidation is True
        ctx.call.return_value = encode(
            ["address[]", "uint256[]", "uint256"],
            [[TOKEN_A.lower(), TOKEN_B.lower()], [700, 300], 800],
        )

        result = call.call(ctx)

        assert isinstance(result, EulerV2AccountLiquidity)
        assert result.collaterals == [TOKEN_A, TOKEN_B]
        assert result.risk_adjusted_collateral_values == [700, 300]
        assert result.liability_value == 800

    def test_account_liquidity_full_decodes_an_account_without_collateral(self):
        reader, ctx = _make_reader(EulerV2VaultReader)
        ctx.call.return_value = encode(
            ["address[]", "uint256[]", "uint256"], [[], [], 0]
        )

        result = reader.account_liquidity_full(USER_ADDR).call(ctx)

        assert result.collaterals == []
        assert result.risk_adjusted_collateral_values == []
        assert result.liability_value == 0

    def test_ltv_liquidation_encodes_collateral_and_decodes_bps(self):
        reader, ctx = _make_reader(EulerV2VaultReader)
        call = reader.ltv_liquidation(TOKEN_A)
        (collateral,) = self._args(call, "LTVLiquidation(address)", ["address"])
        assert Web3.to_checksum_address(collateral) == TOKEN_A
        ctx.call.return_value = encode(["uint16"], [9_700])

        assert call.call(ctx) == 9_700

    def test_unit_of_account_decodes_a_checksummed_address(self):
        reader, ctx = _make_reader(EulerV2VaultReader)
        call = reader.unit_of_account()
        assert self._args(call, "unitOfAccount()", []) == ()
        ctx.call.return_value = encode(["address"], [EULER_USD_UNIT_OF_ACCOUNT.lower()])

        assert call.call(ctx) == EULER_USD_UNIT_OF_ACCOUNT


class TestMorphoReaderPositionBreakdown:
    def test_position_breakdown_converts_shares_to_assets(self):
        reader, ctx = _make_reader(MorphoReader)
        # position(): supply_shares=1000e6, borrow_shares=500e6, collateral=42
        position_raw = encode(
            ["uint256", "uint128", "uint128"], [1000 * 10**6, 500 * 10**6, 42]
        )
        # market(): supply 2_000_100 assets / 2_000_000e6 shares,
        #           borrow 1_500_250 assets / 1_500_000e6 shares (accrued interest)
        market_raw = encode(
            ["uint128", "uint128", "uint128", "uint128", "uint128", "uint128"],
            [2_000_100, 2_000_000 * 10**6, 1_500_250, 1_500_000 * 10**6, 1700000000, 0],
        )
        params_raw = encode(
            ["address", "address", "address", "address", "uint256"],
            [TOKEN_A, TOKEN_B, ORACLE, IRM, 860000000000000000],
        )
        ctx.call.side_effect = sequenced([position_raw, market_raw, params_raw])

        result = reader.read_position_breakdown(ctx, MARKET_ID, USER_ADDR)

        assert isinstance(result, MorphoPositionBreakdown)
        assert result.market_id == MARKET_ID
        assert result.loan_token == TOKEN_A
        assert result.collateral_token == TOKEN_B
        assert result.collateral == 42
        # SharesMathLib.toAssetsUp: ceil(500e6 * 1_500_251 / (1_500_000e6 + 1e6))
        # = ceil(500.0833...) = 501
        assert result.borrow_assets == 501
        # toAssetsDown: 1000e6 * 2_000_101 // (2_000_000e6 + 1e6) = 1000 (1000.0495...)
        assert result.supply_assets == 1000

    def test_position_breakdown_handles_empty_market(self):
        reader, ctx = _make_reader(MorphoReader)
        position_raw = encode(["uint256", "uint128", "uint128"], [0, 0, 0])
        market_raw = encode(
            ["uint128", "uint128", "uint128", "uint128", "uint128", "uint128"],
            [0, 0, 0, 0, 0, 0],
        )
        params_raw = encode(
            ["address", "address", "address", "address", "uint256"],
            [TOKEN_A, TOKEN_B, ORACLE, IRM, 0],
        )
        ctx.call.side_effect = sequenced([position_raw, market_raw, params_raw])

        result = reader.read_position_breakdown(ctx, MARKET_ID, USER_ADDR)

        assert result.borrow_assets == 0
        assert result.supply_assets == 0
        assert result.collateral == 0

    def test_position_breakdowns_read_every_market_in_one_round_trip(self):
        reader, ctx = _make_reader(MorphoReader)
        broken = "0x" + "b" * 64
        market_sel = function_signature_to_4byte_selector("market(bytes32)")

        def handler(_to: str, data: bytes) -> bytes:
            if data[:4] == market_sel and data[4:36] == bytes.fromhex("b" * 64):
                raise ContractLogicError("execution reverted")
            if data[:4] == market_sel:
                return encode(["uint128"] * 6, [2_000, 2_000 * 10**6, 0, 0, 0, 0])
            if data[:4] == function_signature_to_4byte_selector(
                "idToMarketParams(bytes32)"
            ):
                return encode(
                    ["address", "address", "address", "address", "uint256"],
                    [TOKEN_A, TOKEN_B, ORACLE, IRM, 0],
                )
            return encode(["uint256", "uint128", "uint128"], [10**6, 0, 5])

        ctx.call.side_effect = multicall_aware(handler)
        good = "0x" + MARKET_ID

        breakdowns = reader.read_position_breakdowns(ctx, [good, broken], USER_ADDR)

        assert ctx.call.call_count == 1
        first, second = breakdowns
        assert first == reader.read_position_breakdown(ctx, good, USER_ADDR)
        assert first is not None and first.supply_assets == 1  # 1e6 * 2001 // 2001e6
        assert first.collateral == 5
        assert second is None


class TestMorphoBlueAddress:
    def test_ethereum_and_base_share_the_create2_address(self):
        assert morpho_blue_address(1) == morpho_blue_address(8453)
        assert morpho_blue_address(1) == Web3.to_checksum_address(
            "0xBBBBBbbBBb9cC5e90e3b3Af64bdAF62C37EEFFCb"
        )

    def test_arbitrum_has_its_own_deployment(self):
        assert morpho_blue_address(42161) != morpho_blue_address(1)
        assert morpho_blue_address(42161) == MORPHO_BLUE_ADDRESSES[42161]

    def test_every_entry_is_checksummed(self):
        for address in MORPHO_BLUE_ADDRESSES.values():
            assert Web3.is_checksum_address(address)

    def test_unknown_chain_raises_with_known_chains_listed(self):
        with pytest.raises(UnsupportedChainError) as exc_info:
            morpho_blue_address(250)
        message = str(exc_info.value)
        assert "chain 250 (fantom)" in message
        assert "1 (ethereum)" in message
        assert "42161 (arbitrum)" in message

    def test_unknown_unnamed_chain_shows_plain_id(self):
        with pytest.raises(UnsupportedChainError, match=r"chain 999999;"):
            morpho_blue_address(999999)


class TestMorphoReaderRequireMarket:
    def test_returns_params_and_state_for_existing_market(self):
        reader, ctx = _make_reader(MorphoReader)
        params_raw = encode(
            ["address", "address", "address", "address", "uint256"],
            [TOKEN_A, TOKEN_B, ORACLE, IRM, 860000000000000000],
        )
        market_raw = encode(
            ["uint128", "uint128", "uint128", "uint128", "uint128", "uint128"],
            [1000, 2000, 3000, 4000, 1700000000, 500],
        )
        ctx.call.side_effect = [params_raw, market_raw]

        params, market = reader.read_existing_market(ctx, MARKET_ID)

        assert params.irm == IRM
        assert market.last_update == 1700000000

    def test_never_created_market_raises_not_found(self):
        reader, ctx = _make_reader(MorphoReader)
        ctx.chain_id = 42161
        # Unknown ID: Morpho returns zeroed params and state (lastUpdate == 0).
        params_raw = encode(
            ["address", "address", "address", "address", "uint256"],
            ["0x" + "00" * 20] * 4 + [0],
        )
        market_raw = encode(
            ["uint128", "uint128", "uint128", "uint128", "uint128", "uint128"],
            [0, 0, 0, 0, 0, 0],
        )
        ctx.call.side_effect = [params_raw, market_raw]

        with pytest.raises(MorphoMarketNotFoundError) as exc_info:
            reader.read_existing_market(ctx, MARKET_ID)

        message = str(exc_info.value)
        assert MARKET_ID in message
        assert "chain 42161" in message
        assert CONTRACT_ADDR in message


class TestMorphoReaderRates:
    def test_one_unit_of_supply_can_be_fully_utilized(self):
        """Utilization is borrow / supply down to one raw unit of supply."""
        reader, ctx = _make_reader(MorphoReader)
        market = MorphoMarket(
            total_supply_assets=Amount(1),
            total_supply_shares=1,
            total_borrow_assets=Amount(1),
            total_borrow_shares=1,
            last_update=1700000000,
            fee=10**17,
        )
        params = MorphoMarketParams(
            loan_token=TOKEN_A,
            collateral_token=TOKEN_B,
            oracle=ORACLE,
            irm=IRM,
            lltv=860000000000000000,
        )
        ctx.call.return_value = encode(["uint256"], [10**9])

        result = reader.read_rates_from(ctx, market, params)

        assert result.utilization == 1.0
        assert result.borrow_apy > 0
        assert result.supply_apy == pytest.approx(result.borrow_apy * 0.9)

    def test_zero_irm_market_has_zero_rates_without_calling_irm(self):
        """Morpho skips the IRM for irm == address(0) (MetaMorpho idle markets)."""
        reader, ctx = _make_reader(MorphoReader)
        market = MorphoMarket(
            total_supply_assets=Amount(1_000_000),
            total_supply_shares=1_000_000,
            total_borrow_assets=Amount(0),
            total_borrow_shares=0,
            last_update=1700000000,
            fee=0,
        )
        params = MorphoMarketParams(
            loan_token=TOKEN_A,
            collateral_token=Web3.to_checksum_address("0x" + "00" * 20),
            oracle=Web3.to_checksum_address("0x" + "00" * 20),
            irm=Web3.to_checksum_address("0x" + "00" * 20),
            lltv=0,
        )

        result = reader.read_rates_from(ctx, market, params)

        assert result == MorphoMarketRates(
            rate_per_second_wad=0, utilization=0.0, borrow_apy=0.0, supply_apy=0.0
        )
        ctx.call.assert_not_called()

    def test_rates_computes_apy_and_utilization(self):
        reader, ctx = _make_reader(MorphoReader)
        # market(): 90% utilization, 0 protocol fee
        market_raw = encode(
            ["uint128", "uint128", "uint128", "uint128", "uint128", "uint128"],
            [1_000_000, 1_000_000, 900_000, 900_000, 1700000000, 0],
        )
        params_raw = encode(
            ["address", "address", "address", "address", "uint256"],
            [TOKEN_A, TOKEN_B, ORACLE, IRM, 860000000000000000],
        )
        # IRM rate = 1e9 wei/sec → ~3.27% borrow APY
        # (1e9 / 1e18) * 31_536_000 = 0.031536 → exp(...)-1 ≈ 0.03204
        rate_raw = encode(["uint256"], [10**9])
        ctx.call.side_effect = [market_raw, params_raw, rate_raw]

        result = reader.read_rates(ctx, MARKET_ID)

        assert isinstance(result, MorphoMarketRates)
        assert result.rate_per_second_wad == 10**9
        assert result.utilization == 0.9
        assert abs(result.borrow_apy - 0.032063) < 1e-4
        # supply_apy = borrow_apy * util * (1 - fee) = borrow_apy * 0.9
        assert abs(result.supply_apy - result.borrow_apy * 0.9) < 1e-9

    def test_rates_handles_empty_market(self):
        reader, ctx = _make_reader(MorphoReader)
        market_raw = encode(
            ["uint128", "uint128", "uint128", "uint128", "uint128", "uint128"],
            [0, 0, 0, 0, 0, 0],
        )
        params_raw = encode(
            ["address", "address", "address", "address", "uint256"],
            [TOKEN_A, TOKEN_B, ORACLE, IRM, 860000000000000000],
        )
        rate_raw = encode(["uint256"], [0])
        ctx.call.side_effect = [market_raw, params_raw, rate_raw]

        result = reader.read_rates(ctx, MARKET_ID)

        assert result.utilization == 0.0
        assert result.borrow_apy == 0.0
        assert result.supply_apy == 0.0

    def test_rates_applies_protocol_fee_to_supply_apy(self):
        reader, ctx = _make_reader(MorphoReader)
        # 10% protocol fee — supply APY should be reduced by 10%
        fee_wad = 10**17  # 0.1 * 1e18
        market_raw = encode(
            ["uint128", "uint128", "uint128", "uint128", "uint128", "uint128"],
            [1_000_000, 1_000_000, 1_000_000, 1_000_000, 1700000000, fee_wad],
        )
        params_raw = encode(
            ["address", "address", "address", "address", "uint256"],
            [TOKEN_A, TOKEN_B, ORACLE, IRM, 860000000000000000],
        )
        rate_raw = encode(["uint256"], [10**9])
        ctx.call.side_effect = [market_raw, params_raw, rate_raw]

        result = reader.read_rates(ctx, MARKET_ID)

        # supply_apy = borrow_apy * util(=1.0) * 0.9
        assert abs(result.supply_apy - result.borrow_apy * 0.9) < 1e-12


# ── Compound V3 ────────────────────────────────────────────────────────


class TestCompoundV3Reader:
    def test_balance_of(self):
        reader, ctx = _make_reader(CompoundV3Reader)
        raw = encode(["uint256"], [42_000])
        ctx.call.return_value = raw

        result = reader.balance_of(USER_ADDR).call(ctx)

        assert result == Amount(42_000)

    def test_borrow_balance_of(self):
        reader, ctx = _make_reader(CompoundV3Reader)
        raw = encode(["uint256"], [7_500])
        ctx.call.return_value = raw

        result = reader.borrow_balance_of(USER_ADDR).call(ctx)

        assert result == Amount(7_500)

    def test_collateral_balance_of(self):
        reader, ctx = _make_reader(CompoundV3Reader)
        ctx.call.return_value = encode(["uint128"], [9_000])

        result = reader.collateral_balance_of(USER_ADDR, USER_ADDR).call(ctx)

        assert result == Amount(9_000)

    def test_fuse_names_its_comet(self):
        reader, ctx = _make_reader(CompoundV3FuseReader)
        ctx.call.return_value = encode(["address"], [USER_ADDR])

        assert reader.comet().call(ctx) == USER_ADDR


# ── Uniswap V3 ────────────────────────────────────────────────────────


class TestUniswapV3Reader:
    def test_positions_decodes_all_fields(self):
        reader, ctx = _make_reader(UniswapV3Reader)
        raw = encode(
            [
                "uint96",
                "address",
                "address",
                "address",
                "uint24",
                "int24",
                "int24",
                "uint128",
                "uint256",
                "uint256",
                "uint128",
                "uint128",
            ],
            [
                1,
                USER_ADDR,
                TOKEN_A,
                TOKEN_B,
                3000,
                -887220,
                887220,
                500_000,
                100,
                200,
                50,
                60,
            ],
        )
        ctx.call.return_value = raw

        result = reader.positions(42).call(ctx)

        assert isinstance(result, UniswapV3Position)
        assert result.nonce == 1
        assert result.operator == USER_ADDR
        assert result.token0 == TOKEN_A
        assert result.token1 == TOKEN_B
        assert result.fee == 3000
        assert result.tick_lower == -887220
        assert result.tick_upper == 887220
        assert result.liquidity == 500_000
        assert result.fee_growth_inside0_last_x128 == 100
        assert result.fee_growth_inside1_last_x128 == 200
        assert result.tokens_owed0 == 50
        assert result.tokens_owed1 == 60


# ── Ramses V2 ──────────────────────────────────────────────────────────


class TestRamsesV2Reader:
    def test_positions_decodes_all_fields(self):
        reader, ctx = _make_reader(RamsesV2Reader)
        raw = encode(
            [
                "uint96",
                "address",
                "address",
                "address",
                "uint24",
                "int24",
                "int24",
                "uint128",
                "uint256",
                "uint256",
                "uint128",
                "uint128",
            ],
            [
                0,
                USER_ADDR,
                TOKEN_A,
                TOKEN_B,
                500,
                -100,
                100,
                1_000_000,
                300,
                400,
                10,
                20,
            ],
        )
        ctx.call.return_value = raw

        result = reader.positions(99).call(ctx)

        assert isinstance(result, RamsesV2Position)
        assert result.nonce == 0
        assert result.operator == USER_ADDR
        assert result.token0 == TOKEN_A
        assert result.token1 == TOKEN_B
        assert result.fee == 500
        assert result.tick_lower == -100
        assert result.tick_upper == 100
        assert result.liquidity == 1_000_000
        assert result.fee_growth_inside0_last_x128 == 300
        assert result.fee_growth_inside1_last_x128 == 400
        assert result.tokens_owed0 == 10
        assert result.tokens_owed1 == 20
