"""A lending market that answers nonsense is an unreadable market: it neither
ends `fetch_vault_data` nor passes for a healthy position.

The chain is the golden vault of ``test_vault_info_fetched_golden`` plus a
Compound V3 and an Euler V2 market that the vault borrows on.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from math import floor

import pytest
from _fake_rpc import FakeRpc
from eth_abi import encode
from eth_utils import (
    function_signature_to_4byte_selector,
    keccak,
    to_checksum_address,
)
from hypothesis import example, given, settings
from hypothesis import strategies as st
from test_vault_info_fetched_golden import (
    BLOCK,
    CHAIN,
    STORAGE,
    TIMESTAMP,
    VAULT,
    Answer,
    _addr,
    _address,
    _word,
)

from ipor_fusion import (
    IporFusionMarkets,
    NullCache,
    Web3Context,
    fetch_vault_data,
)
from ipor_fusion.errors import ContractRevertError
from ipor_fusion.fuses.euler_v2 import euler_substrate
from ipor_fusion.readers.compound_v3 import CompoundV3Reader
from ipor_fusion.readers.euler_v2 import (
    EULER_USD_UNIT_OF_ACCOUNT,
    EulerV2VaultReader,
)
from ipor_fusion.readers.lending_health import VaultLendingHealth
from ipor_fusion.types import ChainId, MarketId
from ipor_fusion.validation import validate_vault_state

_BALANCE_FUSES_SLOT = 0x150144DD6AF711BAC4392499881EC6649090601BD196A5ECE5174C1400B1F700

COMET_FUSE = _addr("ba03")
COMET = _addr("c0e7")
COMET_BASE_FEED = _addr("fee0")
COMET_FEED = _addr("fee1")
COMET_ASSET = _addr("c011")
EULER_FUSE = _addr("ba11")
EULER_BORROW = _addr("e0b0")
EULER_COLLATERAL = _addr("e0c0")
WAD = 10**18


@dataclass(frozen=True)
class Positions:
    """The vault's two positions: $30,000 of collateral against $20,000 of
    USDC on Compound, $29,100 of borrowing power against $20,000 on Euler."""

    base_scale: int = 10**6
    asset_scale: int = WAD
    collateral_balance: int = 10 * WAD
    base_price: int = 10**8
    collateral_price: int = 3_000 * 10**8
    compound_debt: int = 20_000 * 10**6
    euler_collaterals: int = 1
    euler_values: tuple[int, ...] = (29_100 * WAD,)
    euler_ltv: int = 9700


def _selector(signature: str) -> bytes:
    return function_signature_to_4byte_selector(signature)


def _uint(value: int) -> bytes:
    return encode(["uint256"], [value])


def _comet_answers(at: Positions) -> dict[tuple[str, str], Answer]:
    return {
        (COMET_FUSE, "COMET()"): _address(COMET),
        (COMET, "borrowBalanceOf(address)"): _uint(at.compound_debt),
        (COMET, "numAssets()"): _uint(1),
        (COMET, "baseScale()"): _uint(at.base_scale),
        (COMET, "baseTokenPriceFeed()"): _address(COMET_BASE_FEED),
        (COMET, "getAssetInfo(uint8)"): encode(
            ["(uint8,address,address,uint64,uint64,uint64,uint64,uint128)"],
            [(0, COMET_ASSET, COMET_FEED, at.asset_scale, 0, 9 * 10**17, 0, 0)],
        ),
        (COMET, "collateralBalanceOf(address,address)"): _uint(at.collateral_balance),
        (COMET, "getPrice(address)"): lambda args: _uint(
            at.base_price
            if args.endswith(bytes.fromhex(COMET_BASE_FEED[2:]))
            else at.collateral_price
        ),
    }


def _euler_answers(at: Positions) -> dict[tuple[str, str], Answer]:
    return {
        (EULER_BORROW, "debtOf(address)"): _uint(20_000 * 10**6),
        (EULER_BORROW, "accountLiquidityFull(address,bool)"): encode(
            ["address[]", "uint256[]", "uint256"],
            [
                [EULER_COLLATERAL] * at.euler_collaterals,
                list(at.euler_values),
                20_000 * WAD,
            ],
        ),
        (EULER_BORROW, "unitOfAccount()"): _address(EULER_USD_UNIT_OF_ACCOUNT),
        (EULER_BORROW, "LTVLiquidation(address)"): _uint(at.euler_ltv),
    }


def _fetch(at: Positions):
    markets = [IporFusionMarkets.COMPOUND_V3_USDC, IporFusionMarkets.EULER_V2]
    substrates = {
        IporFusionMarkets.COMPOUND_V3_USDC: [_word(COMET_ASSET)],
        IporFusionMarkets.EULER_V2: [
            euler_substrate(
                euler_vault=vault,
                is_collateral=not can_borrow,
                can_borrow=can_borrow,
                sub_account=1,
            )
            for vault, can_borrow in ((EULER_COLLATERAL, False), (EULER_BORROW, True))
        ],
    }
    answers: dict[tuple[str, bytes], Answer] = {
        (to, _selector(signature)): answer
        for (to, signature), answer in {
            **CHAIN,
            (VAULT, "getActiveMarketsInBalanceFuses()"): encode(
                ["uint256[]"], [markets]
            ),
            (VAULT, "getMarketSubstrates(uint256)"): lambda args: encode(
                ["bytes32[]"],
                [substrates.get(MarketId(int.from_bytes(args)), [])],
            ),
            **_comet_answers(at),
            **_euler_answers(at),
        }.items()
    }
    storage = {(str(a), slot): value for (a, slot), value in STORAGE.items()}
    for market, fuse in zip(markets, (COMET_FUSE, EULER_FUSE), strict=True):
        slot = keccak(encode(["uint256", "uint256"], [market, _BALANCE_FUSES_SLOT]))
        storage[(VAULT, int.from_bytes(slot))] = _word(fuse)

    def handler(to: str, data: bytes) -> bytes:
        answer = answers.get((to, data[:4]))
        if answer is None:
            raise ContractRevertError("not implemented")
        return answer(data[4:]) if callable(answer) else answer

    rpc = FakeRpc(
        chain_id=1,
        block=BLOCK,
        timestamp=TIMESTAMP,
        handler=handler,
        storage=storage,
    )
    ctx = Web3Context(rpc, chain_id=ChainId(1), cache=NullCache())
    return fetch_vault_data(ctx, VAULT, metadata=False)


def _lending(at: Positions) -> VaultLendingHealth:
    lending = _fetch(at).lending_health
    assert lending is not None
    return lending


def _health(lending: VaultLendingHealth) -> dict[str, float | None]:
    return {m.protocol: m.health_factor for m in lending.markets}


def test_ordinary_answers_give_both_positions() -> None:
    lending = _lending(Positions())

    assert lending.unreadable == []
    assert _health(lending) == {"compound_v3": 1.35, "euler_v2": 1.455}


@pytest.mark.parametrize(
    ("at", "protocol", "other"),
    [
        (Positions(base_scale=0), "compound_v3", "euler_v2"),
        (Positions(asset_scale=0), "compound_v3", "euler_v2"),
        (Positions(base_price=0), "compound_v3", "euler_v2"),
        (Positions(collateral_price=0), "compound_v3", "euler_v2"),
        (Positions(euler_collaterals=2), "euler_v2", "compound_v3"),
        (Positions(euler_values=(29_100 * WAD, WAD)), "euler_v2", "compound_v3"),
    ],
    ids=[
        "base_scale_0",
        "asset_scale_0",
        "base_price_0",
        "collateral_price_0",
        "fewer_values",
        "more_values",
    ],
)
def test_malformed_answer_makes_only_its_market_unreadable(
    at: Positions, protocol: str, other: str
) -> None:
    data = _fetch(at)
    lending = data.lending_health

    assert lending is not None
    assert [m.protocol for m in lending.unreadable] == [protocol]
    assert "DecodingError" in lending.unreadable[0].reason
    assert [m.protocol for m in lending.markets] == [other]
    (finding,) = [
        f
        for f in validate_vault_state(data).findings
        if f.check == "lending_health" and "health unknown" in f.message
    ]
    assert finding.severity == "warning"
    assert protocol in finding.message


def test_debt_that_rounds_to_zero_at_a_nonzero_price_is_dust() -> None:
    """The Comet rounds it the same way: no position, and nothing unreadable."""
    lending = _lending(Positions(compound_debt=1, base_price=1))

    assert lending.unreadable == []
    assert sorted(_health(lending)) == ["euler_v2"]


def test_unheld_collateral_with_scale_0_is_not_valued() -> None:
    """Its scale is never used, as before: only held collateral is priced."""
    lending = _lending(Positions(asset_scale=0, collateral_balance=0))

    assert lending.unreadable == []
    assert sorted(_health(lending)) == ["compound_v3", "euler_v2"]


def test_euler_collateral_with_ltv_0_is_read() -> None:
    """A collateral whose LTV was ramped down to 0 is a configured state: the
    vault values it at 0 (`LiquidityUtils.getCollateralValue`)."""
    lending = _lending(Positions(euler_values=(0,), euler_ltv=0))

    assert lending.unreadable == []
    assert _health(lending)["euler_v2"] == 0.0


_AMOUNT = st.integers(0, 2**128 - 1)
# The Comet reverts on a price of 0.
_PRICE = st.integers(1, 2**128 - 1)
_UINT64_SCALE = st.integers(1, 2**64 - 1)


@settings(max_examples=200, derandomize=True, deadline=None, database=None)
@given(
    base_scale=st.integers(1, 2**256 - 1),
    debt=_AMOUNT,
    base_price=_PRICE,
    held=st.lists(
        st.tuples(_AMOUNT, _PRICE, _UINT64_SCALE, st.integers(0, WAD)), max_size=3
    ),
)
# The smallest scales that are not malformed.
@example(base_scale=1, debt=1, base_price=1, held=[(1, 1, 1, WAD)])
def test_comet_values_of_ordinary_answers_are_the_exact_floors(
    base_scale: int,
    debt: int,
    base_price: int,
    held: list[tuple[int, int, int, int]],
) -> None:
    """With nonzero scales, the values are the Comet's: each amount times its
    price over its scale, rounded down."""
    feeds = [_addr(f"fee{i + 1}") for i in range(len(held))]
    assets = [_addr(f"c0{i + 1}") for i in range(len(held))]
    prices = {COMET_BASE_FEED: base_price}
    prices.update({feed: h[1] for feed, h in zip(feeds, held, strict=True)})

    def index(args: bytes) -> int:
        return int.from_bytes(args[-32:])

    def arg_address(args: bytes) -> str:
        return to_checksum_address(args[-20:])

    answers: dict[bytes, Answer] = {
        _selector("numAssets()"): _uint(len(held)),
        _selector("baseScale()"): _uint(base_scale),
        _selector("baseTokenPriceFeed()"): _address(COMET_BASE_FEED),
        _selector("borrowBalanceOf(address)"): _uint(debt),
        _selector("getAssetInfo(uint8)"): lambda args: encode(
            ["(uint8,address,address,uint64,uint64,uint64,uint64,uint128)"],
            [
                (
                    index(args),
                    assets[index(args)],
                    feeds[index(args)],
                    held[index(args)][2],
                    0,
                    held[index(args)][3],
                    0,
                    0,
                )
            ],
        ),
        _selector("collateralBalanceOf(address,address)"): lambda args: _uint(
            held[assets.index(arg_address(args))][0]
        ),
        _selector("getPrice(address)"): lambda args: _uint(prices[arg_address(args)]),
    }

    def handler(to: str, data: bytes) -> bytes:
        answer = answers.get(data[:4])
        if answer is None:
            raise ContractRevertError("not implemented")
        return answer(data[4:]) if callable(answer) else answer

    rpc = FakeRpc(
        chain_id=1, block=BLOCK, timestamp=TIMESTAMP, handler=handler, storage={}
    )
    ctx = Web3Context(rpc, chain_id=ChainId(1), cache=NullCache())

    account = CompoundV3Reader(COMET).read_account_value(ctx, VAULT)

    values = [
        (floor(Fraction(balance * price, scale)), factor)
        for balance, price, scale, factor in held
        if balance > 0
    ]
    assert account.collateral == sum(value for value, _ in values)
    assert account.liquidation_limit == sum(
        floor(Fraction(value * factor, WAD)) for value, factor in values
    )
    assert account.debt == floor(Fraction(debt * base_price, base_scale))


@pytest.mark.parametrize("count", [0, 1, 2, 10])
def test_euler_liquidity_of_equal_lengths_is_decoded_as_answered(count: int) -> None:
    collaterals = [to_checksum_address(_addr(f"e0c{i}")) for i in range(count)]
    values = [i * WAD for i in range(count)]
    raw = encode(
        ["address[]", "uint256[]", "uint256"], [collaterals, values, 2**256 - 1]
    )

    liquidity = EulerV2VaultReader(EULER_BORROW).account_liquidity_full(VAULT)
    decoded = liquidity.decode(raw)

    assert decoded.collaterals == collaterals
    assert decoded.risk_adjusted_collateral_values == values
    assert decoded.liability_value == 2**256 - 1
