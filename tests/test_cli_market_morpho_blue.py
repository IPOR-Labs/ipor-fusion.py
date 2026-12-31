# pyright: reportAttributeAccessIssue=false
"""Unit tests for `fusion market morpho-blue` / `meta-morpho`."""

import json
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner
from eth_abi import encode
from eth_utils import to_checksum_address

from ipor_fusion.cli import config_store
from ipor_fusion.cli.config_store import FusionConfig, save_config
from ipor_fusion.cli.main import cli
from ipor_fusion.errors import (
    MorphoMarketNotFoundError,
    MorphoVaultNotFoundError,
)
from ipor_fusion.morpho_api import (
    VaultFlowCap,
    VaultV1Info,
    VaultV1MarketAllocation,
    VaultV2Adapter,
    VaultV2Info,
    decode_vault_v2_cap,
)
from ipor_fusion.types import parse_morpho_market_id

pytestmark = pytest.mark.usefixtures("mocked_context_chain")

MARKET_ID = "ad656d430bb3d8c1469bf45c8ad4ebae1b04be04757c69fa424eec78d7b3f4dc"
LOAN_TOKEN = to_checksum_address("0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48")
COLLATERAL_TOKEN = to_checksum_address("0xd2af830e8cbdfed6cc11bab697bb25496ed6fa62")
ORACLE = to_checksum_address("0x7c65985c35181d51ef7571fa40211b57659b7d80")
IRM = to_checksum_address("0x870ac11d48b15db9a138cf899d20f13f79ba00bc")
VAULT_ADDR = to_checksum_address("0xf9bddd4a9b3a45f980e11fdde96e16364ddbec49")


def _market_raw(supply=1_008_277, borrow=908_170, fee=0):
    return encode(
        ["uint128", "uint128", "uint128", "uint128", "uint128", "uint128"],
        [supply, supply, borrow, borrow, 1700000000, fee],
    )


def _params_raw():
    return encode(
        ["address", "address", "address", "address", "uint256"],
        [LOAN_TOKEN, COLLATERAL_TOKEN, ORACLE, IRM, 915 * 10**15],
    )


def _rate_raw(rate_wad=10**9):
    return encode(["uint256"], [rate_wad])


PUBLIC_ALLOCATOR_ETH = "0xfd32fA2ca22c76dD6E550706Ad913FC6CE91c75D"
ADMIN_ADDR = "0x75a1253432356f90611546a487b5350CEF08780D"
YEARN_OG_V2 = to_checksum_address("0xB885F6d448dA7E2C642Ec31190B629E40E87B069")


def _setup_provider(tmp_path, monkeypatch):
    config_dir = tmp_path / ".fusion"
    config_file = config_dir / "config.json"
    cache_dir = tmp_path / ".cache"
    monkeypatch.setattr(config_store, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(config_store, "CONFIG_FILE", config_file)
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache_dir))
    save_config(
        FusionConfig(
            providers={"1": "https://rpc.example.com"},
            etherscan_api_key=None,
            vaults=[],
        )
    )


_ASSETS = (
    {"address": LOAN_TOKEN, "symbol": "USDC", "decimals": 6},
    {"address": COLLATERAL_TOKEN, "symbol": "WOUSD", "decimals": 18},
)


@patch(
    "ipor_fusion.cli.market_cmd.morpho_market_assets",
    autospec=True,
    return_value=_ASSETS,
)
@patch("ipor_fusion.cli.market_cmd.Web3Context")
class TestMorphoBlueCommand:
    def _ctx(self, mock_ctx_cls):
        ctx = MagicMock()
        # market_params() → market() → IRM borrowRateView()
        ctx.call.side_effect = [_params_raw(), _market_raw(), _rate_raw()]
        mock_ctx_cls.from_url.return_value = ctx
        return ctx

    def test_renders_market_state(self, mock_ctx_cls, _assets, tmp_path, monkeypatch):
        _setup_provider(tmp_path, monkeypatch)
        self._ctx(mock_ctx_cls)

        result = CliRunner().invoke(
            cli, ["market", "morpho-blue", MARKET_ID, "--chain", "ethereum"]
        )

        assert result.exit_code == 0, result.output
        assert "Morpho Blue market 0x" + MARKET_ID in result.output
        assert "ethereum (id 1)" in result.output
        assert f"{LOAN_TOKEN} USDC" in result.output
        assert f"{COLLATERAL_TOKEN} WOUSD" in result.output
        assert ORACLE in result.output
        assert IRM in result.output
        assert "91.50%" in result.output  # LLTV
        assert "Borrow APY" in result.output
        assert "Supply APY" in result.output
        assert PUBLIC_ALLOCATOR_ETH in result.output
        assert "Reallocate parameters" in result.output
        assert "Connected" not in result.output

    def test_unknown_market_id_reports_not_found(
        self, mock_ctx_cls, assets, tmp_path, monkeypatch
    ):
        _setup_provider(tmp_path, monkeypatch)
        ctx = MagicMock()
        ctx.chain_id = 1
        zero_params = encode(
            ["address", "address", "address", "address", "uint256"],
            ["0x" + "00" * 20] * 4 + [0],
        )
        zero_market = encode(
            ["uint128", "uint128", "uint128", "uint128", "uint128", "uint128"],
            [0, 0, 0, 0, 0, 0],
        )
        ctx.call.side_effect = [zero_params, zero_market]
        mock_ctx_cls.from_url.return_value = ctx

        result = CliRunner().invoke(
            cli, ["market", "morpho-blue", MARKET_ID, "--chain", "ethereum"]
        )

        assert result.exit_code != 0
        assert isinstance(result.exception, MorphoMarketNotFoundError)
        assert f"market 0x{MARKET_ID} does not exist on chain 1" in str(
            result.exception
        )
        assets.assert_not_called()

    @pytest.mark.parametrize(
        "flags", [["--no-api"], ["--vault", VAULT_ADDR], ["--no-api", "--json"]]
    )
    def test_deprecated_flags_warn_and_change_nothing(
        self, mock_ctx_cls, _assets, flags, tmp_path, monkeypatch
    ):
        _setup_provider(tmp_path, monkeypatch)
        args = ["market", "morpho-blue", MARKET_ID, "--chain", "1"]
        json_flag = ["--json"] if "--json" in flags else []
        self._ctx(mock_ctx_cls)
        plain = CliRunner().invoke(cli, args + json_flag)
        self._ctx(mock_ctx_cls)

        flagged = CliRunner().invoke(cli, args + flags)

        assert flagged.exit_code == 0, flagged.output
        assert "deprecated and ignored" in flagged.stderr
        assert flagged.stdout == plain.stdout

    def test_json_output(self, mock_ctx_cls, _assets, tmp_path, monkeypatch):
        _setup_provider(tmp_path, monkeypatch)
        self._ctx(mock_ctx_cls)

        result = CliRunner().invoke(
            cli,
            ["market", "morpho-blue", MARKET_ID, "--chain", "1", "--json"],
        )

        assert result.exit_code == 0, result.output
        data = json.loads(result.stdout)
        assert data["market_id"] == "0x" + MARKET_ID
        assert data["chain_id"] == 1
        assert data["market_params"]["loan_token"] == LOAN_TOKEN
        assert data["market_params"]["irm"] == IRM
        assert data["state"]["liquidity_assets"] == "100107"  # supply - borrow
        assert "borrow_apy" in data["rates"]
        assert data["public_allocator"] == PUBLIC_ALLOCATOR_ETH
        assert data["loan_asset"] == _ASSETS[0]
        assert data["collateral_asset"] == _ASSETS[1]
        assert "vaults" not in data
        assert "api_error" not in data

    def test_invalid_market_id_rejected(
        self, mock_ctx_cls, _assets, tmp_path, monkeypatch
    ):
        _setup_provider(tmp_path, monkeypatch)
        result = CliRunner().invoke(
            cli, ["market", "morpho-blue", "0xdead", "--chain", "1"]
        )
        assert result.exit_code != 0
        assert "invalid Morpho market ID" in result.output


# ── meta-morpho subcommand ────────────────────────────────────────────


def _v2_id_data_for(loan, collateral, oracle, irm, lltv):
    """Encode an idData payload as Vault V2 does for MarketV1 caps."""
    types = ["string", *["address"] * 5, "uint256"]
    values = ["this/marketParams", loan, loan, collateral, oracle, irm, lltv]
    return "0x" + encode(types, values).hex()


def _v2_info() -> VaultV2Info:
    """A Vault V2 snapshot as `read_morpho_vault` returns one."""
    market_cap = decode_vault_v2_cap(
        cap_id="0xcap0",
        id_data=_v2_id_data_for(
            LOAN_TOKEN, COLLATERAL_TOKEN, ORACLE, IRM, 915 * 10**15
        ),
        absolute_cap=1_500_000_000_000,
        relative_cap_wad=10**18,
        allocation=57,
    )
    adapter_cap = decode_vault_v2_cap(
        cap_id="0xcap1",
        id_data="0x",
        absolute_cap=1000,
        relative_cap_wad=10**18,
        allocation=0,
        cap_type="Adapter",
    )
    adapter = VaultV2Adapter(
        address=to_checksum_address("0x" + "5" * 40),
        adapter_type="MorphoMarketV1",
        assets=100,
        inner_vault=None,
    )
    return VaultV2Info(
        address=YEARN_OG_V2,
        name="Yearn OG USDC",
        symbol="yOG-USDC-V2",
        asset_address=LOAN_TOKEN,
        asset_symbol="USDC",
        asset_decimals=6,
        total_assets=857_498_945_341,
        idle_assets=0,
        liquidity=844_616_692_135,
        share_price=1.018620,
        max_apy=1.71,
        performance_fee=0.0,
        performance_fee_recipient=None,
        management_fee=0.0,
        management_fee_recipient=None,
        owner=to_checksum_address("0x" + "1" * 40),
        curator=to_checksum_address("0x" + "2" * 40),
        allocators=[to_checksum_address("0x" + "3" * 40)],
        sentinels=[],
        liquidity_adapter=adapter,
        adapters=[adapter],
        caps=[market_cap, adapter_cap],
    )


def _v1_info() -> VaultV1Info:
    market_id = parse_morpho_market_id(MARKET_ID)
    return VaultV1Info(
        address=VAULT_ADDR,
        name="Test V1 Vault",
        symbol="tv1",
        asset_address=LOAN_TOKEN,
        asset_symbol="USDC",
        asset_decimals=6,
        total_assets=1_000_000_000,
        fee_wad=10**17,
        owner=to_checksum_address("0x" + "1" * 40),
        curator=to_checksum_address("0x" + "2" * 40),
        guardian=to_checksum_address("0x" + "3" * 40),
        fee_recipient=to_checksum_address("0x" + "4" * 40),
        allocators=[PUBLIC_ALLOCATOR_ETH],
        allocations=[
            VaultV1MarketAllocation(
                market_id=market_id,
                lltv=915 * 10**15,
                loan_symbol="USDC",
                loan_decimals=6,
                collateral_symbol="WOUSD",
                market_supply_assets=1000,
                market_borrow_assets=500,
                market_supply_apy=0.03,
                supply_assets=0,
                supply_cap=1_500_000_000_000,
            )
        ],
        public_allocator=VaultFlowCap(fee_wei=0, max_in=0, max_out=0, admin=ADMIN_ADDR),
        public_allocator_flow_caps={market_id: (750_000_000_000, 0)},
    )


def _meta_morpho(info_or_error, *args):
    reader = (
        MagicMock(side_effect=info_or_error)
        if isinstance(info_or_error, Exception)
        else MagicMock(return_value=info_or_error)
    )
    with (
        patch("ipor_fusion.cli.market_cmd.Web3Context") as ctx_cls,
        patch("ipor_fusion.cli.market_cmd.read_morpho_vault", reader),
    ):
        result = CliRunner().invoke(cli, ["market", "meta-morpho", *args])
    return result, reader, ctx_cls


class TestMetaMorphoCommand:
    def test_renders_v2_vault(self, tmp_path, monkeypatch):
        _setup_provider(tmp_path, monkeypatch)

        result, _, _ = _meta_morpho(
            _v2_info(),
            "0xB885F6d448dA7E2C642Ec31190B629E40E87B069",
            "--chain",
            "1",
        )

        assert result.exit_code == 0, result.output
        assert "Morpho Vault V2 — Yearn OG USDC" in result.output
        assert "Curator:" in result.output
        assert "MorphoMarketV1" in result.output  # adapter type
        assert "Morpho Blue market caps (1):" in result.output
        # Decoded MarketParams
        assert LOAN_TOKEN in result.output
        assert COLLATERAL_TOKEN in result.output
        assert "915000000000000000" in result.output  # lltv

    def test_a_market_cap_is_decoded_from_its_id_data(self):
        (cap,) = [c for c in _v2_info().caps if c.cap_type == "MarketV1"]

        assert cap.loan_token == LOAN_TOKEN
        assert cap.collateral_token == COLLATERAL_TOKEN
        assert cap.lltv == 915 * 10**15
        assert cap.market_id is not None
        assert cap.room == 1_500_000_000_000 - 57

    def test_renders_v1_vault(self, tmp_path, monkeypatch):
        _setup_provider(tmp_path, monkeypatch)

        result, _, _ = _meta_morpho(_v1_info(), VAULT_ADDR, "--chain", "1")

        assert result.exit_code == 0, result.output
        assert "MetaMorpho V1 — Test V1 Vault" in result.output
        assert "[PublicAllocator]" in result.output
        assert "Status:           enabled" in result.output

    def test_unknown_vault_errors(self, tmp_path, monkeypatch):
        _setup_provider(tmp_path, monkeypatch)

        result, _, _ = _meta_morpho(
            MorphoVaultNotFoundError(f"{VAULT_ADDR} is neither"),
            VAULT_ADDR,
            "--chain",
            "1",
        )

        assert result.exit_code == 2
        assert "is neither" in result.output

    def test_reads_at_the_block_given(self, tmp_path, monkeypatch):
        _setup_provider(tmp_path, monkeypatch)

        result, reader, ctx_cls = _meta_morpho(
            _v2_info(), VAULT_ADDR, "--chain", "1", "--block", "123"
        )

        assert result.exit_code == 0, result.output
        pinned = ctx_cls.from_url.return_value.at_block
        pinned.assert_called_once_with(123)
        reader.assert_called_once_with(pinned.return_value, VAULT_ADDR)

    def test_json_output_v2(self, tmp_path, monkeypatch):
        _setup_provider(tmp_path, monkeypatch)

        result, _, _ = _meta_morpho(
            _v2_info(),
            "0xB885F6d448dA7E2C642Ec31190B629E40E87B069",
            "--chain",
            "1",
            "--json",
        )

        assert result.exit_code == 0, result.output
        data = json.loads(result.output)
        assert data["version"] == "v2"
        assert data["name"] == "Yearn OG USDC"
        market_caps = [c for c in data["caps"] if c["type"] == "MarketV1"]
        assert len(market_caps) == 1
        assert market_caps[0]["loan_token"] == LOAN_TOKEN
        assert market_caps[0]["lltv"] == str(915 * 10**15)
