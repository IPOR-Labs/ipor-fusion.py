import dataclasses
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import click
import pytest
from _addresses import miscased
from _multicall import decode_aggregate3, multicall_aware
from _validation import holding, validate
from click.testing import CliRunner
from eth_abi import decode, encode
from eth_abi.exceptions import DecodingError
from eth_utils import function_signature_to_4byte_selector, to_checksum_address

from ipor_fusion import vault_data, vault_erc20
from ipor_fusion.cache import FileContractCache, NullCache, cache_key
from ipor_fusion.cli import config_store
from ipor_fusion.cli.config_store import FusionConfig, VaultEntry
from ipor_fusion.cli.options import (
    ADDRESS,
    CHAIN,
    _resolve_chain_id,
    _resolve_provider,
)
from ipor_fusion.cli.vault_health import (
    _print_erc20_balances,
    _print_health_check,
    _print_reconciliation,
)
from ipor_fusion.cli.vault_info_view import (
    _print_fees,
    _print_pending_requests,
)
from ipor_fusion.cli.vault_markets_view import (
    _index_lending_health,
    _print_balance_fuses_table,
    _print_dependency_graph,
    _print_fuse_section,
    _print_health_lines,
    _print_lending_health,
    _print_substrates,
)
from ipor_fusion.cli.vault_rendering import (
    _format_age,
    _format_amount,
    _format_remaining,
    _format_usd,
    _substrate_details,
)
from ipor_fusion.config.roles import Roles
from ipor_fusion.core import oracle
from ipor_fusion.core.fee_manager import HighWaterMarkPerformanceFee, RecipientFee
from ipor_fusion.core.multicall import Multicall3
from ipor_fusion.core.oracle import PriceOracleMiddleware
from ipor_fusion.core.plasma_vault import BalanceFuse
from ipor_fusion.errors import (
    ContractRevertError,
    EmptyCallResultError,
    RpcResponseError,
)
from ipor_fusion.market_ids import IporFusionMarkets
from ipor_fusion.readers.aave_v3 import AaveV3PositionBreakdown
from ipor_fusion.readers.lending_health import (
    LendingMarketHealth,
    VaultLendingHealth,
)
from ipor_fusion.readers.morpho import MORPHO_BLUE_ADDRESSES, MorphoPositionBreakdown
from ipor_fusion.substrates import decode_substrate, market_name
from ipor_fusion.types import (
    Amount,
    ChainId,
    MarketId,
    parse_morpho_market_id,
)
from ipor_fusion.validation import Erc20Holdings
from ipor_fusion.vault_data import (
    VaultData,
    _fuse_market_id_call,
    resolve_token_symbol,
)
from ipor_fusion.vault_info import (
    _build_dependency_graph_json,
    _build_fees_json,
    _build_share_price_json,
    _morpho_breakdown_json,
    _partition_balance_fuses,
)
from ipor_fusion.vault_managers import FeeData, WithdrawManagerData, _fetch_fee_data
from ipor_fusion.vault_positions import (
    _collect_aave_substrate_assets,
    _collect_breakdown_token_addresses,
    _collect_morpho_substrates,
    _fetch_aave_pools,
    _fetch_aave_positions,
    _fetch_breakdown_token_prices,
    _fetch_morpho_positions,
)
from ipor_fusion.vault_reads import _safe_call

VALID_ADDR_LOWER = "0x" + "ab" * 20
VALID_ADDR_UPPER = "0x" + "AB" * 20
VALID_CHECKSUM = to_checksum_address("0x" + "ab" * 20)


def _convert_via_cli(raw_value: str) -> str:
    """Run AddressType.convert through a real Click command to get proper error handling."""
    result_holder: list[str] = []

    @click.command()
    @click.argument("addr", type=ADDRESS)
    def cmd(addr: str) -> None:
        result_holder.append(addr)

    runner = CliRunner()
    result = runner.invoke(cmd, [raw_value])
    if result.exit_code != 0:
        raise click.BadParameter(result.output.strip())
    return result_holder[0]


class TestAddressType:
    def test_valid_lowercase_with_0x(self):
        assert ADDRESS.convert(VALID_ADDR_LOWER, None, None) == VALID_CHECKSUM

    def test_valid_uppercase_with_0x(self):
        assert ADDRESS.convert(VALID_ADDR_UPPER, None, None) == VALID_CHECKSUM

    def test_valid_without_0x_prefix(self):
        assert ADDRESS.convert("ab" * 20, None, None) == VALID_CHECKSUM

    def test_valid_checksum_address(self):
        checksum = to_checksum_address("0x" + "1a2b3c4d5e" * 4)
        assert ADDRESS.convert(checksum, None, None) == checksum

    @pytest.mark.parametrize(
        "raw",
        [
            "0X" + "ab" * 20,
            "0X" + "AB" * 20,
            "0X" + VALID_CHECKSUM[2:],
        ],
    )
    def test_valid_with_uppercase_0x_prefix(self, raw: str):
        assert _convert_via_cli(raw) == VALID_CHECKSUM

    def test_bad_checksum_mixed_case(self):
        good = str(to_checksum_address("0x" + "1a2b3c4d5e" * 4))
        bad = miscased(good)
        runner = CliRunner()

        @click.command()
        @click.argument("addr", type=ADDRESS)
        def cmd(addr: str) -> None:
            pass

        result = runner.invoke(cmd, [bad])
        assert result.exit_code != 0
        assert "invalid address checksum" in result.output
        assert good not in result.output

    def test_too_short(self):
        runner = CliRunner()

        @click.command()
        @click.argument("addr", type=ADDRESS)
        def cmd(addr: str) -> None:
            pass

        result = runner.invoke(cmd, ["0x1234"])
        assert result.exit_code != 0
        assert "invalid Ethereum address" in result.output

    def test_non_hex_chars(self):
        runner = CliRunner()

        @click.command()
        @click.argument("addr", type=ADDRESS)
        def cmd(addr: str) -> None:
            pass

        result = runner.invoke(cmd, ["0x" + "zz" * 20])
        assert result.exit_code != 0
        assert "invalid Ethereum address" in result.output

    def test_non_string_input(self):
        with pytest.raises(click.exceptions.BadParameter):
            ADDRESS.convert(123, None, None)

    def test_strips_whitespace(self):
        assert ADDRESS.convert(f"  {VALID_ADDR_LOWER}  ", None, None) == VALID_CHECKSUM


class TestFormatAmount:
    def test_zero_decimals(self):
        assert _format_amount(123456, 0) == "123,456"

    def test_18_decimals(self):
        raw = 1_234_567_890_000_000_000_000
        result = _format_amount(raw, 18)
        assert result == "1,234.56789"

    def test_6_decimals(self):
        raw = 1_500_000
        result = _format_amount(raw, 6)
        assert result == "1.5"

    def test_trailing_zeros_stripped(self):
        raw = 1_000_000_000_000_000_000
        result = _format_amount(raw, 18)
        assert result == "1.0"

    def test_zero_amount(self):
        result = _format_amount(0, 18)
        assert result == "0.0"

    def test_fractional_only(self):
        raw = 500_000_000_000_000_000
        result = _format_amount(raw, 18)
        assert result == "0.5"

    def test_6_decimals_full_precision(self):
        raw = 1_234_567
        result = _format_amount(raw, 6)
        assert result == "1.234567"

    @pytest.mark.parametrize(
        ("raw", "decimals", "text"),
        [
            (-1, 0, "-1"),
            (-123456, 0, "-123,456"),
            (-1, 6, "-0.000001"),
            (-500_000, 6, "-0.5"),
            (-999_999, 6, "-0.999999"),
            (-1_000_000, 6, "-1.0"),
            (-1_000_001, 6, "-1.000001"),
            (-5_500_000, 6, "-5.5"),
            (-1_234_567_890_000_000_000_000, 18, "-1,234.56789"),
            (-(2**256 - 1), 76, "-11.579208"),
            (-1, 18, "-0.0"),
        ],
    )
    def test_a_negative_amount(self, raw, decimals, text):
        assert _format_amount(raw, decimals) == text


class TestFormatUsd:
    def test_none_price_returns_empty(self):
        assert _format_usd(1_000_000, 6, None) == ""

    def test_valid_price(self):
        result = _format_usd(2_000_000, 6, 1.0)
        assert result == " ($2.00)"

    def test_zero_raw(self):
        result = _format_usd(0, 18, 2500.0)
        assert result == " ($0.00)"

    def test_large_value(self):
        raw = 1_000_000_000_000
        result = _format_usd(raw, 6, 1.0)
        assert result == " ($1,000,000.00)"


class TestFormatSubstrate:
    """Generic fallback (no market_id) — returns raw hex for everything."""

    def test_no_market_returns_raw_hex(self):
        raw = bytes.fromhex("ff" * 32)
        info = decode_substrate(raw)
        assert info.raw_hex == "0x" + "ff" * 32
        assert info.address is None

    def test_wrong_length(self):
        raw = bytes.fromhex("aabb")
        info = decode_substrate(raw)
        assert info.raw_hex == "0xaabb"
        assert info.is_error is True


class TestFormatSubstratePerMarket:
    """Per-market decoders with explicit market_id."""

    # plain address markets
    def test_aave_v3_plain_address(self):
        addr_hex = "ab" * 20
        raw = bytes.fromhex("00" * 12 + addr_hex)
        info = decode_substrate(raw, market_id=1)
        assert info.address == f"0x{addr_hex}"
        assert info.type_label == ""

    # Ebisu (type<<160)
    def test_ebisu_zapper(self):
        addr_hex = "ab" * 20
        raw = bytes.fromhex("00" * 11 + "01" + addr_hex)
        info = decode_substrate(raw, market_id=39)
        assert info.address == f"0x{addr_hex}"
        assert info.type_label == "ZAPPER"

    def test_ebisu_registry(self):
        addr_hex = "cd" * 20
        raw = bytes.fromhex("00" * 11 + "02" + addr_hex)
        info = decode_substrate(raw, market_id=39)
        assert info.address == f"0x{addr_hex}"
        assert info.type_label == "REGISTRY"

    # Midas (type<<160)
    def test_midas_m_token(self):
        addr_hex = "cd" * 20
        raw = bytes.fromhex("00" * 11 + "01" + addr_hex)
        info = decode_substrate(raw, market_id=45)
        assert info.address == f"0x{addr_hex}"
        assert info.type_label == "M_TOKEN"

    def test_midas_deposit_vault(self):
        addr_hex = "cd" * 20
        raw = bytes.fromhex("00" * 11 + "02" + addr_hex)
        info = decode_substrate(raw, market_id=45)
        assert info.type_label == "DEPOSIT_VAULT"

    # Balancer (type<<160)
    def test_balancer_gauge(self):
        addr_hex = "ab" * 20
        raw = bytes.fromhex("00" * 11 + "01" + addr_hex)
        info = decode_substrate(raw, market_id=36)
        assert info.type_label == "GAUGE"

    def test_balancer_pool(self):
        addr_hex = "ab" * 20
        raw = bytes.fromhex("00" * 11 + "02" + addr_hex)
        info = decode_substrate(raw, market_id=36)
        assert info.type_label == "POOL"

    # Aave V4 (type<<248 | spoke<<88 | reserveId<<56 | flags<<48)
    def test_aave_v4_reserve(self):
        addr_hex = "ab" * 20
        raw = bytes.fromhex("01" + addr_hex + "00000003" + "01" + "00" * 6)
        info = decode_substrate(raw, market_id=49)
        assert info.address == f"0x{addr_hex}"
        assert info.type_label == "AAVE_V4_RESERVE"
        assert info.extra == {
            "reserve_id": "3",
            "is_collateral": "True",
            "can_borrow": "False",
        }

    # Odos (type<<248)
    def test_odos_token(self):
        addr_hex = "ab" * 20
        raw = bytes.fromhex("01" + "00" * 11 + addr_hex)
        info = decode_substrate(raw, market_id=42)
        assert info.address == f"0x{addr_hex}"
        assert info.type_label == "Token"

    def test_odos_slippage(self):
        raw = bytes.fromhex("02" + "00" * 27 + "000003e8")
        info = decode_substrate(raw, market_id=42)
        assert info.type_label == "Slippage"
        assert info.address is None
        assert info.extra["slippage"] == "1000"

    # Morpho (raw bytes32)
    def test_morpho_market_id(self):
        raw = bytes.fromhex(
            "32e253d33f1594a67fc6ef51bf7a39cc4bf2d14904998dee769706fcde489ed9"
        )
        info = decode_substrate(raw, market_id=14)
        assert info.raw_hex.startswith("0x32e253")
        assert info.type_label == "morpho_market_id"
        assert info.address is None

    # Enso (address<<96 | selector<<64)
    def test_enso(self):
        addr_hex = "ab" * 20
        selector = "12345678"
        raw = bytes.fromhex(addr_hex + selector + "00" * 8)
        info = decode_substrate(raw, market_id=38)
        assert info.address == f"0x{addr_hex}"
        assert info.type_label == "ENSO_TARGET"
        assert info.extra["selector"] == f"0x{selector}"

    # Dolomite (asset<<96 | subAccountId<<88 | canBorrow<<80)
    def test_dolomite(self):
        addr_hex = "ab" * 20
        raw = bytes.fromhex(addr_hex + "05" + "01" + "00" * 10)
        info = decode_substrate(raw, market_id=47)
        assert info.address == f"0x{addr_hex}"
        assert info.type_label == "DOLOMITE_ASSET"
        assert info.extra["sub_account_id"] == "5"
        assert info.extra["can_borrow"] == "True"

    # Euler V2 (eulerVault<<96 | isCollateral<<88 | canBorrow<<80 | subAccounts<<72)
    def test_euler_v2_supply_only(self):
        addr_hex = "ab" * 20
        raw = bytes.fromhex(addr_hex + "00" + "00" + "00" + "00" * 9)
        info = decode_substrate(raw, market_id=11)
        assert info.address == f"0x{addr_hex}"
        assert info.type_label == "EULER_VAULT"
        assert info.extra["is_collateral"] == "False"
        assert info.extra["can_borrow"] == "False"
        assert info.extra["sub_account"] == "0x00"

    def test_euler_v2_collateral_borrow_subaccount(self):
        addr_hex = "cd" * 20
        raw = bytes.fromhex(addr_hex + "01" + "01" + "07" + "00" * 9)
        info = decode_substrate(raw, market_id=11)
        assert info.address == f"0x{addr_hex}"
        assert info.extra["is_collateral"] == "True"
        assert info.extra["can_borrow"] == "True"
        assert info.extra["sub_account"] == "0x07"

    # EulerSwap pool (pool<<96 | subAccount<<72 | 1<<64)
    def test_euler_v2_swap_pool(self):
        addr_hex = "ef" * 20
        raw = bytes.fromhex(addr_hex + "01" + "01" + "03" + "01" + "00" * 8)
        info = decode_substrate(raw, market_id=11)
        assert info.address == f"0x{addr_hex}"
        assert info.type_label == "EULER_SWAP_POOL"
        assert info.extra == {"sub_account": "0x03"}

    # Unknown market — raw hex with no_decoder label
    def test_unknown_market(self):
        raw = bytes.fromhex("ff" * 32)
        info = decode_substrate(raw, market_id=99999)
        assert info.raw_hex == "0x" + "ff" * 32
        assert "no_decoder" in info.type_label

    def test_non_address_32_bytes(self):
        raw = bytes.fromhex("ff" * 32)
        info = decode_substrate(raw)
        assert info.raw_hex == "0x" + "ff" * 32
        assert info.address is None


class TestMarketName:
    def test_known_market(self):
        assert (
            market_name(IporFusionMarkets.ERC20_VAULT_BALANCE) == "ERC20_VAULT_BALANCE"
        )

    def test_unknown_market(self):
        assert market_name(999_999_999) == "UNKNOWN"


class TestResolveChainId:
    def test_returns_explicit_chain_id(self):
        cfg = FusionConfig()
        assert _resolve_chain_id(cfg, "0xABC", 42161) == 42161

    def test_returns_chain_id_from_saved_vault(self):
        cfg = FusionConfig(
            vaults=[VaultEntry(address="0xABC", label="test", chain_id=1)]
        )
        assert _resolve_chain_id(cfg, "0xABC", None) == 1

    def test_case_insensitive_match(self):
        cfg = FusionConfig(
            vaults=[VaultEntry(address="0xabc", label="test", chain_id=42161)]
        )
        assert _resolve_chain_id(cfg, "0xABC", None) == 42161

    def test_an_unknown_vault_takes_the_only_provider_chain(self):
        cfg = FusionConfig(providers={"42161": "https://arb-rpc.example.com"})
        assert _resolve_chain_id(cfg, "0xABC", None) == 42161

    def test_raises_when_nothing_tells_the_chain(self):
        cfg = FusionConfig(
            providers={"42161": "https://arb.example.com", "1": "https://eth.example"}
        )
        with pytest.raises(click.UsageError, match="--chain-id"):
            _resolve_chain_id(cfg, "0xABC", None)


class TestResolveProvider:
    def test_returns_provider_url(self):
        cfg = FusionConfig(providers={"1": "https://rpc.example.com"})
        assert _resolve_provider(cfg, 1) == "https://rpc.example.com"

    def test_raises_when_no_provider(self):
        cfg = FusionConfig()
        with pytest.raises(click.UsageError, match="No provider for chain 42161"):
            _resolve_provider(cfg, 42161)


class TestChainType:
    def test_numeric_string(self):
        assert CHAIN.convert("42161", None, None) == 42161

    def test_integer(self):
        assert CHAIN.convert(42161, None, None) == 42161

    def test_chain_name(self):
        assert CHAIN.convert("ethereum", None, None) == 1

    def test_chain_name_case_insensitive(self):
        assert CHAIN.convert("Base", None, None) == 8453

    def test_unknown_name_fails(self):
        with pytest.raises(click.exceptions.BadParameter):
            CHAIN.convert("unknown_chain", None, None)


class TestBuildSharePriceJson:
    def test_zero_supply_returns_none(self):
        data = _make_data(total_supply=0)
        assert _build_share_price_json(data) is None

    def test_basic_share_price(self):
        data = _make_data(
            total_assets=200 * 10**18,
            total_supply=100 * 10**18,
            asset_price_usd=None,
        )
        result = _build_share_price_json(data)
        assert result is not None
        assert result["asset"] == 2.0
        assert "usd" not in result

    def test_share_price_with_usd(self):
        data = _make_data(
            total_assets=200 * 10**18,
            total_supply=100 * 10**18,
            asset_price_usd=3000.0,
        )
        result = _build_share_price_json(data)
        assert result is not None
        assert result["asset"] == 2.0
        assert result["usd"] == 6000.0

    def test_fractional_share_price(self):
        data = _make_data(
            total_assets=50 * 10**18,
            total_supply=100 * 10**18,
            asset_price_usd=None,
        )
        result = _build_share_price_json(data)
        assert result is not None
        assert result["asset"] == 0.5


class TestBuildDependencyGraphJson:
    def test_none_when_no_graph(self):
        data = _make_data(dependency_graph=None)
        assert _build_dependency_graph_json(data) is None

    def test_none_when_empty_graph(self):
        data = _make_data(dependency_graph={})
        assert _build_dependency_graph_json(data) is None

    def test_known_markets(self):
        data = _make_data(
            dependency_graph={
                IporFusionMarkets.GEARBOX_FARM_DTOKEN_V3: [
                    IporFusionMarkets.GEARBOX_POOL_V3,
                ],
            }
        )
        result = _build_dependency_graph_json(data)
        assert result is not None
        assert "GEARBOX_FARM_DTOKEN_V3 (4)" in result["edges"]
        assert result["edges"]["GEARBOX_FARM_DTOKEN_V3 (4)"] == ["GEARBOX_POOL_V3 (3)"]
        assert "GEARBOX_FARM_DTOKEN_V3 (4)" in result["update_reach"]

    def test_unknown_market_id(self):
        data = _make_data(dependency_graph={999999: [7]})
        result = _build_dependency_graph_json(data)
        assert result is not None
        assert "999999" in result["edges"]
        assert result["edges"]["999999"] == ["ERC20_VAULT_BALANCE (7)"]

    def test_multiple_dependencies(self):
        data = _make_data(
            dependency_graph={
                IporFusionMarkets.UNISWAP_SWAP_V3: [
                    IporFusionMarkets.ERC20_VAULT_BALANCE,
                ],
                IporFusionMarkets.GEARBOX_FARM_DTOKEN_V3: [
                    IporFusionMarkets.GEARBOX_POOL_V3,
                ],
            }
        )
        result = _build_dependency_graph_json(data)
        assert result is not None
        assert len(result["edges"]) == 2

    def test_update_groups(self):
        data = _make_data(dependency_graph={14: [7, 100002], 100002: [7, 14]})
        result = _build_dependency_graph_json(data)
        assert result is not None
        assert len(result["update_groups"]) >= 1


class TestPrintDependencyGraph:
    def test_no_output_when_none(self, capsys):
        data = _make_data(dependency_graph=None)
        _print_dependency_graph(data)
        assert capsys.readouterr().out == ""

    def test_no_output_when_empty(self, capsys):
        data = _make_data(dependency_graph={})
        _print_dependency_graph(data)
        assert capsys.readouterr().out == ""

    def test_prints_known_markets(self, capsys):
        data = _make_data(
            dependency_graph={
                IporFusionMarkets.GEARBOX_FARM_DTOKEN_V3: [
                    IporFusionMarkets.GEARBOX_POOL_V3,
                ],
            }
        )
        _print_dependency_graph(data)
        out = capsys.readouterr().out
        assert "Dependency Balance Graph:" in out
        assert "GEARBOX_FARM_DTOKEN_V3 (4)" in out
        assert "GEARBOX_POOL_V3 (3)" in out
        assert "→" in out

    def test_prints_unknown_market(self, capsys):
        data = _make_data(dependency_graph={999999: [7]})
        _print_dependency_graph(data)
        out = capsys.readouterr().out
        assert "999999" in out
        assert "ERC20_VAULT_BALANCE (7)" in out


class TestSubstrateDetails:
    def test_all_parts(self):
        result = _substrate_details("USDC", "Circle", "ZAPPER")
        assert result == " (symbol=USDC, contract=Circle, substrate-type=ZAPPER)"

    def test_symbol_only(self):
        result = _substrate_details("USDC", "", "")
        assert result == " (symbol=USDC)"

    def test_contract_only(self):
        result = _substrate_details("", "Circle", "")
        assert result == " (contract=Circle)"

    def test_type_label_only(self):
        result = _substrate_details("", "", "REGISTRY")
        assert result == " (substrate-type=REGISTRY)"

    def test_no_parts(self):
        result = _substrate_details("", "", "")
        assert result == ""

    def test_symbol_and_contract(self):
        result = _substrate_details("WETH", "WrappedEther", "")
        assert result == " (symbol=WETH, contract=WrappedEther)"

    def test_extra_params(self):
        result = _substrate_details("USDC", "", "", extra={"trove": "0xabc"})
        assert "trove=0xabc" in result


class TestRolesGetName:
    def test_known_role(self):
        assert Roles.get_name(Roles.ALPHA_ROLE) == "ALPHA_ROLE"

    def test_unknown_role(self):
        result = Roles.get_name(999999)
        assert result.startswith("UNKNOWN_ROLE_")


class TestFormatAge:
    def test_today(self):
        import time

        assert _format_age(int(time.time())) == "today"

    def test_one_day_ago(self):
        import time

        assert _format_age(int(time.time()) - 86400) == "1 day ago"

    def test_multiple_days_ago(self):
        import time

        assert "days ago" in _format_age(int(time.time()) - 86400 * 5)


class TestFormatRemaining:
    def test_expired(self):
        assert _format_remaining(0) == "expired"
        assert _format_remaining(-100) == "expired"

    def test_minutes_only(self):
        result = _format_remaining(300)
        assert "5m left" in result

    def test_hours_and_minutes(self):
        result = _format_remaining(3700)
        assert "1h" in result
        assert "m left" in result

    def test_days_and_hours(self):
        result = _format_remaining(100000)
        assert "d" in result
        assert "h left" in result


class TestSafeCall:
    def test_returns_value_on_success(self):
        assert _safe_call(lambda: 42) == 42

    def test_returns_none_on_exception(self):
        def explode():
            raise ContractRevertError("boom")

        assert _safe_call(explode) is None


class TestResolveTokenSymbol:
    @pytest.fixture(autouse=True)
    def _tmp_config(self, tmp_path, monkeypatch):
        config_dir = tmp_path / ".fusion"
        monkeypatch.setattr(config_store, "CONFIG_DIR", config_dir)
        monkeypatch.setattr(config_store, "CONFIG_FILE", config_dir / "config.json")
        monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / ".cache"))

    def test_returns_cached_symbol(self, tmp_path):
        ctx = MagicMock(chain_id=ChainId(1), cache=FileContractCache(tmp_path / "c"))
        ctx.cache.put({cache_key(ChainId(1), "0x" + "ab" * 20, "symbol"): "USDC"})
        assert resolve_token_symbol(ctx, "0x" + "AB" * 20) == "USDC"
        ctx.rpc.get_code.assert_not_called()

    def test_returns_no_contract_for_eoa(self):
        ctx = MagicMock(chain_id=ChainId(1), cache=NullCache())
        ctx.rpc.get_code.return_value = b""
        result = resolve_token_symbol(ctx, "0x" + "ab" * 20)
        assert result == "no contract"

    @patch("ipor_fusion.vault_data.ERC20")
    def test_fetches_symbol_from_chain(self, mock_erc20_cls):
        ctx = MagicMock(chain_id=ChainId(1), cache=NullCache())
        ctx.rpc.get_code.return_value = b"\x01"
        mock_erc20_cls.return_value.symbol.return_value.call.return_value = "WETH"
        result = resolve_token_symbol(ctx, "0x" + "ab" * 20)
        assert result == "WETH"

    @patch("ipor_fusion.vault_data.ERC20")
    def test_returns_empty_on_symbol_error(self, mock_erc20_cls):
        ctx = MagicMock(chain_id=ChainId(1), cache=NullCache())
        ctx.rpc.get_code.return_value = b"\x01"
        mock_erc20_cls.return_value.symbol.side_effect = RuntimeError("revert")
        result = resolve_token_symbol(ctx, "0x" + "ab" * 20)
        assert result == ""


ADDR_1 = "0x1111111111111111111111111111111111111111"


def _no_name(_address: str) -> str:
    return ""


def _snapshot(**fields: Any) -> Any:
    """The `VaultData` fields the market printers read, overridable."""
    defaults: dict[str, Any] = {
        "chain_id": ChainId(1),
        "balance_fuses": [],
        "market_substrates": {},
        "market_balances": {},
        "token_symbols": {},
        "token_decimals": {},
        "token_prices_usd": None,
        "asset_decimals": 6,
        "asset_symbol": "USDC",
        "asset_price_usd": 1.0,
        "unimplemented_getters": [],
    }
    return SimpleNamespace(**{**defaults, **fields})


def _read_erc20_holdings(ctx, pv, data: VaultData) -> Erc20Holdings:
    """The snapshot's ERC20 read, with market balances answered by ``pv`` and
    the substrate tokens named by `resolve_token_symbol`."""
    substrates = data.market_substrates or {}
    symbols = {
        info.address: vault_data.resolve_token_symbol(ctx, info.address)
        for market_id, subs in substrates.items()
        for sub in subs
        if (info := decode_substrate(sub, market_id=market_id)).address
    }
    market = vault_erc20._read_erc20_market(
        ctx,
        pv.address,
        balance_fuses=data.balance_fuses,
        market_substrates=substrates,
        market_balances={
            bf.market_id: pv.total_assets_in_market(bf.market_id).call(ctx)
            for bf in data.balance_fuses
        },
        oracle=oracle.price_oracle_middleware(ctx, data.price_oracle),
    )
    asset = vault_erc20._Asset(data.asset, data.asset_decimals, data.asset_price_usd)
    return vault_erc20._erc20_holdings(asset, market, symbols)


ADDR_2 = "0x2222222222222222222222222222222222222222"
ADDR_ORACLE = "0x4444444444444444444444444444444444444444"


@dataclass
class FakeBalanceFuse:
    market_id: int
    fuse: str


@pytest.mark.usefixtures("sequential_multicall")
class TestPrintErc20Balances:
    @pytest.fixture(autouse=True)
    def _tmp_config(self, tmp_path, monkeypatch):
        config_dir = tmp_path / ".fusion"
        cache_dir = tmp_path / ".cache"
        monkeypatch.setattr(config_store, "CONFIG_DIR", config_dir)
        monkeypatch.setattr(config_store, "CONFIG_FILE", config_dir / "config.json")
        monkeypatch.setenv("XDG_CACHE_HOME", str(cache_dir))

    def test_no_erc20_market(self, capsys):
        ctx = MagicMock()
        pv = MagicMock()
        data = VaultData(
            vault=ADDR_1,
            chain_id=ChainId(1),
            block_number=1,
            is_latest=True,
            block_timestamp=0,
            share_decimals=18,
            asset_decimals=18,
            total_assets=0,
            total_supply=0,
            supply_cap=0,
            asset=ADDR_2,
            asset_symbol="X",
            access_manager=ADDR_1,
            price_oracle=ADDR_ORACLE,
            rewards_manager=None,
            withdraw_manager=None,
            asset_price_usd=None,
            fuses=[],
            balance_fuses=[FakeBalanceFuse(market_id=999, fuse=ADDR_1)],
            instant_fuses=[],
        )
        _print_erc20_balances(data, _read_erc20_holdings(ctx, pv, data))
        captured = capsys.readouterr()
        assert "(no ERC20_VAULT_BALANCE market)" in captured.out

    @patch("ipor_fusion.vault_data.resolve_token_symbol", return_value="USDC")
    @patch("ipor_fusion.core.oracle.price_oracle_middleware")
    @patch("ipor_fusion.vault_erc20.ERC20")
    def test_with_erc20_tokens(
        self, mock_erc20_cls, mock_oracle_cls, mock_resolve, capsys
    ):
        ctx = MagicMock()
        pv = MagicMock()
        pv.address = ADDR_1

        addr_bytes = bytes.fromhex("00" * 12 + "ab" * 20)

        mock_erc20 = MagicMock()
        mock_erc20.decimals.return_value.call.return_value = 6
        mock_erc20.balance_of.return_value.call.return_value = 1_000_000
        mock_erc20_cls.return_value = mock_erc20

        mock_price = MagicMock()
        mock_price.readable.return_value = 1.0
        mock_oracle_cls.return_value.get_asset_price.return_value.call.return_value = (
            mock_price
        )

        data = VaultData(
            vault=ADDR_1,
            chain_id=ChainId(1),
            block_number=1,
            is_latest=True,
            block_timestamp=0,
            share_decimals=18,
            asset_decimals=18,
            total_assets=0,
            total_supply=0,
            supply_cap=0,
            asset=ADDR_2,
            asset_symbol="X",
            access_manager=ADDR_1,
            price_oracle=ADDR_ORACLE,
            rewards_manager=None,
            withdraw_manager=None,
            asset_price_usd=None,
            fuses=[],
            balance_fuses=[
                FakeBalanceFuse(
                    market_id=IporFusionMarkets.ERC20_VAULT_BALANCE, fuse=ADDR_1
                )
            ],
            instant_fuses=[],
            market_substrates={IporFusionMarkets.ERC20_VAULT_BALANCE: [addr_bytes]},
        )
        _print_erc20_balances(data, _read_erc20_holdings(ctx, pv, data))
        captured = capsys.readouterr()
        assert "USDC" in captured.out
        assert "$1.00" in captured.out

    @patch("ipor_fusion.vault_data.resolve_token_symbol", return_value="?")
    @patch("ipor_fusion.core.oracle.price_oracle_middleware")
    @patch("ipor_fusion.vault_erc20.ERC20")
    def test_with_error_balances(
        self, mock_erc20_cls, mock_oracle_cls, mock_resolve, capsys
    ):
        ctx = MagicMock()
        pv = MagicMock()
        pv.address = ADDR_1

        addr_bytes = bytes.fromhex("00" * 12 + "ab" * 20)

        mock_erc20 = MagicMock()
        mock_erc20.decimals.return_value.call.side_effect = ContractRevertError("fail")
        mock_erc20.balance_of.return_value.call.side_effect = ContractRevertError(
            "fail"
        )
        mock_erc20_cls.return_value = mock_erc20
        mock_oracle_cls.return_value.get_asset_price.return_value.call.side_effect = (
            ContractRevertError("fail")
        )

        data = VaultData(
            vault=ADDR_1,
            chain_id=ChainId(1),
            block_number=1,
            is_latest=True,
            block_timestamp=0,
            share_decimals=18,
            asset_decimals=18,
            total_assets=0,
            total_supply=0,
            supply_cap=0,
            asset=ADDR_2,
            asset_symbol="X",
            access_manager=ADDR_1,
            price_oracle=ADDR_ORACLE,
            rewards_manager=None,
            withdraw_manager=None,
            asset_price_usd=None,
            fuses=[],
            balance_fuses=[
                FakeBalanceFuse(
                    market_id=IporFusionMarkets.ERC20_VAULT_BALANCE, fuse=ADDR_1
                )
            ],
            instant_fuses=[],
            market_substrates={IporFusionMarkets.ERC20_VAULT_BALANCE: [addr_bytes]},
        )
        _print_erc20_balances(data, _read_erc20_holdings(ctx, pv, data))
        captured = capsys.readouterr()
        assert "error" in captured.out

    @patch("ipor_fusion.core.oracle.price_oracle_middleware")
    def test_no_token_addrs(self, mock_oracle_cls, capsys):
        ctx = MagicMock()
        pv = MagicMock()
        pv.address = ADDR_1

        data = VaultData(
            vault=ADDR_1,
            chain_id=ChainId(1),
            block_number=1,
            is_latest=True,
            block_timestamp=0,
            share_decimals=18,
            asset_decimals=18,
            total_assets=0,
            total_supply=0,
            supply_cap=0,
            asset=ADDR_2,
            asset_symbol="X",
            access_manager=ADDR_1,
            price_oracle=ADDR_ORACLE,
            rewards_manager=None,
            withdraw_manager=None,
            asset_price_usd=None,
            fuses=[],
            balance_fuses=[
                FakeBalanceFuse(
                    market_id=IporFusionMarkets.ERC20_VAULT_BALANCE, fuse=ADDR_1
                )
            ],
            instant_fuses=[],
        )
        _print_erc20_balances(data, _read_erc20_holdings(ctx, pv, data))
        captured = capsys.readouterr()
        assert "(none)" in captured.out


class TestUnderlyingOnVault:
    """Idle-underlying reconciliation regression.

    Idle underlying held directly on the vault is part of ``totalAssets`` via
    ERC4626 base accounting, but by design it is NOT registered as an
    ``ERC20_VAULT_BALANCE`` substrate. Reconciliation must still count it in
    ``underlying_on_vault`` — otherwise it reports a false-positive delta (and a
    cascading "market storage drift" warning).

    Reproduces BASE vault 0x7743931f74157C8aC65697660102555d40D09a77 at block
    46334673, where 10 idle USDC (not yet supplied to Aave) produced a 100%
    reconciliation mismatch.
    """

    @pytest.fixture(autouse=True)
    def _tmp_config(self, tmp_path, monkeypatch):
        config_dir = tmp_path / ".fusion"
        cache_dir = tmp_path / ".cache"
        monkeypatch.setattr(config_store, "CONFIG_DIR", config_dir)
        monkeypatch.setattr(config_store, "CONFIG_FILE", config_dir / "config.json")
        monkeypatch.setenv("XDG_CACHE_HOME", str(cache_dir))

    def _make_data(self, balance_fuses, underlying_balance_on_vault=0):
        return VaultData(
            vault=ADDR_1,
            chain_id=ChainId(1),
            block_number=1,
            is_latest=True,
            block_timestamp=0,
            share_decimals=8,
            asset_decimals=6,
            total_assets=10 * 10**6,
            total_supply=10 * 10**6,
            supply_cap=0,
            asset=ADDR_2,  # the underlying (USDC stand-in)
            asset_symbol="USDC",
            access_manager=ADDR_1,
            price_oracle=ADDR_ORACLE,
            rewards_manager=None,
            withdraw_manager=None,
            asset_price_usd=1.0,
            fuses=[],
            balance_fuses=balance_fuses,
            instant_fuses=[],
            underlying_balance_on_vault=underlying_balance_on_vault,
        )

    @patch("ipor_fusion.core.oracle.price_oracle_middleware")
    def test_underlying_counted_when_erc20_market_has_no_substrate(
        self, mock_oracle_cls
    ):
        ctx = MagicMock()
        pv = MagicMock()
        pv.address = ADDR_1
        # ERC20_VAULT_BALANCE market exists but lists NO substrates (live config).
        pv.total_assets_in_market.return_value.call.return_value = 0

        data = self._make_data(
            [
                FakeBalanceFuse(
                    market_id=IporFusionMarkets.ERC20_VAULT_BALANCE, fuse=ADDR_1
                )
            ],
            underlying_balance_on_vault=10 * 10**6,
        )
        erc20 = _read_erc20_holdings(ctx, pv, data)

        assert erc20.tokens == ()
        recon = validate(data, erc20=erc20).reconciliation
        assert recon.underlying_on_vault == 10 * 10**6

    def test_underlying_counted_when_no_erc20_market(self):
        ctx = MagicMock()
        pv = MagicMock()

        # No ERC20_VAULT_BALANCE market registered at all.
        data = self._make_data(
            [FakeBalanceFuse(market_id=999, fuse=ADDR_1)],
            underlying_balance_on_vault=10 * 10**6,
        )
        erc20 = _read_erc20_holdings(ctx, pv, data)

        assert erc20 == Erc20Holdings()
        recon = validate(data, erc20=erc20).reconciliation
        assert recon.underlying_on_vault == 10 * 10**6

    @patch("ipor_fusion.core.oracle.price_oracle_middleware")
    def test_no_false_reconciliation_warning_for_idle_underlying(self, mock_oracle_cls):
        ctx = MagicMock()
        pv = MagicMock()
        pv.address = ADDR_1
        pv.total_assets_in_market.return_value.call.return_value = 0

        data = self._make_data(
            [
                FakeBalanceFuse(
                    market_id=IporFusionMarkets.ERC20_VAULT_BALANCE, fuse=ADDR_1
                )
            ],
            underlying_balance_on_vault=10 * 10**6,
        )
        erc20 = _read_erc20_holdings(ctx, pv, data)
        # Nothing is deployed to markets at this block — only idle underlying.
        health = validate(data, erc20=erc20)

        recon_warnings = [w for w in health.warnings if "totalAssets" in w]
        assert recon_warnings == []


class TestPrintSubstrates:
    @pytest.fixture(autouse=True)
    def _tmp_config(self, tmp_path, monkeypatch):
        config_dir = tmp_path / ".fusion"
        cache_dir = tmp_path / ".cache"
        monkeypatch.setattr(config_store, "CONFIG_DIR", config_dir)
        monkeypatch.setattr(config_store, "CONFIG_FILE", config_dir / "config.json")
        monkeypatch.setenv("XDG_CACHE_HOME", str(cache_dir))

    def test_no_substrates(self, capsys):
        _print_substrates(
            _snapshot(balance_fuses=[FakeBalanceFuse(market_id=1, fuse=ADDR_1)]),
            _no_name,
        )
        captured = capsys.readouterr()
        assert "(none)" in captured.out

    def test_with_substrates(self, capsys):
        addr_bytes = bytes.fromhex("00" * 12 + "ab" * 20)
        _print_substrates(
            _snapshot(
                market_substrates={7: [addr_bytes]},
                balance_fuses=[FakeBalanceFuse(market_id=7, fuse=ADDR_1)],
                token_symbols={"0x" + "ab" * 20: "WETH"},
            ),
            lambda _address: "TestContract",
        )
        captured = capsys.readouterr()
        assert "WETH" in captured.out
        assert "TestContract" in captured.out

    def test_with_morpho_substrate(self, capsys):
        raw_bytes32 = bytes.fromhex("ff" * 32)
        _print_substrates(
            _snapshot(
                market_substrates={14: [raw_bytes32]},
                balance_fuses=[FakeBalanceFuse(market_id=14, fuse=ADDR_1)],
            ),
            _no_name,
        )
        captured = capsys.readouterr()
        assert "morpho_market_id" in captured.out
        assert "[encoding error]" not in captured.out

    def test_with_encoding_error_substrate(self, capsys):
        bad_bytes = bytes.fromhex("ff" * 16)
        _print_substrates(
            _snapshot(
                market_substrates={7: [bad_bytes]},
                balance_fuses=[FakeBalanceFuse(market_id=7, fuse=ADDR_1)],
            ),
            _no_name,
        )
        captured = capsys.readouterr()
        assert "[encoding error]" in captured.out

    def test_encoding_error_includes_decoded_details(self, capsys):
        malformed_executor = bytes.fromhex(
            "01" + (8453).to_bytes(11, "big").hex() + "ab" * 20
        )
        _print_substrates(
            _snapshot(
                market_substrates={54: [malformed_executor]},
                balance_fuses=[FakeBalanceFuse(market_id=54, fuse=ADDR_1)],
            ),
            _no_name,
        )
        captured = capsys.readouterr()
        assert "[encoding error: EXECUTOR, chain_id=8453]" in captured.out


class TestPrintBalanceFusesTable:
    def test_splits_venues_and_zero_balance(self, capsys):
        def resolve_name(addr):
            return "ZeroBalanceFuse" if addr == ADDR_2 else "MorphoBalanceFuse"

        fuses = [
            FakeBalanceFuse(market_id=14, fuse=ADDR_1),
            FakeBalanceFuse(market_id=12, fuse=ADDR_2),
        ]

        _print_balance_fuses_table(
            _snapshot(balance_fuses=fuses, market_balances={14: 0, 12: 0}),
            resolve_name,
        )
        out = capsys.readouterr().out
        assert "Balance Fuses (1):" in out
        assert "Zero-Balance Fuses (1):" in out

    def test_no_zero_balance_section_when_all_venues(self, capsys):
        _print_balance_fuses_table(
            _snapshot(
                balance_fuses=[FakeBalanceFuse(market_id=14, fuse=ADDR_1)],
                market_balances={14: 0},
            ),
            lambda _address: "MorphoBalanceFuse",
        )
        out = capsys.readouterr().out
        assert "Balance Fuses (1):" in out
        assert "Zero-Balance Fuses" not in out


class TestPrintReconciliation:
    def test_within_threshold(self, capsys):
        data = VaultData(
            vault=ADDR_1,
            chain_id=ChainId(1),
            block_number=1,
            is_latest=True,
            block_timestamp=0,
            share_decimals=18,
            asset_decimals=18,
            total_assets=100 * 10**18,
            total_supply=0,
            supply_cap=0,
            asset=ADDR_2,
            asset_symbol="WETH",
            access_manager=ADDR_1,
            price_oracle=ADDR_1,
            rewards_manager=None,
            withdraw_manager=None,
            asset_price_usd=2000.0,
            fuses=[],
            balance_fuses=[],
            instant_fuses=[],
            underlying_balance_on_vault=40 * 10**18,
        )
        erc20 = Erc20Holdings(
            tokens=(holding(ADDR_2, "WETH", balance=40 * 10**18, price_usd=2000.0),),
            value_in_asset=40 * 10**18,
            value_usd=80000.0,
        )
        _print_reconciliation(data, validate(data, 60 * 10**18, erc20))
        captured = capsys.readouterr()
        assert "Balance Reconciliation:" in captured.out
        assert "Balance fuses total:" in captured.out
        assert "Underlying on vault:" in captured.out
        assert "Delta:" in captured.out
        assert "MISMATCH" not in captured.out

    def test_mismatch_over_1pct(self, capsys):
        data = VaultData(
            vault=ADDR_1,
            chain_id=ChainId(1),
            block_number=1,
            is_latest=True,
            block_timestamp=0,
            share_decimals=18,
            asset_decimals=18,
            total_assets=100 * 10**18,
            total_supply=0,
            supply_cap=0,
            asset=ADDR_2,
            asset_symbol="WETH",
            access_manager=ADDR_1,
            price_oracle=ADDR_1,
            rewards_manager=None,
            withdraw_manager=None,
            asset_price_usd=2000.0,
            fuses=[],
            balance_fuses=[],
            instant_fuses=[],
            underlying_balance_on_vault=40 * 10**18,
        )
        erc20 = Erc20Holdings(
            tokens=(holding(ADDR_2, "WETH", balance=40 * 10**18, price_usd=2000.0),),
            value_in_asset=40 * 10**18,
            value_usd=80000.0,
        )
        _print_reconciliation(data, validate(data, 80 * 10**18, erc20))
        captured = capsys.readouterr()
        assert "MISMATCH" in captured.out

    @staticmethod
    def _delta_line(capsys, total_assets: int, balance: int, delta: int) -> str:
        data = VaultData(
            vault=ADDR_1,
            chain_id=ChainId(1),
            block_number=1,
            is_latest=True,
            block_timestamp=0,
            share_decimals=18,
            asset_decimals=18,
            total_assets=total_assets,
            total_supply=0,
            supply_cap=0,
            asset=ADDR_2,
            asset_symbol="WETH",
            access_manager=ADDR_1,
            price_oracle=ADDR_1,
            rewards_manager=None,
            withdraw_manager=None,
            asset_price_usd=None,
            fuses=[],
            balance_fuses=[],
            instant_fuses=[],
        )
        validation = validate(data, balance)
        # A negative sum against zero needs fee netting over drifted caches;
        # the delta itself is what the line renders.
        validation = dataclasses.replace(
            validation,
            reconciliation=dataclasses.replace(
                validation.reconciliation, delta=Amount(delta)
            ),
        )
        _print_reconciliation(data, validation)
        (line,) = [
            line for line in capsys.readouterr().out.splitlines() if "Delta:" in line
        ]
        return line

    @pytest.mark.parametrize("delta", [2 * 10**18, -2 * 10**18])
    def test_a_delta_against_zero_total_assets_is_na(self, capsys, delta: int):
        line = self._delta_line(capsys, 0, max(delta, 0), delta)
        assert line.endswith("(n/a) !!! MISMATCH")

    def test_zero_against_zero_is_agreement(self, capsys):
        line = self._delta_line(capsys, 0, 0, 0)
        assert line.endswith("(0.00%)")

    @pytest.mark.parametrize(
        "delta,mismatch", [(99, False), (100, True), (-99, False), (-100, True)]
    )
    def test_mismatch_from_one_percent_like_the_finding(
        self, capsys, delta: int, mismatch: bool
    ):
        line = self._delta_line(capsys, 10_000, 10_000 + delta, delta)
        assert line.endswith("!!! MISMATCH") is mismatch


@pytest.mark.usefixtures("sequential_multicall")
class TestErc20BalancesNotes:
    @pytest.fixture(autouse=True)
    def _tmp_config(self, tmp_path, monkeypatch):
        config_dir = tmp_path / ".fusion"
        cache_dir = tmp_path / ".cache"
        monkeypatch.setattr(config_store, "CONFIG_DIR", config_dir)
        monkeypatch.setattr(config_store, "CONFIG_FILE", config_dir / "config.json")
        monkeypatch.setenv("XDG_CACHE_HOME", str(cache_dir))

    @patch("ipor_fusion.vault_data.resolve_token_symbol", return_value="TKN")
    @patch("ipor_fusion.core.oracle.price_oracle_middleware")
    @patch("ipor_fusion.vault_erc20.ERC20")
    def test_balance_zero_note(
        self, mock_erc20_cls, mock_oracle_cls, mock_resolve, capsys
    ):
        ctx = MagicMock()
        pv = MagicMock()
        pv.address = ADDR_1

        addr_bytes = bytes.fromhex("00" * 12 + "ab" * 20)

        mock_erc20 = MagicMock()
        mock_erc20.decimals.return_value.call.return_value = 18
        mock_erc20.balance_of.return_value.call.return_value = 0
        mock_erc20_cls.return_value = mock_erc20

        mock_price = MagicMock()
        mock_price.readable.return_value = 1.0
        mock_oracle_cls.return_value.get_asset_price.return_value.call.return_value = (
            mock_price
        )

        data = VaultData(
            vault=ADDR_1,
            chain_id=ChainId(1),
            block_number=1,
            is_latest=True,
            block_timestamp=0,
            share_decimals=18,
            asset_decimals=18,
            total_assets=0,
            total_supply=0,
            supply_cap=0,
            asset=ADDR_2,
            asset_symbol="X",
            access_manager=ADDR_1,
            price_oracle=ADDR_1,
            rewards_manager=None,
            withdraw_manager=None,
            asset_price_usd=1.0,
            fuses=[],
            balance_fuses=[
                FakeBalanceFuse(
                    market_id=IporFusionMarkets.ERC20_VAULT_BALANCE, fuse=ADDR_1
                )
            ],
            instant_fuses=[],
            market_substrates={IporFusionMarkets.ERC20_VAULT_BALANCE: [addr_bytes]},
        )
        erc20 = _read_erc20_holdings(ctx, pv, data)
        _print_erc20_balances(data, erc20)
        captured = capsys.readouterr()
        assert "balance=0" in captured.out
        assert erc20.value_in_asset == 0

    @patch("ipor_fusion.vault_data.resolve_token_symbol", return_value="WETH")
    @patch("ipor_fusion.core.oracle.price_oracle_middleware")
    @patch("ipor_fusion.vault_erc20.ERC20")
    def test_underlying_and_stale_notes(
        self, mock_erc20_cls, mock_oracle_cls, mock_resolve, capsys
    ):
        ctx = MagicMock()
        pv = MagicMock()
        pv.address = ADDR_1

        # Two substrates: underlying asset (ADDR_2) and another token
        underlying_bytes = bytes.fromhex("00" * 12 + ADDR_2[2:].lower())
        other_bytes = bytes.fromhex("00" * 12 + "cc" * 20)
        pv.total_assets_in_market.return_value.call.return_value = (
            1  # tiny cached value
        )

        mock_erc20 = MagicMock()
        mock_erc20.decimals.return_value.call.return_value = 18
        mock_erc20.balance_of.return_value.call.return_value = 10 * 10**18
        mock_erc20_cls.return_value = mock_erc20

        mock_price = MagicMock()
        mock_price.readable.return_value = 2000.0
        mock_oracle_cls.return_value.get_asset_price.return_value.call.return_value = (
            mock_price
        )

        data = VaultData(
            vault=ADDR_1,
            chain_id=ChainId(1),
            block_number=1,
            is_latest=True,
            block_timestamp=0,
            share_decimals=18,
            asset_decimals=18,
            total_assets=100 * 10**18,
            total_supply=0,
            supply_cap=0,
            asset=ADDR_2,
            asset_symbol="WETH",
            access_manager=ADDR_1,
            price_oracle=ADDR_1,
            rewards_manager=None,
            withdraw_manager=None,
            asset_price_usd=2000.0,
            fuses=[],
            balance_fuses=[
                FakeBalanceFuse(
                    market_id=IporFusionMarkets.ERC20_VAULT_BALANCE, fuse=ADDR_1
                )
            ],
            instant_fuses=[],
            market_substrates={
                IporFusionMarkets.ERC20_VAULT_BALANCE: [
                    underlying_bytes,
                    other_bytes,
                ]
            },
        )
        erc20 = _read_erc20_holdings(ctx, pv, data)
        _print_erc20_balances(data, erc20)
        captured = capsys.readouterr()
        assert "underlying asset" in captured.out
        assert "not reflected in totalAssets" in captured.out
        assert all(token.balance for token in erc20.tokens)


def _make_data(**overrides):
    defaults = {
        "vault": "0x" + "11" * 20,
        "chain_id": 1,
        "block_number": 1,
        "is_latest": True,
        "block_timestamp": 0,
        "share_decimals": 18,
        "asset_decimals": 18,
        "total_assets": 100 * 10**18,
        "total_supply": 0,
        "supply_cap": 0,
        "asset": ADDR_2,
        "vault_name": "Test Vault",
        "asset_symbol": "WETH",
        "access_manager": ADDR_1,
        "price_oracle": ADDR_1,
        "rewards_manager": None,
        "withdraw_manager": None,
        "asset_price_usd": 2000.0,
        "fuses": [],
        "balance_fuses": [],
        "instant_fuses": [],
        "dependency_graph": None,
        "lending_health": None,
    }
    defaults.update(overrides)
    return VaultData(**defaults)


class TestHealthCheck:
    def test_balanced(self, capsys):
        data = _make_data()
        _print_health_check(validate(data, 100 * 10**18))
        captured = capsys.readouterr()
        assert "0.00%" in captured.out

    def test_imbalanced(self, capsys):
        data = _make_data()
        _print_health_check(validate(data, 50 * 10**18))
        captured = capsys.readouterr()
        assert "50.00%" in captured.out

    def test_stale_cache(self, capsys):
        data = _make_data()
        erc20 = Erc20Holdings(
            value_in_asset=50 * 10**18, market_cached_value=1 * 10**18
        )
        _print_health_check(validate(data, 100 * 10**18, erc20))
        captured = capsys.readouterr()
        assert "updateMarketsBalances" in captured.out

    def test_uncovered_token(self, capsys):
        data = _make_data()
        erc20 = Erc20Holdings(
            tokens=(holding("0xabc", balance=100 * 10**18, price_usd=5.0),)
        )
        _print_health_check(validate(data, 100 * 10**18, erc20))
        captured = capsys.readouterr()
        assert "not in any balance fuse substrate" in captured.out

    def test_underlying_not_flagged(self, capsys):
        data = _make_data()
        erc20 = Erc20Holdings(tokens=(holding(ADDR_2, balance=10**18),))
        _print_health_check(validate(data, 100 * 10**18, erc20))
        captured = capsys.readouterr()
        assert "not in any" not in captured.out

    def test_no_price_feed(self, capsys):
        data = _make_data()
        erc20 = Erc20Holdings(unpriced_tokens=("0xabc (TKN)",))
        _print_health_check(validate(data, 100 * 10**18, erc20))
        captured = capsys.readouterr()
        assert "No price feed" in captured.out


def _make_lending_market(**overrides):
    defaults = {
        "protocol": "morpho",
        "market_id": 1,
        "market_name": "Morpho",
        "current_ltv": 0.5,
        "max_ltv": 0.8,
        "health_factor": 1.6,
        "total_collateral_usd": None,
        "total_debt_usd": None,
        "ltv_usage_percent": 62.5,
    }
    defaults.update(overrides)
    return LendingMarketHealth(**defaults)


class TestPrintLendingHealth:
    def test_no_lending_positions(self, capsys):
        data = _make_data()
        _print_lending_health(data)
        captured = capsys.readouterr()
        assert "no lending positions" in captured.out

    def test_orphan_morpho_health_renders_without_breakdown(self, capsys):
        m = _make_lending_market(substrate_id="ab" * 32, ltv_usage_percent=50.0)
        m.protocol = "morpho"
        data = _make_data(lending_health=VaultLendingHealth(markets=[m]))
        _print_lending_health(data)
        out = capsys.readouterr().out
        assert "Position Breakdown:" in out
        assert f"morpho market 0x{'ab' * 32}" in out
        assert "Status:        OK" in out

    def test_orphan_aave_health_renders_without_breakdown(self, capsys):
        m = _make_lending_market(health_factor=1.4, ltv_usage_percent=70.0)
        m.protocol = "aave_v3"
        m.market_id = MarketId(1)
        data = _make_data(lending_health=VaultLendingHealth(markets=[m]))
        _print_lending_health(data)
        out = capsys.readouterr().out
        assert "AAVE_V3 (1):" in out
        assert "Health Factor:" in out

    def test_euler_health_renders_under_its_sub_account(self, capsys):
        sub_account = "0x" + "3e" * 20
        m = _make_lending_market(
            protocol="euler_v2",
            market_id=MarketId(11),
            substrate_id=sub_account,
            health_factor=1.17,
        )
        data = _make_data(lending_health=VaultLendingHealth(markets=[m]))
        _print_lending_health(data)
        out = capsys.readouterr().out
        assert "EULER_V2 (11):" in out
        assert f"sub-account {sub_account}:" in out
        assert "Health Factor:" in out

    def test_orphan_health_critical_status_colored(self, capsys):
        m = _make_lending_market(health_factor=1.03)
        m.protocol = "aave_v3"
        m.market_id = MarketId(1)
        data = _make_data(lending_health=VaultLendingHealth(markets=[m]))
        _print_lending_health(data)
        assert "CRITICAL" in capsys.readouterr().out

    def test_none_ltv_shows_na(self, capsys):
        m = _make_lending_market(
            current_ltv=None,
            health_factor=None,
            ltv_usage_percent=None,
        )
        m.protocol = "aave_v3"
        m.market_id = MarketId(1)
        data = _make_data(lending_health=VaultLendingHealth(markets=[m]))
        _print_lending_health(data)
        assert "N/A" in capsys.readouterr().out

    def test_debt_without_ltv_is_not_shown_as_no_debt(self, capsys):
        m = _make_lending_market(
            current_ltv=None, health_factor=0.0, ltv_usage_percent=None
        )
        m.protocol = "aave_v3"
        m.market_id = MarketId(1)
        data = _make_data(lending_health=VaultLendingHealth(markets=[m]))
        _print_lending_health(data)
        out = capsys.readouterr().out
        assert "CRITICAL" in out
        assert "no debt" not in out


class TestHealthCheckLendingIntegration:
    def test_lending_ok_in_health_check(self, capsys):
        m = _make_lending_market(ltv_usage_percent=50.0)
        data = _make_data(lending_health=VaultLendingHealth(markets=[m]))
        _print_health_check(validate(data, 100 * 10**18))
        captured = capsys.readouterr()
        assert "morpho Morpho" in captured.out

    def test_lending_warning_in_health_check(self, capsys):
        m = _make_lending_market(health_factor=1.08)
        data = _make_data(lending_health=VaultLendingHealth(markets=[m]))
        _print_health_check(validate(data, 100 * 10**18))
        captured = capsys.readouterr()
        assert "WARNING" in captured.out

    def test_lending_critical_in_health_check(self, capsys):
        m = _make_lending_market(health_factor=1.03)
        data = _make_data(lending_health=VaultLendingHealth(markets=[m]))
        _print_health_check(validate(data, 100 * 10**18))
        captured = capsys.readouterr()
        assert "CRITICAL" in captured.out
        assert "NEAR LIQUIDATION" in captured.out

    def test_debt_without_ltv_is_critical_not_ok(self, capsys):
        m = _make_lending_market(
            current_ltv=None, ltv_usage_percent=None, health_factor=0.0
        )
        data = _make_data(lending_health=VaultLendingHealth(markets=[m]))
        _print_health_check(validate(data, 100 * 10**18))
        captured = capsys.readouterr()
        assert "CRITICAL" in captured.out
        assert "NEAR LIQUIDATION" in captured.out

    def test_lending_warning_without_usage_is_reported(self, capsys):
        m = _make_lending_market(ltv_usage_percent=None, health_factor=1.08)
        data = _make_data(lending_health=VaultLendingHealth(markets=[m]))
        _print_health_check(validate(data, 100 * 10**18))
        assert "approaching liquidation" in capsys.readouterr().out

    def test_lending_none_usage_skipped(self, capsys):
        m = _make_lending_market(ltv_usage_percent=None, health_factor=None)
        data = _make_data(lending_health=VaultLendingHealth(markets=[m]))
        _print_health_check(validate(data, 100 * 10**18))
        captured = capsys.readouterr()
        assert "morpho" not in captured.out


# ── Lending Position Breakdown ─────────────────────────────────────────


_VAULT_ADDR = to_checksum_address("0x" + "11" * 20)
_TOKEN_USDC = to_checksum_address("0x" + "22" * 20)
_TOKEN_WETH = to_checksum_address("0x" + "33" * 20)


def _morpho_breakdown(market_id: str = "ab" * 32):
    return MorphoPositionBreakdown(
        market_id=parse_morpho_market_id(market_id),
        loan_token=_TOKEN_USDC,
        collateral_token=_TOKEN_WETH,
        collateral=Amount(10 * 10**18),
        borrow_assets=Amount(5_000 * 10**6),
        supply_assets=Amount(0),
    )


def _aave_breakdown(asset=_TOKEN_USDC, supply=0, variable_debt=0, stable_debt=0):
    return AaveV3PositionBreakdown(
        asset=asset,
        a_token=to_checksum_address("0x" + "44" * 20),
        variable_debt_token=to_checksum_address("0x" + "55" * 20),
        stable_debt_token=to_checksum_address("0x" + "66" * 20),
        supply=Amount(supply),
        variable_debt=Amount(variable_debt),
        stable_debt=Amount(stable_debt),
    )


class TestPrintLendingPositionBreakdown:
    def test_no_positions_shows_no_lending(self, capsys):
        data = _make_data()
        _print_lending_health(data)
        captured = capsys.readouterr()
        assert "no lending positions" in captured.out

    @patch("ipor_fusion.vault_data.resolve_token_decimals", return_value=18)
    @patch("ipor_fusion.vault_data.resolve_token_symbol", return_value="WETH")
    def test_morpho_breakdown_renders_three_lines(self, _mock_sym, _mock_dec, capsys):
        data = _make_data(morpho_positions={14: [_morpho_breakdown()]})
        _print_lending_health(data)
        captured = capsys.readouterr()
        assert "Position Breakdown:" in captured.out
        assert "morpho market 0x" in captured.out
        assert "Collateral:" in captured.out
        assert "Borrow:" in captured.out
        assert "Supply:" in captured.out

    @patch("ipor_fusion.vault_data.resolve_token_decimals", return_value=6)
    @patch("ipor_fusion.vault_data.resolve_token_symbol", return_value="USDC")
    def test_aave_breakdown_omits_zero_stable_debt(self, _mock_sym, _mock_dec, capsys):
        data = _make_data(
            aave_positions={
                1: [_aave_breakdown(supply=100, variable_debt=50, stable_debt=0)]
            }
        )
        _print_lending_health(data)
        captured = capsys.readouterr()
        assert "asset 0x" in captured.out
        assert "Supply:" in captured.out
        assert "Variable Debt:" in captured.out
        assert "Stable Debt:" not in captured.out

    @patch("ipor_fusion.vault_data.resolve_token_decimals", return_value=6)
    @patch("ipor_fusion.vault_data.resolve_token_symbol", return_value="USDC")
    def test_aave_breakdown_includes_stable_debt_when_nonzero(
        self, _mock_sym, _mock_dec, capsys
    ):
        data = _make_data(
            aave_positions={
                1: [_aave_breakdown(supply=0, variable_debt=0, stable_debt=42)]
            }
        )
        _print_lending_health(data)
        captured = capsys.readouterr()
        assert "Stable Debt:" in captured.out


class TestInlineHealth:
    def test_index_lending_health_splits_by_protocol(self):
        morpho_m = _make_lending_market(substrate_id="ab" * 32)
        morpho_m.protocol = "morpho"
        aave_m = _make_lending_market()
        aave_m.protocol = "aave_v3"
        aave_m.market_id = MarketId(1)
        lh = VaultLendingHealth(markets=[morpho_m, aave_m])

        morpho_index, aave_index = _index_lending_health(lh)

        assert "ab" * 32 in morpho_index
        assert 1 in aave_index

    def test_index_lending_health_keys_aave_v4_by_spoke(self):
        spoke = "0x17905db0E4a3514467539956C084180616ae7B8d"
        v4 = _make_lending_market(protocol="aave_v4", market_id=49, substrate_id=spoke)

        _, aave_index = _index_lending_health(VaultLendingHealth(markets=[v4]))

        assert aave_index == {spoke: v4}

    def test_aave_v4_health_rendered_per_spoke(self, capsys):
        spoke = "0x17905db0E4a3514467539956C084180616ae7B8d"
        v4 = _make_lending_market(
            protocol="aave_v4",
            market_id=49,
            market_name="AAVE_V4",
            substrate_id=spoke,
            health_factor=1.4681,
        )
        data = _make_data(lending_health=VaultLendingHealth(markets=[v4]))

        _print_lending_health(data)

        out = capsys.readouterr().out
        assert f"spoke {spoke}:" in out
        assert "Health Factor: 1.4681" in out

    def test_index_lending_health_handles_none(self):
        morpho_index, aave_index = _index_lending_health(None)
        assert not morpho_index
        assert not aave_index

    def test_health_lines_ok_no_color(self, capsys):
        m = _make_lending_market(ltv_usage_percent=50.0, health_factor=1.6)
        _print_health_lines(m, indent="    ")
        out = capsys.readouterr().out
        assert "LTV:" in out
        assert "Health Factor: 1.6000" in out
        assert "Status:        OK" in out

    def test_health_lines_warning_yellow(self, capsys):
        m = _make_lending_market(health_factor=1.08)
        _print_health_lines(m, indent="    ")
        out = capsys.readouterr().out
        assert "WARNING" in out

    def test_health_lines_critical_red(self, capsys):
        m = _make_lending_market(health_factor=1.03)
        _print_health_lines(m, indent="    ")
        out = capsys.readouterr().out
        assert "CRITICAL" in out

    def test_morpho_market_renders_inline_health(self, capsys):
        market = _make_lending_market(substrate_id="ab" * 32, ltv_usage_percent=50.0)
        market.protocol = "morpho"
        data = _make_data(
            lending_health=VaultLendingHealth(markets=[market]),
            morpho_positions={14: [_morpho_breakdown(market_id="ab" * 32)]},
            token_symbols={_TOKEN_USDC.lower(): "USDC", _TOKEN_WETH.lower(): "WETH"},
            token_decimals={_TOKEN_USDC.lower(): 6, _TOKEN_WETH.lower(): 18},
        )
        _print_lending_health(data)
        out = capsys.readouterr().out
        # Per-substrate header lists the token pair
        assert f"morpho market 0x{'ab' * 32} (WETH/USDC)" in out
        # Inline health below breakdown
        assert "Collateral:" in out
        assert "Borrow:" in out
        assert "Supply:" in out
        assert "Health Factor:" in out
        assert "Status:" in out

    def test_aave_market_renders_inline_health_after_assets(self, capsys):
        market = _make_lending_market(ltv_usage_percent=70.0, health_factor=1.4)
        market.protocol = "aave_v3"
        market.market_id = MarketId(1)
        data = _make_data(
            lending_health=VaultLendingHealth(markets=[market]),
            aave_positions={1: [_aave_breakdown(supply=100, variable_debt=50)]},
        )
        _print_lending_health(data)
        out = capsys.readouterr().out
        assert "asset 0x" in out
        # Health appears once for the aggregated Aave market
        assert out.count("Health Factor:") == 1
        assert out.count("LTV:") == 1


# ── vault_data Aave / Morpho substrate collectors and fetchers ──────


class TestFetcherCollectors:
    def test_collect_morpho_substrates_filters_non_morpho(self):
        morpho_id = bytes.fromhex("aa" * 32)
        out = _collect_morpho_substrates(
            {14: [morpho_id], 1: [bytes.fromhex("bb" * 32)]}
        )
        assert 14 in out and 1 not in out
        assert len(out[14]) == 1

    @patch("ipor_fusion.vault_data.resolve_token_decimals", return_value=18)
    @patch("ipor_fusion.vault_data.resolve_token_symbol", return_value="WETH")
    @patch("ipor_fusion.vault_data.resolve_token_decimals", return_value=18)
    @patch("ipor_fusion.vault_data.resolve_token_symbol", return_value="WETH")
    def test_collected_morpho_id_renders_with_one_prefix(
        self, _sym, _dec, _view_sym, _view_dec, capsys
    ):
        (market_id,) = _collect_morpho_substrates({14: [bytes.fromhex("ab" * 32)]})[14]
        breakdown = MorphoPositionBreakdown(
            market_id=market_id,
            loan_token=_TOKEN_USDC,
            collateral_token=_TOKEN_WETH,
            collateral=Amount(0),
            borrow_assets=Amount(0),
            supply_assets=Amount(0),
        )
        data = _make_data(morpho_positions={14: [breakdown]})
        (entry,) = _morpho_breakdown_json(data, [breakdown])
        assert entry["morpho_market_id"] == "0x" + "ab" * 32
        _print_lending_health(data)
        out = capsys.readouterr().out
        assert f"morpho market 0x{'ab' * 32} " in out
        assert "0x0x" not in out

    def test_collect_morpho_substrates_skips_wrong_length(self):
        bad = bytes.fromhex("aa" * 16)  # wrong length
        out = _collect_morpho_substrates({14: [bad]})
        assert not out

    def test_collect_aave_substrate_assets_returns_addresses(self):
        # Aave substrate = zero-padded address (12 zero bytes + 20 address bytes)
        addr_bytes = bytes(12) + bytes.fromhex("22" * 20)
        out = _collect_aave_substrate_assets({1: [addr_bytes]})
        assert 1 in out
        assert out[1] == [to_checksum_address("0x" + "22" * 20)]

    def test_collect_aave_substrate_assets_filters_non_aave(self):
        addr_bytes = bytes(12) + bytes.fromhex("22" * 20)
        out = _collect_aave_substrate_assets({14: [addr_bytes]})
        assert not out


_AAVE_POOLS = {
    IporFusionMarkets.AAVE_V3: to_checksum_address("0x" + "a1" * 20),
    IporFusionMarkets.AAVE_V3_LIDO: to_checksum_address("0x" + "a2" * 20),
    IporFusionMarkets.SPARK_LEND: to_checksum_address("0x" + "a3" * 20),
}


class TestFetchAavePools:
    _FUSES = {
        IporFusionMarkets.AAVE_V3: to_checksum_address("0x" + "f1" * 20),
        IporFusionMarkets.AAVE_V3_LIDO: to_checksum_address("0x" + "f2" * 20),
        IporFusionMarkets.SPARK_LEND: to_checksum_address("0x" + "f3" * 20),
        IporFusionMarkets.MORPHO: to_checksum_address("0x" + "f4" * 20),
    }

    def _balance_fuses(self) -> list[BalanceFuse]:
        return [
            BalanceFuse(market_id=MarketId(mid), fuse=fuse)
            for mid, fuse in self._FUSES.items()
        ]

    _PROVIDER_SELECTOR = function_signature_to_4byte_selector(
        "AAVE_V3_POOL_ADDRESSES_PROVIDER()"
    )
    _GET_POOL_SELECTOR = function_signature_to_4byte_selector("getPool()")

    def _ctx(self, bad_fuses: dict[str, bytes | Exception]) -> MagicMock:
        """Each Aave fuse names its own provider; each provider answers with
        its market's pool. `bad_fuses` overrides a fuse's getter response."""
        provider_of = {
            fuse: to_checksum_address("0x" + "e" * 39 + str(i))
            for i, fuse in enumerate(self._FUSES.values())
        }
        pool_of = {
            provider_of[self._FUSES[mid]]: pool for mid, pool in _AAVE_POOLS.items()
        }

        def handler(to: str, data: bytes) -> bytes:
            if data == self._PROVIDER_SELECTOR:
                bad = bad_fuses.get(to)
                if isinstance(bad, Exception):
                    raise bad
                return (
                    bad if bad is not None else encode(["address"], [provider_of[to]])
                )
            assert data == self._GET_POOL_SELECTOR
            return encode(["address"], [pool_of[to]])

        ctx = MagicMock()
        ctx.call.side_effect = multicall_aware(handler)
        return ctx

    def test_maps_each_aave_market_to_its_fuse_pool(self):
        ctx = self._ctx({})

        result = _fetch_aave_pools(ctx, self._balance_fuses())

        assert result == _AAVE_POOLS
        # Providers, then pools: one Multicall3 round trip per stage, and the
        # Morpho fuse is never probed.
        assert ctx.call.call_count == 2
        (_to, data), _ = ctx.call.call_args_list[0]
        probed = {target for target, _cd in decode_aggregate3(data)}
        assert self._FUSES[IporFusionMarkets.MORPHO] not in probed

    def test_drops_markets_whose_fuse_does_not_resolve(self):
        # Aave V3 Prime's fuse reverts; SparkLend's answers with no data.
        ctx = self._ctx(
            {
                self._FUSES[IporFusionMarkets.AAVE_V3_LIDO]: ContractRevertError("x"),
                self._FUSES[IporFusionMarkets.SPARK_LEND]: b"",
            }
        )

        result = _fetch_aave_pools(ctx, self._balance_fuses())

        assert result == {
            IporFusionMarkets.AAVE_V3: _AAVE_POOLS[IporFusionMarkets.AAVE_V3]
        }

    def test_no_aave_market_skips_the_rpc(self):
        ctx = MagicMock()
        morpho_only = [
            BalanceFuse(
                market_id=IporFusionMarkets.MORPHO,
                fuse=self._FUSES[IporFusionMarkets.MORPHO],
            )
        ]

        assert _fetch_aave_pools(ctx, morpho_only) == {}
        ctx.call.assert_not_called()


class TestFetchAavePositions:
    _ASSET_SUBSTRATE = bytes(12) + bytes.fromhex("22" * 20)

    @patch("ipor_fusion.vault_positions.AaveV3Reader")
    def test_returns_none_when_no_pool_resolved(self, mock_reader_cls):
        with ThreadPoolExecutor() as pool:
            result = _fetch_aave_positions(
                MagicMock(), pool, _VAULT_ADDR, {}, {1: [self._ASSET_SUBSTRATE]}, []
            )
        assert result is None
        mock_reader_cls.assert_not_called()

    @patch("ipor_fusion.vault_positions.AaveV3Reader")
    def test_returns_none_when_no_aave_substrates(self, _mock_reader_cls):
        with ThreadPoolExecutor() as pool:
            result = _fetch_aave_positions(
                MagicMock(), pool, _VAULT_ADDR, _AAVE_POOLS, {}, []
            )
        assert result is None

    @patch("ipor_fusion.vault_positions.AaveV3Reader")
    def test_drops_empty_breakdowns(self, mock_reader_cls):
        mock_reader = MagicMock()
        mock_reader.read_position_breakdowns.return_value = [
            _aave_breakdown(supply=0, variable_debt=0, stable_debt=0)
        ]
        mock_reader_cls.return_value = mock_reader

        with ThreadPoolExecutor() as pool:
            result = _fetch_aave_positions(
                MagicMock(),
                pool,
                _VAULT_ADDR,
                _AAVE_POOLS,
                {1: [self._ASSET_SUBSTRATE]},
                [],
            )
        assert result is None

    @patch("ipor_fusion.vault_positions.AaveV3Reader")
    def test_returns_breakdowns_for_active_positions(self, mock_reader_cls):
        mock_reader = MagicMock()
        mock_reader.read_position_breakdowns.return_value = [_aave_breakdown(supply=42)]
        mock_reader_cls.return_value = mock_reader

        with ThreadPoolExecutor() as pool:
            result = _fetch_aave_positions(
                MagicMock(),
                pool,
                _VAULT_ADDR,
                _AAVE_POOLS,
                {1: [self._ASSET_SUBSTRATE]},
                [],
            )
        assert result == {1: [_aave_breakdown(supply=42)]}

    @patch("ipor_fusion.vault_positions.AaveV3Reader")
    def test_a_market_the_node_refuses_is_reported(self, mock_reader_cls):
        """Its positions are unknown, which an absent market would hide."""

        def reader(aave_pool):
            refused = aave_pool == _AAVE_POOLS[1]
            return MagicMock(
                read_position_breakdowns=MagicMock(
                    side_effect=RpcResponseError("rate limited", -32005)
                    if refused
                    else None,
                    return_value=[_aave_breakdown(supply=42)],
                )
            )

        mock_reader_cls.side_effect = reader
        other = next(mid for mid in _AAVE_POOLS if mid != 1)
        failed: list[str] = []
        with ThreadPoolExecutor() as pool:
            result = _fetch_aave_positions(
                MagicMock(),
                pool,
                _VAULT_ADDR,
                _AAVE_POOLS,
                {mid: [self._ASSET_SUBSTRATE] for mid in (1, other)},
                failed,
            )
        assert result == {other: [_aave_breakdown(supply=42)]}
        assert failed == ["aave_positions: market 1"]

    @patch("ipor_fusion.vault_positions.AaveV3Reader")
    def test_reads_each_market_from_its_own_pool(self, mock_reader_cls):
        """Markets granting the same assets still hold separate positions: each
        breakdown comes from that market's Pool, never another market's."""
        supply_in_pool = {pool: i for i, pool in enumerate(_AAVE_POOLS.values(), 1)}
        mock_reader_cls.side_effect = lambda aave_pool: MagicMock(
            read_position_breakdowns=MagicMock(
                return_value=[_aave_breakdown(supply=supply_in_pool[aave_pool])]
            )
        )

        with ThreadPoolExecutor() as pool:
            result = _fetch_aave_positions(
                MagicMock(),
                pool,
                _VAULT_ADDR,
                _AAVE_POOLS,
                {mid: [self._ASSET_SUBSTRATE] for mid in _AAVE_POOLS},
                [],
            )

        assert result == {
            mid: [_aave_breakdown(supply=supply_in_pool[aave_pool])]
            for mid, aave_pool in _AAVE_POOLS.items()
        }


class TestFetchMorphoPositions:
    @patch("ipor_fusion.vault_positions.MorphoReader")
    def test_returns_none_when_no_morpho_substrates(self, _mock_reader_cls):
        result = _fetch_morpho_positions(MagicMock(), _VAULT_ADDR, {}, [])
        assert result is None

    @patch("ipor_fusion.vault_positions.MorphoReader")
    def test_returns_breakdowns_for_morpho_substrates(self, mock_reader_cls):
        mock_reader = MagicMock()
        mock_reader.read_position_breakdowns.return_value = [_morpho_breakdown()]
        mock_reader_cls.return_value = mock_reader

        ctx = MagicMock()
        ctx.chain_id = 42161
        morpho_sub = bytes.fromhex("ab" * 32)
        unread: list[str] = []
        result = _fetch_morpho_positions(ctx, _VAULT_ADDR, {14: [morpho_sub]}, unread)
        assert result == {14: [_morpho_breakdown()]}
        assert unread == []
        # Arbitrum has its own Morpho deployment — never the Ethereum address.
        mock_reader_cls.assert_called_once_with(MORPHO_BLUE_ADDRESSES[42161])

    @patch("ipor_fusion.vault_positions.MorphoReader")
    def test_a_failed_substrate_is_named_and_the_rest_kept(self, mock_reader_cls):
        good, bad, other = (bytes.fromhex(h * 32) for h in ("ab", "cd", "ef"))
        mock_reader_cls.return_value.read_position_breakdowns.return_value = [
            _morpho_breakdown(),
            None,
            _morpho_breakdown(),
        ]
        ctx = MagicMock()
        ctx.chain_id = 42161
        unread: list[str] = []
        result = _fetch_morpho_positions(
            ctx, _VAULT_ADDR, {14: [good, bad, other]}, unread
        )
        assert result == {14: [_morpho_breakdown(), _morpho_breakdown()]}
        assert unread == [f"Morpho position in market 0x{'cd' * 32}"]
        # One batch for every substrate, in order.
        (_ctx, market_ids, _vault), _ = (
            mock_reader_cls.return_value.read_position_breakdowns.call_args
        )
        assert market_ids == [f"0x{h * 32}" for h in ("ab", "cd", "ef")]

    @patch("ipor_fusion.vault_positions.MorphoReader")
    def test_a_transport_error_leaves_every_substrate_unread(self, mock_reader_cls):
        mock_reader_cls.return_value.read_position_breakdowns.side_effect = (
            RpcResponseError("rate limited", -32000)
        )
        ctx = MagicMock()
        ctx.chain_id = 42161
        unread: list[str] = []
        subs = [bytes.fromhex("ab" * 32), bytes.fromhex("cd" * 32)]
        result = _fetch_morpho_positions(ctx, _VAULT_ADDR, {14: subs}, unread)
        assert result is None
        assert unread == [f"Morpho position in market 0x{h * 32}" for h in ("ab", "cd")]


class TestBreakdownTokenPrices:
    def test_collect_addresses_unions_morpho_and_aave(self):
        morpho = {14: [_morpho_breakdown()]}
        aave = {1: [_aave_breakdown(asset=_TOKEN_WETH)]}
        addrs = _collect_breakdown_token_addresses(morpho, aave)
        # morpho contributes loan_token + collateral_token
        assert _TOKEN_USDC in addrs
        assert _TOKEN_WETH in addrs

    def test_collect_addresses_handles_none(self):
        assert _collect_breakdown_token_addresses(None, None) == set()

    def test_fetch_prices_returns_none_for_empty_set(self):
        ctx = MagicMock()
        failed: list[str] = []
        assert _fetch_breakdown_token_prices(ctx, MagicMock(), set(), failed) is None
        assert failed == []
        ctx.call.assert_not_called()

    def test_fetch_prices_keys_lowercase_and_skips_unknown(self):
        oracle_addr = to_checksum_address("0x" + "0c" * 20)

        def handler(_to: str, data: bytes) -> bytes:
            (asset,) = decode(["address"], data[4:])
            if to_checksum_address(asset) == _TOKEN_WETH:
                raise ContractRevertError("no source")
            return encode(["uint256", "uint256"], [123456, 2])

        ctx = MagicMock()
        ctx.call.side_effect = multicall_aware(handler)
        oracle = PriceOracleMiddleware(oracle_addr)

        failed: list[str] = []
        result = _fetch_breakdown_token_prices(
            ctx, oracle, {_TOKEN_USDC, _TOKEN_WETH}, failed
        )

        assert failed == []
        assert result == {_TOKEN_USDC.lower(): 1234.56}
        assert ctx.call.call_count == 1


class TestBreakdownAmountJson:
    def _data(self, prices: dict | None) -> Any:
        return _snapshot(
            token_symbols={_TOKEN_USDC.lower(): "USDC"},
            token_decimals={_TOKEN_USDC.lower(): 6},
            token_prices_usd=prices,
        )

    def test_includes_symbol_decimals_formatted_and_usd(self):
        from ipor_fusion.vault_info import _build_breakdown_amount_json

        data = self._data({_TOKEN_USDC.lower(): 1.0})
        entry = _build_breakdown_amount_json(data, 1_000_000, _TOKEN_USDC)
        assert entry["raw"] == 1_000_000
        assert entry["token"] == _TOKEN_USDC
        assert entry["symbol"] == "USDC"
        assert entry["decimals"] == 6
        assert entry["formatted"] == "1.0"
        assert entry["usd"] == 1.0

    def test_omits_usd_when_no_price(self):
        from ipor_fusion.vault_info import _build_breakdown_amount_json

        entry = _build_breakdown_amount_json(self._data(None), 1_000_000, _TOKEN_USDC)
        assert "usd" not in entry
        assert entry["formatted"] == "1.0"


class TestFormatTokenAmountUsd:
    def _data(self, prices: dict | None) -> Any:
        return _snapshot(
            token_symbols={_TOKEN_USDC.lower(): "USDC"},
            token_decimals={_TOKEN_USDC.lower(): 6},
            token_prices_usd=prices,
        )

    def test_appends_usd_when_price_known(self):
        from ipor_fusion.cli.vault_markets_view import _format_token_amount

        out = _format_token_amount(
            self._data({_TOKEN_USDC.lower(): 1.0}), 1_000_000, _TOKEN_USDC
        )
        assert "1.0 USDC" in out
        assert "$1.00" in out

    def test_no_usd_suffix_when_price_missing(self):
        from ipor_fusion.cli.vault_markets_view import _format_token_amount

        out = _format_token_amount(self._data({}), 1_000_000, _TOKEN_USDC)
        assert "$" not in out


class TestPrintPendingRequests:
    def test_no_withdraw_manager_data(self, capsys):
        data = _make_data()
        _print_pending_requests(data)
        captured = capsys.readouterr()
        assert captured.out == ""

    def test_empty_pending_requests(self, capsys):
        data = _make_data(
            withdraw_manager=ADDR_1,
            withdraw_manager_data=WithdrawManagerData(
                withdraw_window=86400,
                request_fee=0,
                withdraw_fee=0,
                shares_to_release=0,
                last_release_funds_timestamp=0,
                pending_requests=[],
            ),
        )
        _print_pending_requests(data)
        captured = capsys.readouterr()
        assert "Pending requests: (none)" in captured.out


class TestPrintFuseSection:
    """Single unified renderer used by both Fuses and Instant Withdrawal
    Fuses. Dedupes by address, reports a Registrations column, and surfaces
    duplicate registrations in the section header."""

    def test_renders_market_label_and_substrate_count(self, capsys):
        addr = ADDR_1
        _print_fuse_section(
            "Fuses",
            [addr],
            fuse_markets={addr: IporFusionMarkets.MORPHO},
            market_substrates={IporFusionMarkets.MORPHO: [b"\x11" * 32, b"\x22" * 32]},
            resolve_name=lambda _address: "MorphoSupplyFuse",
        )
        captured = capsys.readouterr()
        assert "Fuses (1 unique)" in captured.out
        assert "MORPHO" in captured.out
        assert addr in captured.out
        assert "Substrates" in captured.out
        # Substrate count comes from market_substrates, not from registrations
        assert "  2  " in captured.out or "2\n" in captured.out

    def test_renders_question_mark_without_fuse_markets(self, capsys):
        _print_fuse_section(
            "Fuses",
            [ADDR_1],
            fuse_markets=None,
            market_substrates=None,
            resolve_name=lambda _address: "UnknownFuse",
        )
        captured = capsys.readouterr()
        assert "?" in captured.out

    def test_dedupes_repeated_fuse_address(self, capsys):
        addr = ADDR_1
        _print_fuse_section(
            "Instant Withdrawal Fuses",
            [addr, addr, addr],
            fuse_markets={addr: IporFusionMarkets.MORPHO},
            market_substrates={IporFusionMarkets.MORPHO: [b"\x11" * 32] * 3},
            resolve_name=lambda _address: "MorphoSupplyFuse",
        )
        captured = capsys.readouterr()
        assert "1 unique / 3 registrations" in captured.out
        assert captured.out.count(addr) == 1

    def test_no_registrations_suffix_when_unique(self, capsys):
        _print_fuse_section(
            "Fuses",
            [ADDR_1, ADDR_2],
            fuse_markets=None,
            market_substrates=None,
            resolve_name=lambda _address: "MorphoSupplyFuse",
        )
        captured = capsys.readouterr()
        assert "registrations" not in captured.out
        assert "2 unique" in captured.out

    def test_empty_input(self, capsys):
        _print_fuse_section(
            "Instant Withdrawal Fuses",
            [],
            fuse_markets=None,
            market_substrates=None,
            resolve_name=_no_name,
        )
        captured = capsys.readouterr()
        assert "(none)" in captured.out


class TestFuseMarketIdCall:
    """MARKET_ID() of every registered fuse, read in one batch, lets the CLI
    detect orphan markets (action fuses without a matching balance fuse)."""

    @staticmethod
    def _read(response: bytes | Exception) -> int | None:
        def handler(_to: str, _data: bytes) -> bytes:
            if isinstance(response, Exception):
                raise response
            return response

        ctx = MagicMock()
        ctx.call.side_effect = multicall_aware(handler)
        (result,) = Multicall3(ctx).try_aggregate([_fuse_market_id_call(ADDR_1)])
        return result

    def test_returns_decoded_uint256(self):
        assert self._read(encode(["uint256"], [14])) == 14

    def test_returns_none_on_revert(self):
        assert self._read(ContractRevertError("execution reverted")) is None

    def test_returns_none_on_empty_response(self):
        assert self._read(b"") is None

    def test_returns_none_on_undecodable_response(self):
        assert self._read(b"\x00\x01") is None  # too short for uint256


class TestPartitionBalanceFuses:
    def test_splits_venues_and_zero_balance(self):
        entries = [
            {"market_id": 14, "contract": "MorphoBalanceFuse"},
            {"market_id": 12, "contract": "ZeroBalanceFuse"},
            {"market_id": 1, "contract": "AaveV3BalanceFuse"},
            {"market_id": 19, "contract": "ZeroBalanceFuse"},
        ]
        venues, zero_balance = _partition_balance_fuses(entries)
        assert [e["market_id"] for e in venues] == [14, 1]
        assert [e["market_id"] for e in zero_balance] == [12, 19]

    def test_all_venues_when_no_capability(self):
        entries = [
            {"market_id": 14, "contract": "MorphoBalanceFuse"},
            {"market_id": 7, "contract": "ERC20BalanceFuse"},
        ]
        venues, zero_balance = _partition_balance_fuses(entries)
        assert venues == entries
        assert zero_balance == []

    def test_unknown_contract_is_venue(self):
        venues, zero_balance = _partition_balance_fuses(
            [{"market_id": 1, "contract": "?"}]
        )
        assert len(venues) == 1
        assert zero_balance == []


def _fee_vault_data(**overrides) -> VaultData:
    """Minimal VaultData for exercising the fees JSON builder."""
    base = {
        "vault": "0x" + "11" * 20,
        "chain_id": 1,
        "block_number": 1,
        "is_latest": True,
        "block_timestamp": 0,
        "share_decimals": 18,
        "asset_decimals": 6,
        "total_assets": 0,
        "total_supply": 0,
        "supply_cap": 0,
        "asset": ADDR_2,
        "asset_symbol": "USDC",
        "access_manager": ADDR_1,
        "price_oracle": ADDR_ORACLE,
        "rewards_manager": None,
        "withdraw_manager": None,
        "asset_price_usd": None,
        "fuses": [],
        "balance_fuses": [],
        "instant_fuses": [],
    }
    return VaultData(**{**base, **overrides})


class TestBuildFeesJson:
    def test_returns_none_without_fee_data(self):
        assert _build_fees_json(_fee_vault_data()) is None

    def test_exit_fees_are_null_without_a_withdraw_manager(self):
        # Every key stays present so a consumer can tell "no withdraw manager"
        # from "the field was never emitted".
        fees = _build_fees_json(_fee_vault_data(fee_data=FeeData()))
        assert fees is not None
        assert fees["request_fee_percent"] is None
        assert fees["withdraw_fee_wad"] is None
        assert "request_fee_percent_note" in fees

    def test_unsupported_getters_degrade_to_null(self):
        # Old FeeManagers revert on getDepositFee / the high-water mark; the
        # fetcher turns that into None and the section must still build.
        fees = _build_fees_json(
            _fee_vault_data(fee_data=FeeData(performance_fee_vault_bps=1000))
        )
        assert fees is not None
        assert fees["deposit_fee_percent"] is None
        assert fees["high_water_mark"] is None
        assert fees["performance_fee_percent"] == 10.0

    def test_percent_scales(self):
        # WAD (1e18 = 100%) and 2-decimals basis (10000 = 100%) both land on
        # the same percent unit — the trap this section has to get right.
        fees = _build_fees_json(
            _fee_vault_data(
                fee_data=FeeData(
                    deposit_fee_wad=5 * 10**15,
                    performance_fee_vault_bps=1250,
                    management_fee_vault_bps=50,
                ),
                withdraw_manager_data=WithdrawManagerData(
                    withdraw_window=0,
                    request_fee=10**15,
                    withdraw_fee=2 * 10**15,
                    shares_to_release=0,
                    last_release_funds_timestamp=0,
                    pending_requests=[],
                ),
            )
        )
        assert fees is not None
        assert fees["deposit_fee_percent"] == 0.5
        assert fees["request_fee_percent"] == 0.1
        assert fees["withdraw_fee_percent"] == 0.2
        assert fees["performance_fee_percent"] == 12.5
        assert fees["management_fee_percent"] == 0.5

    def test_failed_exit_fee_read_is_null_not_zero(self):
        # A fee that is genuinely not charged reads 0; an unreadable one must
        # read null, or "free exit" and "unknown" become indistinguishable.
        fees = _build_fees_json(
            _fee_vault_data(
                fee_data=FeeData(),
                withdraw_manager_data=WithdrawManagerData(
                    withdraw_window=0,
                    request_fee=None,
                    withdraw_fee=0,
                    shares_to_release=0,
                    last_release_funds_timestamp=0,
                    pending_requests=[],
                ),
            )
        )
        assert fees is not None
        assert fees["request_fee_percent"] is None
        assert fees["request_fee_wad"] is None
        assert fees["withdraw_fee_percent"] == 0.0

    def test_recipient_shares_leave_the_dao_remainder(self):
        # FeeManager.sol computes totalFee = daoFee + sum(recipients), and
        # getPerformanceFeeRecipients() excludes the DAO — so the named
        # shares must fall short of the total by exactly the DAO's cut.
        fees = _build_fees_json(
            _fee_vault_data(
                fee_data=FeeData(
                    performance_fee_manager_bps=1000,
                    performance_fee_recipients=[
                        RecipientFee(recipient=ADDR_1, fee_value=600),
                        RecipientFee(recipient=ADDR_2, fee_value=200),
                    ],
                )
            )
        )
        assert fees is not None
        recipients = fees["performance_fee_recipients"]
        assert recipients is not None
        named = sum(r["fee_percent"] for r in recipients)
        assert named == 8.0
        total = fees["performance_fee_manager_percent"]
        assert total is not None
        assert total == 10.0
        assert named < total

    def test_unrealized_fee_gets_usd_when_price_known(self):
        fees = _build_fees_json(
            _fee_vault_data(
                asset_price_usd=2.0,
                fee_data=FeeData(unrealized_management_fee=3 * 10**6),
            )
        )
        assert fees is not None
        unrealized = fees["unrealized_management_fee"]
        assert unrealized is not None
        assert unrealized.get("usd") == 6.0


class TestPrintFees:
    def test_no_output_without_fee_data(self, capsys):
        _print_fees(_fee_vault_data())
        assert capsys.readouterr().out == ""

    def test_tiny_fee_is_not_shown_as_zero(self, capsys):
        # 1e12 WAD is 0.0001% — below that, four decimals would print
        # 0.0000% and a real fee would look like no fee at all.
        _print_fees(_fee_vault_data(fee_data=FeeData(deposit_fee_wad=10**11)))
        out = capsys.readouterr().out
        assert "Onboarding Contribution (depositFee): <0.0001%" in out

    def test_smallest_possible_fee_is_not_shown_as_zero(self, capsys):
        # 1 wei of WAD is absurd but representable; the percent conversion
        # must not round it away, or "<0.0001%" degrades back to "0.0000%".
        _print_fees(_fee_vault_data(fee_data=FeeData(deposit_fee_wad=1)))
        out = capsys.readouterr().out
        assert "Onboarding Contribution (depositFee): <0.0001%" in out

    def test_zero_fee_still_reads_zero(self, capsys):
        _print_fees(_fee_vault_data(fee_data=FeeData(deposit_fee_wad=0)))
        out = capsys.readouterr().out
        assert "Onboarding Contribution (depositFee): 0.0000%" in out

    def test_never_updated_high_water_mark_says_so(self, capsys):
        _print_fees(
            _fee_vault_data(
                fee_data=FeeData(
                    high_water_mark=HighWaterMarkPerformanceFee(
                        high_water_mark=10**18, last_update=0, update_interval=86400
                    )
                )
            )
        )
        assert "(never updated)" in capsys.readouterr().out

    @pytest.mark.parametrize(
        ("asset_decimals", "scale", "assets", "rate"),
        [
            (6, 1, 1_020_000, "1.02"),
            (6, 10**12, 1_020_000, "1.02"),
            (18, 1, 1_020_000 * 10**12, "1.02"),
            (18, 10**12, 1_020_000 * 10**12, "1.02"),
            (8, 10**12, 100_158_078, "1.00158"),
            (0, 1, 3, "3.0"),
            (0, 10**12, 3, "3.5"),
            (2, 10**12, 102, "1.025"),
        ],
    )
    def test_high_water_mark_reads_in_assets_whatever_the_scale(
        self, capsys, asset_decimals, scale, assets, rate
    ):
        # The scaled mark carries digits below one asset unit: they show when the
        # asset has fewer than six decimals.
        stored = assets * scale + scale // 2
        data = _fee_vault_data(
            asset_decimals=asset_decimals,
            fee_data=FeeData(
                high_water_mark=HighWaterMarkPerformanceFee(
                    high_water_mark=stored, last_update=0, update_interval=86400
                ),
                high_water_mark_scale=scale,
            ),
        )
        _print_fees(data)
        out = capsys.readouterr().out
        assert f"high-water mark: {rate} {data.asset_symbol} per share" in out
        fees = _build_fees_json(data)
        assert fees is not None
        assert fees["high_water_mark"] is not None
        assert fees["high_water_mark"]["high_water_mark"] == stored
        assert fees["high_water_mark"]["high_water_mark_scale"] == scale
        assert fees["high_water_mark"]["assets_per_share"] == rate

    def test_flags_vault_feemanager_drift(self, capsys):
        # The vault charges what its own fee data says; a FeeManager total
        # that disagrees is a misconfiguration and must be visible.
        _print_fees(
            _fee_vault_data(
                fee_data=FeeData(
                    performance_fee_vault_bps=1000, performance_fee_manager_bps=1500
                )
            )
        )
        out = capsys.readouterr().out
        # The headline is the vault's own value - what a depositor actually
        # pays - and the FeeManager's disagreeing value must be shown too, or
        # the reader cannot tell how far apart the two configurations are.
        assert "Performance Fee: 10.0000%" in out
        assert "(FeeManager total: 15.0000% - MISMATCH)" in out

    def test_no_drift_flag_when_vault_value_is_unknown(self, capsys):
        # A failed vault-side read is not configuration drift; flagging it
        # would report a partial fetch as a misconfiguration.
        _print_fees(
            _fee_vault_data(
                fee_data=FeeData(
                    performance_fee_vault_bps=None, performance_fee_manager_bps=1500
                )
            )
        )
        out = capsys.readouterr().out
        assert "Performance Fee: N/A" in out
        assert "MISMATCH" not in out

    def test_quiet_when_totals_agree(self, capsys):
        _print_fees(
            _fee_vault_data(
                fee_data=FeeData(
                    performance_fee_vault_bps=1000, performance_fee_manager_bps=1000
                )
            )
        )
        assert "MISMATCH" not in capsys.readouterr().out


@pytest.mark.usefixtures("sequential_multicall")
class TestFetchFeeData:
    def test_no_fee_account_skips_the_fee_manager_hop(self):
        vault = MagicMock()
        vault.get_performance_fee_data.return_value.call.return_value = None
        vault.get_management_fee_data.return_value.call.return_value = None
        vault.get_unrealized_management_fee.return_value.call.return_value = 7
        result = _fetch_fee_data(MagicMock(), vault, [])
        assert result.fee_manager is None
        assert result.deposit_fee_wad is None
        assert result.unrealized_management_fee == 7

    @pytest.mark.parametrize(
        "error",
        [
            EmptyCallResultError("eth_call returned no data"),
            DecodingError("Tried to read 32 bytes, only got 1 bytes."),
        ],
    )
    def test_non_fee_account_address_does_not_crash(self, error):
        # A fee account that is an EOA (or any contract without
        # FEE_MANAGER()) answers eth_call with empty data rather than
        # reverting — _safe_call alone would not catch it and `vault info`
        # would die instead of degrading. Data too short to decode is the same.
        perf = MagicMock(fee_account=ADDR_1, fee_in_percentage=1000)
        vault = MagicMock()
        vault.get_performance_fee_data.return_value.call.return_value = perf
        vault.get_management_fee_data.return_value.call.return_value = None
        vault.get_unrealized_management_fee.return_value.call.return_value = 0

        def empty_return(_ctx):
            raise error

        with (
            patch("ipor_fusion.vault_managers.FeeAccount") as account_cls,
        ):
            account_cls.return_value.fee_manager.return_value.call = empty_return
            result = _fetch_fee_data(MagicMock(), vault, [])

        assert result.fee_manager is None
        assert result.performance_fee_vault_bps == 1000

    def test_reverting_getters_leave_fields_null(self):
        perf = MagicMock(fee_account=ADDR_1, fee_in_percentage=1000)
        vault = MagicMock()
        vault.get_performance_fee_data.return_value.call.return_value = perf
        vault.get_management_fee_data.return_value.call.return_value = None
        vault.get_unrealized_management_fee.return_value.call.return_value = 0

        def revert(_ctx):
            raise ContractRevertError("execution reverted")

        with (
            patch("ipor_fusion.vault_managers.FeeAccount") as account_cls,
            patch("ipor_fusion.vault_managers.FeeManager") as manager_cls,
        ):
            account_cls.return_value.fee_manager.return_value.call.return_value = ADDR_2
            manager = manager_cls.return_value
            manager.get_deposit_fee.return_value.call = revert
            hwm_getter = manager.get_plasma_vault_high_water_mark_performance_fee
            hwm_getter.return_value.call = revert
            manager.high_water_mark_scale.return_value.call = revert
            manager.get_total_performance_fee.return_value.call.return_value = 1000
            manager.get_total_management_fee.return_value.call.return_value = 100
            manager.get_performance_fee_recipients.return_value.call.return_value = []
            manager.get_management_fee_recipients.return_value.call.return_value = []
            dao_getter = manager.get_ipor_dao_fee_recipient_address
            dao_getter.return_value.call.return_value = ADDR_1
            result = _fetch_fee_data(MagicMock(), vault, [])

        assert result.fee_manager == ADDR_2
        assert result.deposit_fee_wad is None
        assert result.high_water_mark is None
        assert result.high_water_mark_scale == 1
        assert result.performance_fee_manager_bps == 1000
