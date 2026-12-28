from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from eth_abi import encode
from eth_utils import function_signature_to_4byte_selector, to_checksum_address

from ipor_fusion.core.plasma_vault import BalanceFuse
from ipor_fusion.market_ids import IporFusionMarkets
from ipor_fusion.readers import unpriceable
from ipor_fusion.readers.unpriceable import (
    MiddlewarePricedToken,
    fetch_unpriceable_priced_tokens,
)
from ipor_fusion.validation import _unpriceable_token_findings


def _addr(byte: int) -> str:
    return to_checksum_address("0x" + f"{byte:02x}" * 20)


ORACLE = _addr(0x0A)
UNDERLYING = _addr(0x01)
PRICED = _addr(0x02)
UNPRICED = _addr(0x03)
BROKEN_FEED = _addr(0x04)
FEED = _addr(0x05)
VAULT = _addr(0x10)
SILO_CONFIG = _addr(0x11)
SILO_0 = _addr(0x12)
SILO_1 = _addr(0x13)
AAVE_FUSE = _addr(0x14)
POOL = _addr(0x15)
ZERO = _addr(0x00)


def _sel(signature: str) -> bytes:
    return function_signature_to_4byte_selector(signature)


def _plain(address: str) -> bytes:
    return bytes(12) + bytes.fromhex(address[2:])


def _high(address: str, flags: bytes = b"\x01\x00") -> bytes:
    return bytes.fromhex(address[2:]) + flags + bytes(10)


# EulerFuseLib.swapPoolSubstrateToBytes32 with flag bytes set (ignored): pool,
# collateral and borrow bytes, sub-account, kind byte (bit 64).
_POOL_ENTRY = bytes.fromhex(POOL[2:]) + b"\x01\x01\x00\x01" + bytes(8)


class _FakeMulticall:
    """Answers each Call by (to, calldata); an unknown call reverts."""

    answers: dict[tuple[str, bytes], object] = {}

    def __init__(self, ctx):
        pass

    def try_aggregate(self, calls):
        return [self.answers.get((call.to, bytes(call.data))) for call in calls]

    def batch(self):
        return self

    def try_add(self, call):
        return SimpleNamespace(value=self.answers.get((call.to, bytes(call.data))))

    def run(self):
        pass


def _oracle_answers(sources: dict[str, str], priced: set[str]):
    answers: dict[tuple[str, bytes], object] = {}
    for token, source in sources.items():
        arg = encode(["address"], [token])
        answers[(ORACLE, _sel("getSourceOfAssetPrice(address)") + arg)] = source
        if token in priced:
            answers[(ORACLE, _sel("getAssetPrice(address)") + arg)] = object()
    return answers


@pytest.fixture
def chain(monkeypatch):
    _FakeMulticall.answers = {}
    monkeypatch.setattr(unpriceable, "Multicall3", _FakeMulticall)
    ctx = MagicMock()
    ctx.web3.eth.get_code.return_value = b"\x60\x80"
    return SimpleNamespace(ctx=ctx, answers=_FakeMulticall.answers)


def _fetch(chain, substrates, balance_fuses=(), morpho_positions=None):
    return _check(chain, substrates, balance_fuses, morpho_positions).tokens


def _check(chain, substrates, balance_fuses=(), morpho_positions=None):
    return fetch_unpriceable_priced_tokens(
        chain.ctx,
        price_oracle=ORACLE,
        underlying=UNDERLYING,
        balance_fuses=list(balance_fuses),
        market_substrates=substrates,
        morpho_positions=morpho_positions,
    )


class TestFetch:
    def test_erc20_flags_only_reverting_non_underlying(self, chain):
        chain.answers.update(
            _oracle_answers(
                {PRICED: ZERO, UNPRICED: ZERO, UNDERLYING: ZERO}, priced={PRICED}
            )
        )
        flagged = _fetch(
            chain,
            {
                IporFusionMarkets.ERC20_VAULT_BALANCE: [
                    _plain(UNDERLYING),
                    _plain(PRICED),
                    _plain(UNPRICED),
                    bytes(32),
                ]
            },
        )
        assert flagged == [
            MiddlewarePricedToken(
                IporFusionMarkets.ERC20_VAULT_BALANCE,
                UNPRICED,
                "granted ERC20 substrate",
                zero_balance_reverts=True,
            )
        ]

    def test_registry_priced_token_with_zero_source_is_not_flagged(self, chain):
        chain.answers.update(_oracle_answers({PRICED: ZERO}, priced={PRICED}))
        substrates = {IporFusionMarkets.DOLOMITE: [_high(PRICED)]}
        assert _fetch(chain, substrates) == []

    def test_configured_source_that_reverts_is_flagged_with_it(self, chain):
        chain.answers.update(_oracle_answers({UNPRICED: BROKEN_FEED}, priced=set()))
        (flagged,) = _fetch(chain, {IporFusionMarkets.DOLOMITE: [_high(UNPRICED)]})
        assert flagged.price_source == BROKEN_FEED
        assert not flagged.zero_balance_reverts

    def test_hyperlend_assets_flagged_without_position_read(self, chain):
        chain.answers.update(
            _oracle_answers({PRICED: ZERO, UNPRICED: ZERO}, priced={PRICED})
        )
        max_ltv = (1 << 248) | 8 * 10**17
        flagged = _fetch(
            chain,
            {
                IporFusionMarkets.HYPERLEND: [
                    _plain(PRICED),
                    _plain(UNPRICED),
                    max_ltv.to_bytes(32, "big"),
                    bytes(32),
                ]
            },
        )
        assert flagged == [
            MiddlewarePricedToken(
                IporFusionMarkets.HYPERLEND,
                UNPRICED,
                "granted Hyperlend asset substrate",
                zero_balance_reverts=False,
                position_open=None,
            )
        ]

    def test_hyperlend_max_ltv_and_malformed_words_name_no_token(self, chain):
        dirty_max_ltv = (1 << 248) | (1 << 100) | 1
        dirty_asset = 1 << 200
        flagged = _fetch(
            chain,
            {
                IporFusionMarkets.HYPERLEND: [
                    ((1 << 248) | 5).to_bytes(32, "big"),
                    dirty_max_ltv.to_bytes(32, "big"),
                    dirty_asset.to_bytes(32, "big"),
                    bytes(32),
                ]
            },
        )
        assert flagged == []

    def test_dirty_dolomite_word_is_still_priced(self, chain):
        # canBorrow byte 3 and a set low bit: noncanonical, yet the balance
        # fuse reads the asset from the top 20 bytes.
        word = _high(UNPRICED, flags=b"\x01\x03")[:-1] + b"\x01"
        flagged = _fetch(chain, {IporFusionMarkets.DOLOMITE: [word]})
        assert [t.token for t in flagged] == [UNPRICED]

    @pytest.mark.parametrize(
        ("market_id", "address", "expected_via"),
        [
            (IporFusionMarkets.ERC4626_0001, VAULT, "ERC4626 vault"),
            (IporFusionMarkets.SILO_V2, SILO_CONFIG, "Silo Config"),
        ],
    )
    def test_dirty_vault_word_is_still_priced(
        self, chain, market_id, address, expected_via
    ):
        chain.answers[(VAULT, _sel("asset()"))] = UNPRICED
        chain.answers[(SILO_CONFIG, _sel("getSilos()"))] = [SILO_0, ZERO]
        chain.answers[(SILO_0, _sel("asset()"))] = UNPRICED
        dirty = b"\xff" * 12 + _plain(address)[12:]
        (flagged,) = _fetch(chain, {market_id: [dirty]})
        assert flagged.token == UNPRICED
        assert expected_via in flagged.via

    def test_dirty_aave_v3_word_is_still_priced(self, chain):
        dirty = b"\xff" * 12 + _plain(UNPRICED)[12:]
        flagged = _fetch(
            chain,
            {IporFusionMarkets.AAVE_V3: [dirty]},
            balance_fuses=[BalanceFuse(IporFusionMarkets.AAVE_V3, AAVE_FUSE)],
        )
        assert [t.token for t in flagged] == [UNPRICED]

    def test_unreadable_source_reads_as_none(self, chain):
        (flagged,) = _fetch(chain, {IporFusionMarkets.DOLOMITE: [_high(UNPRICED)]})
        assert flagged.price_source is None

    def test_vault_and_silo_assets(self, chain):
        chain.answers[(VAULT, _sel("asset()"))] = UNPRICED
        chain.answers[(SILO_CONFIG, _sel("getSilos()"))] = [SILO_0, ZERO]
        chain.answers[(SILO_0, _sel("asset()"))] = UNPRICED
        chain.answers.update(_oracle_answers({UNPRICED: FEED}, priced=set()))
        flagged = _fetch(
            chain,
            {
                IporFusionMarkets.EULER_V2: [_high(VAULT)],
                IporFusionMarkets.ERC4626_0001: [_plain(VAULT)],
                IporFusionMarkets.SILO_V2: [_plain(SILO_CONFIG)],
            },
        )
        assert [(f.market_id, f.via) for f in flagged] == [
            (IporFusionMarkets.EULER_V2, f"asset() of granted Euler vault {VAULT}"),
            (
                IporFusionMarkets.SILO_V2,
                f"asset() of silo {SILO_0} of granted Silo Config {SILO_CONFIG}",
            ),
            (
                IporFusionMarkets.ERC4626_0001,
                f"asset() of granted ERC4626 vault {VAULT}",
            ),
        ]

    def test_euler_swap_pool_assets_are_checked_once(self, chain):
        chain.answers[(VAULT, _sel("asset()"))] = UNPRICED
        chain.answers[(POOL, _sel("getAssets()"))] = [UNPRICED, PRICED]
        chain.answers.update(
            _oracle_answers({UNPRICED: FEED, PRICED: ZERO}, priced={PRICED})
        )
        check = _check(
            chain,
            {IporFusionMarkets.EULER_V2: [_high(VAULT), _POOL_ENTRY, bytes(32)]},
        )
        # the pool's UNPRICED is the vault's asset already: one finding
        assert [f.via for f in check.tokens] == [
            f"asset() of granted Euler vault {VAULT}"
        ]
        assert check.unread == []
        # a pool that answers needs no code check
        chain.ctx.web3.eth.get_code.assert_not_called()

    def test_euler_swap_pool_whose_supply_rows_were_dropped_is_still_checked(
        self, chain
    ):
        # a later grant dropped the pool's supply rows but kept an eVault row
        # on its sub-account (VAULT, sub-account 0), so the balance fuse still
        # prices both pool assets while the pool is live
        chain.answers[(VAULT, _sel("asset()"))] = PRICED
        chain.answers[(POOL, _sel("getAssets()"))] = [PRICED, UNPRICED]
        chain.answers.update(
            _oracle_answers({UNPRICED: FEED, PRICED: ZERO}, priced={PRICED})
        )
        (flagged,) = _fetch(
            chain, {IporFusionMarkets.EULER_V2: [_high(VAULT), _POOL_ENTRY]}
        )
        assert flagged.token == UNPRICED
        assert flagged.via == f"getAssets() of granted EulerSwap pool {POOL}"
        assert not flagged.zero_balance_reverts

    def test_euler_swap_pool_whose_assets_fail_is_unread(self, chain):
        check = _check(chain, {IporFusionMarkets.EULER_V2: [_POOL_ENTRY]})
        assert check.tokens == []
        assert check.unread == [f"getAssets() of granted EulerSwap pool {POOL}"]

    def test_euler_swap_pool_without_code_is_not_priced(self, chain):
        chain.ctx.web3.eth.get_code.return_value = b""
        check = _check(chain, {IporFusionMarkets.EULER_V2: [_POOL_ENTRY]})
        assert check == unpriceable.UnpriceableCheck(tokens=[], unread=[])

    def test_get_silos_decodes_both_silos(self, chain):
        call = unpriceable._silos_call(SILO_CONFIG)
        raw = encode(["address", "address"], [SILO_0, SILO_1])
        assert call.decode(raw) == [SILO_0, SILO_1]

    def test_unreadable_vault_asset_and_silos_are_named_unread(self, chain):
        substrates = {
            IporFusionMarkets.EULER_V2: [_high(VAULT)],
            IporFusionMarkets.SILO_V2: [_plain(SILO_CONFIG)],
        }
        check = _check(chain, substrates)
        assert check.tokens == []
        assert check.unread == [
            f"getSilos() of granted Silo Config {SILO_CONFIG}",
            f"asset() of granted Euler vault {VAULT}",
        ]

    def test_morpho_loan_and_collateral(self, chain):
        chain.answers.update(
            _oracle_answers({PRICED: ZERO, UNPRICED: ZERO}, priced={PRICED})
        )
        supplied = SimpleNamespace(
            market_id="ab" * 32,
            loan_token=PRICED,
            collateral_token=UNPRICED,
            collateral=0,
            supply_assets=10,
            borrow_assets=0,
        )
        collateralized = SimpleNamespace(
            market_id="ef" * 32,
            loan_token=PRICED,
            collateral_token=UNPRICED,
            collateral=1,
            supply_assets=0,
            borrow_assets=0,
        )
        idle = SimpleNamespace(
            market_id="cd" * 32,
            loan_token=PRICED,
            collateral_token=ZERO,
            collateral=0,
            supply_assets=0,
            borrow_assets=0,
        )
        flagged = _fetch(
            chain,
            {},
            morpho_positions={
                IporFusionMarkets.MORPHO: [supplied, collateralized, idle]
            },
        )
        assert [(f.via, f.position_open) for f in flagged] == [
            (f"collateral token of Morpho market {'ab' * 32}", False),
            (f"collateral token of Morpho market {'ef' * 32}", True),
        ]
        assert all(f.token == UNPRICED for f in flagged)
        assert all(f.morpho_collateral for f in flagged)
        assert not any(f.zero_balance_reverts for f in flagged)

    @pytest.mark.parametrize(
        ("supply", "borrow", "position_open"),
        [(0, 5, True), (7, 5, True), (5, 5, None), (0, 0, False)],
    )
    def test_morpho_loan_leg_follows_the_net_amount(
        self, chain, supply, borrow, position_open
    ):
        chain.answers.update(_oracle_answers({UNPRICED: ZERO}, priced=set()))
        position = SimpleNamespace(
            market_id="ab" * 32,
            loan_token=UNPRICED,
            collateral_token=ZERO,
            collateral=0,
            supply_assets=supply,
            borrow_assets=borrow,
        )
        (flagged,) = _fetch(
            chain, {}, morpho_positions={IporFusionMarkets.MORPHO: [position]}
        )
        assert flagged.position_open is position_open
        assert not flagged.morpho_collateral

    @pytest.mark.parametrize(
        ("code", "flagged"),
        [
            (b"\x60\x80", True),
            (b"\x60\x80\x63" + _sel("getPriceOracle()"), False),
            (b"", False),
        ],
    )
    def test_aave_v3_only_the_middleware_variant(self, chain, code, flagged):
        chain.ctx.web3.eth.get_code.return_value = code
        chain.answers.update(_oracle_answers({UNPRICED: ZERO}, priced=set()))
        market = IporFusionMarkets.AAVE_V3
        result = _fetch(
            chain,
            {market: [_plain(UNPRICED)]},
            balance_fuses=[
                BalanceFuse(market_id=market, fuse=AAVE_FUSE),
                BalanceFuse(market_id=IporFusionMarkets.MORPHO, fuse=AAVE_FUSE),
            ],
        )
        assert bool(result) is flagged

    def test_nothing_priced_reads_nothing(self, chain):
        assert _fetch(chain, {IporFusionMarkets.MORPHO: [bytes(32)]}) == []

    def test_same_token_flagged_once_per_market(self, chain):
        chain.answers.update(_oracle_answers({UNPRICED: ZERO}, priced=set()))
        flagged = _fetch(
            chain,
            {
                IporFusionMarkets.ERC20_VAULT_BALANCE: [_plain(UNPRICED)] * 2,
                IporFusionMarkets.DOLOMITE: [_high(UNPRICED)],
            },
        )
        assert [f.market_id for f in flagged] == [
            IporFusionMarkets.ERC20_VAULT_BALANCE,
            IporFusionMarkets.DOLOMITE,
        ]


def _token(**overrides) -> MiddlewarePricedToken:
    fields = {
        "market_id": IporFusionMarkets.MORPHO,
        "token": UNPRICED,
        "via": f"collateral token of Morpho market {'ab' * 32}",
        "zero_balance_reverts": False,
        "position_open": False,
        "morpho_collateral": True,
    } | overrides
    return MiddlewarePricedToken(**fields)


def _findings(*tokens: MiddlewarePricedToken) -> tuple[list[str], list[str]]:
    data = SimpleNamespace(unpriceable_priced_tokens=list(tokens))
    findings = _unpriceable_token_findings(data)
    assert {f.check for f in findings} <= {"unpriceable_token"}
    return (
        [f.message for f in findings if f.severity == "critical"],
        [f.message for f in findings if f.severity == "warning"],
    )


class TestFindings:
    def test_reverts_without_position_is_critical(self):
        (line,), warnings = _findings(
            _token(
                market_id=IporFusionMarkets.ERC20_VAULT_BALANCE,
                via="granted ERC20 substrate",
                zero_balance_reverts=True,
                position_open=None,
                morpho_collateral=False,
            )
        )
        assert warnings == []
        assert line.startswith("CRITICAL — market ERC20_VAULT_BALANCE (7)")
        assert "it has no price source" in line
        assert "even with no position" in line

    def test_open_position_is_critical(self):
        (line,), warnings = _findings(_token(position_open=True))
        assert warnings == []
        assert "the vault holds it, so balanceOf() reverts now" in line

    def test_unread_position_is_a_warning(self):
        criticals, (line,) = _findings(
            _token(
                market_id=IporFusionMarkets.DOLOMITE,
                via="granted Dolomite asset substrate",
                position_open=None,
                morpho_collateral=False,
                price_source=BROKEN_FEED,
            )
        )
        assert criticals == []
        assert line.startswith("WARNING — market DOLOMITE")
        assert f"its price source {BROKEN_FEED} reverts" in line
        assert "position not read, so current impact is unknown" in line
        assert line.endswith("fix: add a price source")

    def test_hyperlend_unpriced_asset_is_a_warning_not_critical(self):
        criticals, (line,) = _findings(
            _token(
                market_id=IporFusionMarkets.HYPERLEND,
                via="granted Hyperlend asset substrate",
                zero_balance_reverts=False,
                position_open=None,
                morpho_collateral=False,
            )
        )
        assert criticals == []
        assert line.startswith("WARNING — market HYPERLEND (63)")
        assert "position not read, so current impact is unknown" in line
        assert line.endswith("fix: add a price source")

    def test_latent_morpho_collateral_is_a_warning_with_the_fuse_hint(self):
        criticals, (line,) = _findings(_token())
        assert criticals == []
        assert line.startswith("WARNING — market MORPHO (14)")
        assert "the vault holds none in this position" in line
        assert "if every Morpho market of this market is and stays supply-only" in line
        assert "MorphoOnlyLiquidityBalanceFuse" in line

    def test_latent_loan_token_gets_no_fuse_hint(self):
        _, (line,) = _findings(
            _token(
                via=f"loan token of Morpho market {'ab' * 32}",
                morpho_collateral=False,
            )
        )
        assert line.endswith("fix: add a price source")

    def test_none_when_not_run(self):
        data = SimpleNamespace(unpriceable_priced_tokens=None)
        assert _unpriceable_token_findings(data) == []
