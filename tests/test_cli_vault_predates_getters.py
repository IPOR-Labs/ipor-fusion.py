"""Vaults deployed before a getter existed: `vault info` degrades the data that
getter serves and says so, instead of aborting on the empty eth_call result.

Modeled on the Arbitrum vaults deployed before the August 2024 audit, which
answer `getMarketSubstrates`, `getTotalSupplyCap` and
`getPriceOracleMiddleware` with empty data and name the oracle getter
`getPriceOracle()`.
"""

from collections.abc import Callable
from unittest.mock import MagicMock, patch

import pytest
from _multicall import multicall_aware
from _validation import validate
from click.testing import CliRunner
from eth_abi import encode
from eth_utils import function_signature_to_4byte_selector, to_checksum_address

from ipor_fusion import UnsupportedVaultVersionError
from ipor_fusion.cli import config_store
from ipor_fusion.cli.config_store import FusionConfig, save_config
from ipor_fusion.cli.main import cli
from ipor_fusion.cli.vault_markets_view import (
    _print_market_substrates,
)
from ipor_fusion.core.plasma_vault import BalanceFuse, PlasmaVault
from ipor_fusion.errors import ContractRevertError
from ipor_fusion.types import ChainId, MarketId
from ipor_fusion.vault_data import (
    GET_MARKET_SUBSTRATES,
    GET_PRICE_ORACLE_MIDDLEWARE,
    GET_TOTAL_SUPPLY_CAP,
    VaultData,
    _fetch_market_reads,
    _fetch_vault_reads,
)

pytestmark = pytest.mark.usefixtures("mocked_context_chain")

VAULT = to_checksum_address("0x" + "11" * 20)
ASSET = to_checksum_address("0x" + "22" * 20)
ACCESS_MANAGER = to_checksum_address("0x" + "33" * 20)
ORACLE = to_checksum_address("0x" + "44" * 20)
LEGACY_ORACLE = to_checksum_address("0x" + "45" * 20)
FUSE = to_checksum_address("0x" + "55" * 20)
REWARDS_MANAGER = to_checksum_address("0x" + "66" * 20)
UINT256_MAX = 2**256 - 1

Response = bytes | Exception


def _address(value: str) -> bytes:
    return encode(["address"], [value])


def _uint(value: int) -> bytes:
    return encode(["uint256"], [value])


# What every vault generation answers.
_COMMON: dict[str, Response] = {
    "totalAssetsInMarket(uint256)": _uint(0),
    "decimals()": _uint(6),
    "totalAssets()": _uint(1_000),
    "totalSupply()": _uint(900),
    "asset()": _address(ASSET),
    "getAccessManagerAddress()": _address(ACCESS_MANAGER),
    "getFuses()": encode(["address[]"], [[FUSE]]),
    "getInstantWithdrawalFuses()": encode(["address[]"], [[]]),
    "name()": encode(["string"], ["Vault"]),
    "getRewardsClaimManagerAddress()": _address("0x" + "00" * 20),
    "getRewardsManagerAddress()": ContractRevertError("execution reverted"),
    "balanceOf(address)": _uint(5),
    "symbol()": encode(["string"], ["USDC"]),
    "MARKET_ID()": _uint(1),
    "getDependencyBalanceGraph(uint256)": encode(["uint256[]"], [[]]),
}

# A vault that predates the getters answers them with no data, not a revert.
PRE_AUDIT: dict[str, Response] = {
    **_COMMON,
    GET_TOTAL_SUPPLY_CAP: b"",
    GET_PRICE_ORACLE_MIDDLEWARE: b"",
    "getPriceOracle()": _address(LEGACY_ORACLE),
    GET_MARKET_SUBSTRATES: b"",
    # The pre-audit middleware returns the price alone, in its base currency
    # decimals, where the current one returns (price, decimals).
    "BASE_CURRENCY_DECIMALS()": _uint(8),
    "getAssetPrice(address)": _uint(10**8),
}

CURRENT: dict[str, Response] = {
    **_COMMON,
    GET_TOTAL_SUPPLY_CAP: _uint(10**12),
    GET_PRICE_ORACLE_MIDDLEWARE: _address(ORACLE),
    "getPriceOracle()": ContractRevertError("execution reverted"),
    GET_MARKET_SUBSTRATES: encode(
        ["bytes32[]"], [[bytes(12) + bytes.fromhex(ASSET[2:])]]
    ),
    "BASE_CURRENCY_DECIMALS()": ContractRevertError("execution reverted"),
    "getAssetPrice(address)": encode(["uint256", "uint256"], [10**8, 8]),
}


def _ctx(responses: dict[str, Response]) -> MagicMock:
    by_selector = {
        function_signature_to_4byte_selector(sig): response
        for sig, response in responses.items()
    }

    def handler(_to: str, data: bytes) -> bytes:
        response = by_selector[data[:4]]
        if isinstance(response, Exception):
            raise response
        return response

    ctx = MagicMock()
    ctx.chain_id = 42161
    ctx.call.side_effect = multicall_aware(handler)
    return ctx


def _vault(ctx: MagicMock) -> PlasmaVault:
    return PlasmaVault(VAULT)


def _market_reads(responses: dict[str, Response]):
    ctx = _ctx(responses)
    pv = _vault(ctx)
    fuses = [BalanceFuse(MarketId(1), FUSE), BalanceFuse(MarketId(2), FUSE)]
    with patch.object(PlasmaVault, "read_balance_fuses", return_value=fuses):
        return _fetch_market_reads(ctx, pv, with_lending_venues=False)


class TestSelectors:
    """The getter names reported to users are the selectors actually called."""

    @pytest.mark.parametrize(
        ("signature", "build", "selector"),
        [
            (
                GET_MARKET_SUBSTRATES,
                lambda pv: pv.get_market_substrates(MarketId(1)),
                "2ede66bc",
            ),
            (GET_TOTAL_SUPPLY_CAP, lambda pv: pv.get_total_supply_cap(), None),
            (
                GET_PRICE_ORACLE_MIDDLEWARE,
                lambda pv: pv.get_price_oracle_middleware_address(),
                None,
            ),
            ("getPriceOracle()", lambda pv: pv.get_price_oracle_address(), None),
        ],
    )
    def test_signature_matches_wrapper(
        self, signature: str, build: Callable, selector: str | None
    ):
        call = build(_vault(MagicMock()))
        assert call.data[:4] == function_signature_to_4byte_selector(signature)
        if selector is not None:
            assert call.data[:4].hex() == selector


class TestMarketReads:
    def test_vault_without_get_market_substrates_reads_no_substrates(self):
        reads = _market_reads(PRE_AUDIT)

        assert reads.substrates_available is False
        assert reads.market_substrates == {}
        assert [bf.market_id for bf in reads.balance_fuses] == [1, 2]

    def test_current_vault_reads_substrates(self):
        reads = _market_reads(CURRENT)

        assert reads.substrates_available is True
        # 62 is read without a balance fuse; this fake answers every market.
        assert set(reads.market_substrates) == {1, 2, 62}

    def test_reverting_substrate_read_stays_loud(self):
        responses = {**CURRENT, GET_MARKET_SUBSTRATES: ContractRevertError("boom")}

        with pytest.raises(ContractRevertError, match="boom"):
            _market_reads(responses)

    def test_vault_without_dependency_graph_raises_typed_error(self):
        responses = {**PRE_AUDIT, "getDependencyBalanceGraph(uint256)": b""}

        with pytest.raises(UnsupportedVaultVersionError, match="0x"):
            _market_reads(responses)


class TestVaultReads:
    def test_pre_audit_vault_degrades_supply_cap_and_oracle_getter(self):
        ctx = _ctx(PRE_AUDIT)

        reads, _ = _fetch_vault_reads(ctx, _vault(ctx))

        assert reads.supply_cap == UINT256_MAX
        assert reads.price_oracle == LEGACY_ORACLE
        assert reads.unimplemented_getters == [
            GET_TOTAL_SUPPLY_CAP,
            GET_PRICE_ORACLE_MIDDLEWARE,
        ]
        assert reads.total_assets == 1_000
        assert reads.asset_price_usd == 1.0

    def test_current_vault_reports_no_unimplemented_getter(self):
        ctx = _ctx(CURRENT)

        reads, _ = _fetch_vault_reads(ctx, _vault(ctx))

        assert reads.supply_cap == 10**12
        assert reads.price_oracle == ORACLE
        assert reads.unimplemented_getters == []
        assert reads.asset_price_usd == 1.0

    def test_vault_without_any_oracle_getter_raises_typed_error(self):
        ctx = _ctx({**PRE_AUDIT, "getPriceOracle()": b""})

        with pytest.raises(UnsupportedVaultVersionError, match="getPriceOracle"):
            _fetch_vault_reads(ctx, _vault(ctx))

    def test_vault_without_essential_getter_raises_typed_error(self):
        ctx = _ctx({**CURRENT, "getFuses()": b""})
        selector = function_signature_to_4byte_selector("getFuses()").hex()

        with pytest.raises(UnsupportedVaultVersionError, match=selector) as exc:
            _fetch_vault_reads(ctx, _vault(ctx))
        assert isinstance(exc.value, ValueError)

    def test_without_a_rewards_manager_its_balance_is_zero(self):
        reads, _ = _fetch_vault_reads(_ctx(CURRENT), _vault(_ctx(CURRENT)))
        assert reads.rewards_manager_balance == 0

    def test_the_rewards_manager_balance_is_read(self):
        ctx = _ctx(
            {
                **CURRENT,
                "getRewardsClaimManagerAddress()": _address(REWARDS_MANAGER),
                "balanceOf()": _uint(42),
            }
        )
        reads, _ = _fetch_vault_reads(ctx, _vault(ctx))
        assert reads.rewards_manager == REWARDS_MANAGER
        assert reads.rewards_manager_balance == 42

    def test_an_unreadable_rewards_manager_balance_is_none(self):
        ctx = _ctx(
            {
                **CURRENT,
                "getRewardsClaimManagerAddress()": _address(REWARDS_MANAGER),
                "balanceOf()": ContractRevertError("execution reverted"),
            }
        )
        reads, _ = _fetch_vault_reads(ctx, _vault(ctx))
        assert reads.rewards_manager_balance is None

    def test_a_legacy_rewards_manager_getter_is_read(self):
        ctx = _ctx(
            {
                **CURRENT,
                "getRewardsClaimManagerAddress()": b"",
                "getRewardsManagerAddress()": _address(REWARDS_MANAGER),
                "balanceOf()": _uint(7),
            }
        )
        reads, _ = _fetch_vault_reads(ctx, _vault(ctx))
        assert reads.rewards_manager == REWARDS_MANAGER
        assert reads.rewards_manager_balance == 7

    def test_an_unknown_rewards_manager_leaves_its_balance_unknown(self):
        ctx = _ctx(
            {
                **CURRENT,
                "getRewardsClaimManagerAddress()": ContractRevertError("reverted"),
                "getRewardsManagerAddress()": b"",
            }
        )
        reads, _ = _fetch_vault_reads(ctx, _vault(ctx))
        assert reads.rewards_manager is None
        assert reads.rewards_manager_balance is None

    def test_reverting_supply_cap_read_stays_loud(self):
        ctx = _ctx({**CURRENT, GET_TOTAL_SUPPLY_CAP: ContractRevertError("boom")})

        with pytest.raises(ContractRevertError, match="boom"):
            _fetch_vault_reads(ctx, _vault(ctx))


def _vault_data(unimplemented: list[str]) -> VaultData:
    return VaultData(
        vault=VAULT,
        chain_id=ChainId(1),
        block_number=1,
        is_latest=True,
        block_timestamp=0,
        share_decimals=6,
        asset_decimals=6,
        total_assets=0,
        total_supply=0,
        supply_cap=UINT256_MAX,
        asset=ASSET,
        asset_symbol="USDC",
        access_manager=ACCESS_MANAGER,
        price_oracle=LEGACY_ORACLE,
        rewards_manager=None,
        withdraw_manager=None,
        asset_price_usd=None,
        fuses=[],
        balance_fuses=[BalanceFuse(MarketId(1), FUSE)],
        instant_fuses=[],
        unimplemented_getters=unimplemented,
    )


class TestReporting:
    def test_health_check_warns_per_unimplemented_getter(self):
        data = _vault_data([GET_TOTAL_SUPPLY_CAP, GET_MARKET_SUBSTRATES])

        health = validate(data)

        predates = [w for w in health.warnings if "vault predates" in w]
        assert len(predates) == 2
        assert f"vault predates {GET_MARKET_SUBSTRATES}: substrates are" in predates[1]
        assert health.criticals == ()

    def test_current_vault_has_no_predates_warning(self):
        health = validate(_vault_data([]))

        assert not [w for w in health.warnings if "vault predates" in w]

    def test_substrates_section_says_unavailable(self, capsys):
        addrs = _print_market_substrates(
            _vault_data([GET_MARKET_SUBSTRATES]), lambda _address: ""
        )

        assert addrs == set()
        assert f"unavailable: the vault predates {GET_MARKET_SUBSTRATES}" in (
            capsys.readouterr().out
        )


class TestVaultInfoCommand:
    @pytest.fixture(autouse=True)
    def _tmp_config(self, tmp_path, monkeypatch):
        config_dir = tmp_path / "config"
        monkeypatch.setattr(config_store, "CONFIG_DIR", config_dir)
        monkeypatch.setattr(config_store, "CONFIG_FILE", config_dir / "config.json")
        save_config(FusionConfig(providers={"42161": "https://rpc.example.com"}))

    @patch("ipor_fusion.cli.vault_cmd._auto_save_vault")
    @patch("ipor_fusion.cli.vault_cmd.resolve_access_manager")
    @patch("ipor_fusion.cli.options.Web3Context")
    @patch("ipor_fusion.cli.vault_cmd.fetch_vault_data")
    def test_unsupported_vault_version_is_a_clean_error(
        self, mock_fetch, _ctx_cls, _probe, _save
    ):
        mock_fetch.side_effect = UnsupportedVaultVersionError("too old")

        result = CliRunner().invoke(
            cli, ["vault", "info", VAULT, "--chain-id", "42161"]
        )

        assert result.exit_code == 1
        assert "Error: too old" in result.output
        assert not isinstance(result.exception, UnsupportedVaultVersionError)
