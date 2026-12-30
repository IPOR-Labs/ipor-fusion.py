"""Contract tests for mcp/models.py.

Models use extra="forbid", so the test below must mirror the full shape that
vault_info.py::build_vault_info_json produces. If you add a top-level key
there, this test will fail until the model is updated. That is the point.
"""

from __future__ import annotations

import json
import re
import sys
import typing
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from eth_typing import ChecksumAddress, HexAddress, HexStr
from eth_utils import to_checksum_address
from pydantic import BaseModel, ValidationError

from ipor_fusion import (
    DOCS,
    PREVIEW_FEATURES,
    AccessManagerAddress,
    AddressListJson,
    AddressLookupJson,
    AddressNamesJson,
    AmountJson,
    ChainId,
    Decimals,
    ExecutePreflightJson,
    Fee,
    FuseAddress,
    IporFusionMarkets,
    MarketId,
    MetaMorphoV1Json,
    MetaMorphoV2Json,
    MorphoBlueMarketId,
    MorphoBlueMarketJson,
    OracleMappingJson,
    PlasmaVaultAddress,
    PricedAmountJson,
    RoleAccountsJson,
    Roles,
    UsdAmountJson,
    VaultDiffJson,
    VaultInfoJson,
    VaultValidationJson,
    build_role_accounts_json,
)
from ipor_fusion.core.access import RoleAccount
from ipor_fusion.hypercore import HyperCoreActionId, HyperCoreAsset, HyperCoreTokenIndex
from ipor_fusion.mcp import models as mcp_models
from ipor_fusion.mcp.models import (
    AddressListResponse,
    AddressLookupResponse,
    AddressNamesResponse,
    Amount,
    ConfigShowResponse,
    ExecutePreflightResponse,
    FeesSection,
    HyperCoreSection,
    MetaMorphoVaultResponse,
    MorphoBlueMarketResponse,
    OracleMappingResponse,
    OracleNodeModel,
    Reconciliation,
    RoleAccountsResponse,
    ServerInfoResponse,
    VaultDiffResponse,
    VaultInfoResponse,
    VaultListEntry,
    VaultValidationResponse,
    WithdrawManagerDetails,
)
from ipor_fusion.readers.lending_health import (
    LendingMarketHealth as LendingMarketHealthRow,
)
from ipor_fusion.readers.lending_health import (
    VaultLendingHealth,
)
from ipor_fusion.readers.oracle_mapping import (
    OracleAsset,
    OracleMapping,
    OracleNode,
    OraclePrice,
)
from ipor_fusion.types import Period, RoleId, Timestamp
from ipor_fusion.vault_info import _lending_health_json


def _amount(raw: int = 0, formatted: str = "0") -> AmountJson:
    return {"raw": raw, "formatted": formatted}


def _usd_amount(raw: int, formatted: str, usd: float | None) -> UsdAmountJson:
    return {"raw": raw, "formatted": formatted, "usd": usd}


def _priced_amount(raw: int, formatted: str, usd: float) -> PricedAmountJson:
    return {"raw": raw, "formatted": formatted, "usd": usd}


# The producer copies these into the payload verbatim; so does the fixture.
_FEE_NOTES = DOCS["fees"]
_WM_NOTES = DOCS["withdraw_manager_details"]
_HC_NOTES = DOCS["hypercore"]

_USDC = ChecksumAddress(HexAddress(HexStr("0xUSDC")))
_RECIPIENT = ChecksumAddress(HexAddress(HexStr("0xRECIPIENT")))


def _full_vault_info_dict() -> VaultInfoJson:
    """A `VaultInfoJson` with every optional block populated (lending
    positions, withdraw manager, substrates with address+symbol+contract,
    fuses with optional market info, balance fuses with both Morpho and Aave
    position breakdowns, ERC20 with full token detail). pyright holds it to
    the TypedDict; the producer contract check in
    test_cli_commands.py::TestVaultInfoJson::test_json_output holds the real
    build_vault_info_json output to the model."""
    return {
        "vault": PlasmaVaultAddress(ChecksumAddress(HexAddress(HexStr("0xVAULT")))),
        "name": "Test Vault",
        "links": {
            "ipor_app": "https://app.ipor.io/ethereum/0xVAULT",
            "etherscan": "https://etherscan.io/address/0xVAULT",
        },
        "chain": "ethereum",
        "chain_id": ChainId(1),
        "block": 12345,
        "is_latest": True,
        "block_timestamp": Timestamp(1700000000),
        "block_timestamp_utc": "2023-11-14T22:13:20Z",
        "deployment": {
            "block": 1000,
            "timestamp": Timestamp(1600000000),
            "timestamp_utc": "2020-09-13T12:26:40Z",
            "age_days": 1157,
        },
        "asset": {
            "address": _USDC,
            "symbol": "USDC",
            "decimals": Decimals(6),
            "price_usd": 1.0,
        },
        "share_decimals": Decimals(18),
        "total_assets": _usd_amount(1_000_000_000, "1000.0", 1000.0),
        "total_supply": _amount(1_000_000_000_000_000_000_000, "1000.0"),
        "share_price": {"asset": 1.0, "usd": 1.0},
        "supply_cap": _amount(2**256 - 1, "unlimited"),
        "managers": {
            "access": AccessManagerAddress(
                ChecksumAddress(HexAddress(HexStr("0xACCESS")))
            ),
            "price_oracle": ChecksumAddress(HexAddress(HexStr("0xORACLE"))),
            "rewards": ChecksumAddress(HexAddress(HexStr("0xREWARDS"))),
            "withdraw": ChecksumAddress(HexAddress(HexStr("0xWITHDRAW"))),
            "fee": ChecksumAddress(HexAddress(HexStr("0xFEEMANAGER"))),
        },
        "fees": {
            "fee_manager": ChecksumAddress(HexAddress(HexStr("0xFEEMANAGER"))),
            "fee_manager_note": _FEE_NOTES["fee_manager"],
            "ipor_dao_fee_recipient": ChecksumAddress(HexAddress(HexStr("0xDAO"))),
            "ipor_dao_fee_recipient_note": _FEE_NOTES["ipor_dao_fee_recipient"],
            "deposit_fee_percent": 1.0,
            "deposit_fee_wad": Fee(10**16),
            "deposit_fee_percent_note": _FEE_NOTES["deposit_fee_percent"],
            "request_fee_percent": 0.1,
            "request_fee_wad": Fee(10**15),
            "request_fee_percent_note": _FEE_NOTES["request_fee_percent"],
            "withdraw_fee_percent": 0.2,
            "withdraw_fee_wad": Fee(2 * 10**15),
            "withdraw_fee_percent_note": _FEE_NOTES["withdraw_fee_percent"],
            "performance_fee_percent": 10.0,
            "performance_fee_bps": Fee(1000),
            "performance_fee_percent_note": _FEE_NOTES["performance_fee_percent"],
            "performance_fee_manager_percent": 10.0,
            "performance_fee_manager_percent_note": _FEE_NOTES[
                "performance_fee_manager_percent"
            ],
            "performance_fee_recipients": [
                {"recipient": _RECIPIENT, "fee_percent": 8.0, "fee_bps": Fee(800)}
            ],
            "performance_fee_recipients_note": _FEE_NOTES["performance_fee_recipients"],
            "high_water_mark": {
                "high_water_mark": 10**18,
                "high_water_mark_scale": 10**12,
                "assets_per_share": "1.0",
                "last_update_timestamp": Timestamp(1700000000),
                "last_update_utc": "2023-11-14T22:13:20Z",
                "update_interval_seconds": Period(86400),
            },
            "high_water_mark_note": _FEE_NOTES["high_water_mark"],
            "management_fee_percent": 1.0,
            "management_fee_bps": Fee(100),
            "management_fee_percent_note": _FEE_NOTES["management_fee_percent"],
            "management_fee_manager_percent": 1.0,
            "management_fee_manager_percent_note": _FEE_NOTES[
                "management_fee_manager_percent"
            ],
            "management_fee_recipients": [
                {"recipient": _RECIPIENT, "fee_percent": 0.8, "fee_bps": Fee(80)}
            ],
            "management_fee_recipients_note": _FEE_NOTES["management_fee_recipients"],
            "management_fee_last_update_timestamp": Timestamp(1699999000),
            "management_fee_last_update_utc": "2023-11-14T21:56:40Z",
            "management_fee_last_update_timestamp_note": _FEE_NOTES[
                "management_fee_last_update_timestamp"
            ],
            "unrealized_management_fee": _priced_amount(5 * 10**6, "5.0", 5.0),
            "unrealized_management_fee_note": _FEE_NOTES["unrealized_management_fee"],
        },
        # Exit fees moved to the top-level `fees` object; they must not
        # reappear here.
        "withdraw_manager_details": {
            "withdraw_window_seconds": Period(86400),
            "withdraw_window_seconds_note": _WM_NOTES["withdraw_window_seconds"],
            "fees_note": _WM_NOTES["fees"],
            "shares_to_release": _amount(0, "0"),
            "shares_to_release_note": _WM_NOTES["shares_to_release"],
            "last_release_funds_timestamp": Timestamp(1700000000),
            "last_release_funds_utc": "2023-11-14T22:13:20Z",
            "last_release_funds_timestamp_note": _WM_NOTES[
                "last_release_funds_timestamp"
            ],
            "pending_requests": [
                {
                    "account": ChecksumAddress(HexAddress(HexStr("0xREQUESTER"))),
                    "shares": _amount(100 * 10**18, "100.0"),
                    "end_withdraw_window_timestamp": Timestamp(1700086400),
                    "end_withdraw_window_utc": "2023-11-15T22:13:20Z",
                    "remaining_seconds": 86400,
                    "can_withdraw": False,
                    "assets": _priced_amount(111 * 10**6, "111.0", 111.0),
                }
            ],
            "total_pending_shares": _amount(100 * 10**18, "100.0"),
            "total_pending_shares_note": _WM_NOTES["total_pending_shares"],
        },
        "fuses": [
            {
                "address": FuseAddress(ChecksumAddress(HexAddress(HexStr("0xFUSE1")))),
                "contract": "MorphoSupplyFuse",
                "market_id": MarketId(1),
                "market": "MORPHO",
            },
            # market_id/market are omitted (not None) for market-less fuses.
            {
                "address": FuseAddress(ChecksumAddress(HexAddress(HexStr("0xFUSE2")))),
                "contract": "UniversalTokenSwapperFuse",
            },
        ],
        "balance_fuses": [
            {
                "market": "MORPHO (1)",
                "market_id": MarketId(1),
                "balance": _amount(500_000_000, "500.0"),
                "fuse": FuseAddress(ChecksumAddress(HexAddress(HexStr("0xBF1")))),
                "contract": "MorphoBalanceFuse",
                "pct_of_total": 50.0,
                "depends_on": ["AAVE_V3 (2)"],
                "position_breakdown": [
                    {
                        "morpho_market_id": MorphoBlueMarketId("0xMID"),
                        "collateral_symbol": "WETH",
                        "loan_symbol": "USDC",
                        "collateral": {
                            "raw": 1,
                            "token": HexAddress(HexStr("0xWETH")),
                            "symbol": "WETH",
                            "decimals": Decimals(18),
                            "formatted": "0.000000000000000001",
                            "usd": 0.0,
                        },
                        "borrow": {"raw": 0, "token": _USDC},
                        "supply": {"raw": 0, "token": _USDC},
                    }
                ],
            },
            {
                "market": "AAVE_V3 (2)",
                "market_id": MarketId(2),
                "balance": _amount(300_000_000, "300.0"),
                "fuse": FuseAddress(ChecksumAddress(HexAddress(HexStr("0xBF2")))),
                "contract": "AaveV3BalanceFuse",
                "pct_of_total": 30.0,
                "position_breakdown": [
                    {
                        "asset": _USDC,
                        "asset_symbol": "USDC",
                        "supply": {"raw": 100, "token": _USDC},
                        "variable_debt": {"raw": 0, "token": _USDC},
                        "stable_debt": {"raw": 0, "token": _USDC},
                    }
                ],
            },
        ],
        "zero_balance_fuses": [
            {
                "market": "UNIVERSAL_TOKEN_SWAPPER (12)",
                "market_id": MarketId(12),
                "balance": _amount(0, "0.0"),
                "fuse": FuseAddress(ChecksumAddress(HexAddress(HexStr("0xZBF1")))),
                "contract": "ZeroBalanceFuse",
                "pct_of_total": 0.0,
            },
        ],
        "instant_withdrawal_fuses": [
            {
                "address": FuseAddress(ChecksumAddress(HexAddress(HexStr("0xIW1")))),
                "contract": "ERC4626SupplyFuse",
                "market_id": MarketId(5),
                "market": "ERC4626",
            },
        ],
        "substrates": {
            "MORPHO (1)": [
                {
                    "address": "0xSUB",
                    "symbol": "WETH",
                    "contract": "WETH",
                    "substrate_type": "erc20",
                }
            ],
        },
        "dependency_graph": {
            "edges": {"MORPHO (1)": ["AAVE_V3 (2)"]},
            "update_reach": {"MORPHO (1)": ["AAVE_V3 (2)"]},
            "update_groups": [["AAVE_V3 (2)", "MORPHO (1)"]],
        },
        "erc20_balances": [
            {
                "address": HexAddress(HexStr("0xUSDC")),
                "symbol": "USDC",
                "decimals": Decimals(6),
                "balance": _amount(100, "0.0001"),
                "price_usd": 1.0,
                "usd_value": 0.0001,
                "note": "ok",
            }
        ],
        "reconciliation": {
            "balance_fuses_total": _usd_amount(800_000_000, "800.0", 800.0),
            "underlying_on_vault": _usd_amount(100, "0.0001", 0.0001),
            "rewards_manager_balance": _usd_amount(0, "0", None),
            "management_fee_netted": _usd_amount(0, "0", None),
            "erc20_direct_total": _usd_amount(100, "0.0001", 0.0001),
            "sum": _usd_amount(800_000_100, "800.0001", 800.0001),
            "on_chain_total_assets": _usd_amount(800_000_100, "800.0001", 800.0001),
            "delta": {"raw": 0, "formatted": "0.0", "usd": 0.0, "percent": 0.0},
            "pending_withdrawals": _usd_amount(0, "0", 0.0),
            "implied_market_total": _amount(800_000_000, "800.0"),
            "market_storage_divergence": 0,
        },
        "lending_health": {
            "markets": [
                {
                    "protocol": "morpho",
                    "market_id": MarketId(1),
                    "market_name": "WETH/USDC",
                    "substrate_id": "0xMID",
                    "current_ltv": 0.5,
                    "max_ltv": 0.86,
                    "health_factor": 1.72,
                    "total_collateral_usd": 1000.0,
                    "total_debt_usd": 500.0,
                    "ltv_usage_percent": 58.1,
                    "is_warning": False,
                    "is_critical": False,
                }
            ],
            "unreadable": [
                {
                    "protocol": "aave_v3",
                    "market_id": MarketId(1),
                    "market_name": "AAVE_V3",
                    "substrate_id": None,
                    "reason": "account data read failed: RpcResponseError",
                }
            ],
            "worst_ltv_usage_percent": 58.1,
        },
        "role_accounts": [
            {
                "account": ChecksumAddress(HexAddress(HexStr("0xOWNER"))),
                "role_id": RoleId(1),
                "role_name": "OWNER_ROLE",
                "is_member": True,
                "execution_delay": Period(0),
            }
        ],
        "hypercore": {
            "market_id": MarketId(55),
            "market": "HYPERCORE",
            "balance_fuse": FuseAddress(
                ChecksumAddress(HexAddress(HexStr("0xBALANCEFUSE")))
            ),
            "core_user_exists": True,
            "perp_dex_bitmap": 2,
            "nav_wad": 8_245_000_000_000_000,
            "nav_usd": 0.008245,
            "balance_fuse_value_wad": 8_245_000_000_000_000,
            "nav_matches_balance_fuse": True,
            "spot": [
                {
                    "token_index": HyperCoreTokenIndex(0),
                    "evm_asset": _USDC,
                    "total_wei": 824_500,
                    "hold_wei": 0,
                    "wei_decimals": Decimals(8),
                    "price_usd": 1.0,
                    "value_usd": 0.008245,
                }
            ],
            "native_perp": {"dex": 0, "account_value_usd6": 0, "value_usd": 0.0},
            "hip3": [{"dex": 1, "account_value_usd6": 0, "value_usd": 0.0}],
            "perp_price_usd": 1.0,
            "perp_markets": [
                {
                    "asset": HyperCoreAsset(110_002),
                    "dex": 1,
                    "read_index": 10_002,
                    "coin": "xyz:NVDA",
                    "max_notional_usd6": 15_000_000,
                    "reduce_only_required": False,
                }
            ],
            "pending": {
                "pending": False,
                "settled": True,
                "action_class": "TRANSFER",
                "action_id": HyperCoreActionId(13),
                "action_nonce": 32,
                "pending_until": Timestamp(1_790_609_642),
                "pending_until_utc": "2026-09-28T15:34:02Z",
                "enqueued_l1_block": 1_164_341_828,
                "enqueued_evm_block": 47_125_670,
                "cached_value_wad": 10**16,
                "effect_kind": "NONE",
                "effect_token_index": HyperCoreTokenIndex(0),
                "effect_evm_asset": to_checksum_address("0x" + "00" * 20),
                "expected_balance": 0,
                "timeout_at": Timestamp(0),
                "last_order_l1_block": 0,
                "effect_rewards_manager": to_checksum_address("0x" + "00" * 20),
                "effect_rewards_update_balance_timestamp": Timestamp(0),
                "expected_rewards_raw_sum": 0,
                "expected_rewards_vested_sum": 0,
                "effect_rewards_transferred_tokens": 0,
                "effect_rewards_last_update_balance": 0,
                "current_l1_block": 1_168_823_034,
                "current_timestamp": Timestamp(1_790_931_001),
                "l1_block_available": True,
            },
            "core_user_exists_note": _HC_NOTES["core_user_exists"],
            "perp_dex_bitmap_note": _HC_NOTES["perp_dex_bitmap"],
            "nav_wad_note": _HC_NOTES["nav_wad"],
            "balance_fuse_value_wad_note": _HC_NOTES["balance_fuse_value_wad"],
            "nav_matches_balance_fuse_note": _HC_NOTES["nav_matches_balance_fuse"],
            "spot_note": _HC_NOTES["spot"],
            "native_perp_note": _HC_NOTES["native_perp"],
            "hip3_note": _HC_NOTES["hip3"],
            "perp_price_usd_note": _HC_NOTES["perp_price_usd"],
            "perp_markets_note": _HC_NOTES["perp_markets"],
            "pending_note": _HC_NOTES["pending"],
        },
        # `ok` is a list of passing-check lines, not a boolean.
        "health_check": {
            "ok": ["morpho WETH/USDC: LTV 0.50/0.86, health_factor=1.72"],
            "warnings": [],
            "criticals": [],
        },
    }


class TestVaultInfoResponseContract:
    def test_full_dict_validates(self):
        result = VaultInfoResponse.model_validate(_full_vault_info_dict())
        assert result.vault == "0xVAULT"
        assert result.balance_fuses[0].position_breakdown is not None
        assert result.zero_balance_fuses[0].contract == "ZeroBalanceFuse"
        assert result.lending_health is not None
        assert result.reconciliation.delta.percent == 0.0
        assert result.fuses[0].market_id == 1
        assert result.fuses[0].market == "MORPHO"
        assert result.fuses[1].market_id is None
        assert result.health_check.ok == [
            "morpho WETH/USDC: LTV 0.50/0.86, health_factor=1.72"
        ]

    def test_minimal_dict_validates(self):
        """All optional sections set to None/empty."""
        d = _full_vault_info_dict()
        d["name"] = None
        d["deployment"] = None
        d["share_price"] = None
        d["withdraw_manager_details"] = None
        d["dependency_graph"] = None
        d["lending_health"] = None
        d["hypercore"] = None
        d["role_accounts"] = None
        d["balance_fuses"] = []
        d["substrates"] = {}
        d["erc20_balances"] = []
        d["fuses"] = []
        d["instant_withdrawal_fuses"] = []
        VaultInfoResponse.model_validate(d)

    def test_unknown_top_level_key_rejected(self):
        d = _full_vault_info_dict()
        untyped: dict[str, object] = dict(d)
        untyped["unexpected_field"] = "drift"
        with pytest.raises(ValidationError):
            VaultInfoResponse.model_validate(untyped)

    def test_unknown_amount_field_rejected(self):
        d = _full_vault_info_dict()
        untyped: dict[str, object] = dict(d)
        untyped["total_assets"] = {**d["total_assets"], "new_metric": 42}
        with pytest.raises(ValidationError):
            VaultInfoResponse.model_validate(untyped)

    def test_round_trip_preserves_shape(self):
        original = _full_vault_info_dict()
        model = VaultInfoResponse.model_validate(original)
        round_tripped = model.model_dump(mode="json")
        assert round_tripped["balance_fuses"][0]["balance"]["formatted"] == "500.0"
        assert round_tripped["reconciliation"]["delta"]["percent"] == 0.0


def _nested(hint: object, accept: Callable[[object], bool]) -> list[type]:
    """The classes inside ``hint`` (through unions, lists, dicts) that
    ``accept`` matches."""
    return list({leaf for leaf in _leaves(hint) if accept(leaf)})  # type: ignore[misc]


def _keys(document: type) -> frozenset[str]:
    return document.__required_keys__ | document.__optional_keys__


def _pair(
    documents: list[type], models: list[type[BaseModel]], path: str
) -> list[tuple[type, type[BaseModel]]]:
    """Each TypedDict of a block matched to the one model of the block whose
    fields hold its keys and whose required fields it carries."""
    pairs = []
    for document in documents:
        keys = _keys(document)
        matches = [
            model
            for model in models
            if keys <= set(model.model_fields)
            and {n for n, f in model.model_fields.items() if f.is_required()} <= keys
        ]
        assert len(matches) == 1, f"{path}: {document.__name__} -> {matches}"
        pairs.append((document, matches[0]))
    assert {model for _, model in pairs} == set(models), f"{path}: unpaired models"
    return pairs


def _leaves(hint: object) -> Iterator[object]:
    yield hint
    for arg in typing.get_args(hint):
        yield from _leaves(arg)


def _is_model(leaf: object) -> bool:
    return isinstance(leaf, type) and issubclass(leaf, BaseModel)


def _assert_mirrors(
    document: type,
    model: type[BaseModel],
    path: str,
    seen: frozenset[tuple[type, type]] = frozenset(),
) -> None:
    """Every key of ``document`` (a TypedDict) is a ``model`` field, a key it
    may omit has a default there, so has a field it never writes (a shared
    model such as `Amount` declares more), and every nested model is
    mirrored by a nested TypedDict the same way (a recursive pair once)."""
    if (document, model) in seen:
        return
    seen = seen | {(document, model)}
    keys = _keys(document)
    fields = model.model_fields
    assert keys <= set(fields), f"{path}: {sorted(keys - set(fields))}"
    for key in document.__optional_keys__ | (set(fields) - keys):
        assert not fields[key].is_required(), f"{path}.{key}"
    hints = typing.get_type_hints(document)
    for key in sorted(keys):
        nested_models = _nested(fields[key].annotation, _is_model)
        nested_documents = _nested(hints[key], typing.is_typeddict)
        assert bool(nested_models) == bool(nested_documents), f"{path}.{key}"
        for nested_document, nested_model in _pair(
            nested_documents, nested_models, f"{path}.{key}"
        ):
            _assert_mirrors(nested_document, nested_model, f"{path}.{key}", seen)


_GOLDEN = Path(__file__).parent / "fixtures" / "vault_info_golden"


def _sparse_vault_info_dict() -> dict:
    """The full document with every optional nested key dropped and the
    deployment lookup failed."""
    d = json.loads(json.dumps(_full_vault_info_dict()))
    d["links"].pop("etherscan")
    d["share_price"].pop("usd")
    d["deployment"] = {"error": "etherscan-paid-tier-required"}
    for bf in d["balance_fuses"]:
        for entry in bf.get("position_breakdown", []):
            for amount in entry.values():
                if isinstance(amount, dict):
                    for key in ("symbol", "decimals", "formatted", "usd"):
                        amount.pop(key, None)
    return d


def _vault_info_documents() -> list[dict]:
    golden = [json.loads(p.read_text()) for p in sorted(_GOLDEN.glob("*.json"))]
    return [*golden, dict(_full_vault_info_dict()), _sparse_vault_info_dict()]


class TestNestedBlocksDumpVerbatim:
    """The typed nested blocks dump exactly what the producer wrote: same keys,
    same order, an absent optional key stays absent rather than null."""

    @pytest.mark.parametrize("document", _vault_info_documents())
    def test_vault_info_blocks(self, document):
        dumped = VaultInfoResponse.model_validate(document).model_dump(mode="json")
        for key in (
            "links",
            "deployment",
            "share_price",
            "substrates",
            "fuses",
            "instant_withdrawal_fuses",
        ):
            assert json.dumps(dumped[key]) == json.dumps(document[key]), key
        assert json.dumps(dumped.get("dependency_graph")) == json.dumps(
            document.get("dependency_graph")
        )
        for got, sent in zip(
            dumped["balance_fuses"], document["balance_fuses"], strict=True
        ):
            assert json.dumps(got["position_breakdown"]) == json.dumps(
                sent.get("position_breakdown")
            )

    def test_meta_morpho_blocks(self):
        cap = {
            "cap_id": "0x01",
            "type": "MarketV1",
            "id_data": "0x02",
            "absolute_cap": "10",
            "relative_cap_wad": "1",
            "allocation": "3",
            "room": "7",
            "market_id": "0x" + "ab" * 32,
            "loan_token": "0xL",
            "collateral_token": None,
            "oracle": "0xO",
            "irm": "0xI",
            "lltv": "1",
        }
        adapter = {
            "address": "0xA",
            "type": "MorphoMarketV1",
            "assets": "3",
            "inner_vault": None,
        }
        public_allocator = {
            "fee_wei": "0",
            "admin": None,
            "flow_caps": {"0x" + "ab" * 32: {"max_in": "1", "max_out": "2"}},
        }
        document = {
            "version": "v2",
            "chain_id": 1,
            "address": "0xVAULT",
            "name": "v",
            "symbol": "v",
            "asset": {"address": "0xL", "symbol": "USDC", "decimals": 6},
            "total_assets": "1",
            "owner": "0xOWNER",
            "allocators": [],
            "liquidity_adapter": adapter,
            "adapters": [adapter],
            "caps": [cap],
            "public_allocator": public_allocator,
        }
        dumped = MetaMorphoVaultResponse.model_validate(document).model_dump(
            mode="json"
        )
        for key in (
            "asset",
            "liquidity_adapter",
            "adapters",
            "caps",
            "public_allocator",
        ):
            assert json.dumps(dumped[key]) == json.dumps(document[key]), key


class TestTypedDocumentsMirrorModels:
    """The SDK's TypedDict documents and the MCP models publishing their
    schema describe the same keys, block by block."""

    def test_vault_info(self):
        _assert_mirrors(VaultInfoJson, VaultInfoResponse, "vault_info")

    def test_role_accounts(self):
        _assert_mirrors(RoleAccountsJson, RoleAccountsResponse, "vault_role_accounts")

    def test_vault_validation(self):
        _assert_mirrors(VaultValidationJson, VaultValidationResponse, "vault_validate")

    def test_vault_diff(self):
        _assert_mirrors(VaultDiffJson, VaultDiffResponse, "vault_diff")

    def test_oracle_mapping(self):
        _assert_mirrors(OracleMappingJson, OracleMappingResponse, "oracle_mapping")

    def test_morpho_blue_market(self):
        _assert_mirrors(MorphoBlueMarketJson, MorphoBlueMarketResponse, "market")

    def test_execute_preflight(self):
        _assert_mirrors(
            ExecutePreflightJson, ExecutePreflightResponse, "vault_preflight"
        )

    def test_address_registry(self):
        _assert_mirrors(AddressLookupJson, AddressLookupResponse, "address_lookup")
        _assert_mirrors(AddressNamesJson, AddressNamesResponse, "address_names")
        _assert_mirrors(AddressListJson, AddressListResponse, "address_list")

    def test_meta_morpho_versions_share_one_model(self):
        v1 = MetaMorphoV1Json.__required_keys__ | MetaMorphoV1Json.__optional_keys__
        v2 = MetaMorphoV2Json.__required_keys__ | MetaMorphoV2Json.__optional_keys__
        fields = MetaMorphoVaultResponse.model_fields
        assert v1 | v2 == set(fields)
        optional = (v1 ^ v2) | MetaMorphoV1Json.__optional_keys__
        for key in optional | MetaMorphoV2Json.__optional_keys__:
            assert not fields[key].is_required(), key
        _assert_mirrors(MetaMorphoV1Json, MetaMorphoVaultResponse, "meta_morpho_v1")
        _assert_mirrors(MetaMorphoV2Json, MetaMorphoVaultResponse, "meta_morpho_v2")


# The model publishing each documented block. Tests parametrize over DOCS
# itself and look the model up here, so documenting a block without typing
# it raises KeyError rather than going quietly unchecked.
_MODEL_BY_BLOCK = {
    "fees": FeesSection,
    "hypercore": HyperCoreSection,
    "withdraw_manager_details": WithdrawManagerDetails,
}

# Documented keys with deliberately no field of their own: they point at
# another block rather than describing a value here. Pinned, because the
# tests below have to skip them - and an unpinned skip would swallow a
# dropped field instead of failing on it.
_CROSS_REFERENCES = {("withdraw_manager_details", "fees")}


@pytest.mark.parametrize("block", sorted(DOCS))
class TestFieldDocsWiring:
    """Guard the DOCS -> model half of `vault info` field documentation.

    DOCS feeds two channels: the payload's `<field>_note` keys, written by
    the CLI producer, and these models' schema descriptions. What follows
    pins the model half - key sets, and identity with DOCS rather than the
    prose itself, which is editorial. The producer half is enforced
    elsewhere: `*_note` fields are required, so a producer that stops
    emitting one fails the contract check in
    test_cli_commands.py::TestVaultInfoJson::test_json_output.
    """

    def test_every_docs_key_has_a_note_field(self, block):
        model = _MODEL_BY_BLOCK[block]
        missing = {k for k in DOCS[block] if f"{k}_note" not in model.model_fields}
        assert not missing, f"documented but absent from the model: {sorted(missing)}"

    def test_every_note_field_is_documented(self, block):
        model = _MODEL_BY_BLOCK[block]
        orphans = {
            name
            for name in model.model_fields
            if name.endswith("_note") and name.removesuffix("_note") not in DOCS[block]
        }
        assert not orphans, f"note fields with no DOCS entry: {sorted(orphans)}"

    def test_documented_fields_carry_their_docs_string(self, block):
        model = _MODEL_BY_BLOCK[block]
        skipped = set()
        for key, text in DOCS[block].items():
            field = model.model_fields.get(key)
            if field is None:
                skipped.add((block, key))
                continue
            assert field.description == text, key
        assert skipped == {c for c in _CROSS_REFERENCES if c[0] == block}


class TestSimpleResponseContracts:
    def test_config_show_round_trip(self):
        d = {
            "providers": {"1": "https://rpc.example.com"},
            "vaults": [
                {
                    "address": "0xABC",
                    "label": "main",
                    "chain": "ethereum",
                    "chain_id": 1,
                }
            ],
            "etherscan_api_key": "***",
        }
        ConfigShowResponse.model_validate(d)

    def test_amount_rejects_unknown_field(self):
        with pytest.raises(ValidationError):
            Amount.model_validate({"raw": 1, "formatted": "1", "extra": "no"})

    def test_vault_list_entry_round_trip(self):
        VaultListEntry.model_validate(
            {"address": "0xA", "label": "x", "chain": "base", "chain_id": 8453}
        )

    def test_morpho_blue_market_full_dict(self):
        d = {
            "market_id": "0x" + "ab" * 32,
            "chain_id": 1,
            "public_allocator": "0xPA",
            "market_params": {
                "loan_token": "0xLOAN",
                "collateral_token": "0xCOL",
                "oracle": "0xORA",
                "irm": "0xIRM",
                "lltv": "915000000000000000",
            },
            "state": {
                "total_supply_assets": "1000",
                "total_supply_shares": "1000000000000",
                "total_borrow_assets": "900",
                "total_borrow_shares": "900000000000",
                "liquidity_assets": "100",
                "fee_wad": "0",
                "last_update": 1700000000,
            },
            "rates": {
                "rate_per_second_wad": "1000000000",
                "utilization": 0.9,
                "borrow_apy": 0.032,
                "supply_apy": 0.029,
            },
            "loan_asset": {
                "address": "0xLOAN",
                "symbol": "USDC",
                "decimals": 6,
            },
            "collateral_asset": {
                "address": "0xCOL",
                "symbol": "WETH",
                "decimals": 18,
            },
            "vaults": [
                {
                    "address": "0xVAULT",
                    "name": "v",
                    "symbol": "v",
                    "asset": {"symbol": "USDC", "decimals": 6},
                    "total_assets": "1000",
                    "supply_assets": "0",
                    "supply_cap": "500",
                    "allocators": ["0xA"],
                    "public_allocator_config": {
                        "fee_wei": "0",
                        "max_in": "100",
                        "max_out": "0",
                        "admin": "0xADMIN",
                    },
                }
            ],
        }
        result = MorphoBlueMarketResponse.model_validate(d)
        assert result.market_id.startswith("0x")
        assert result.vaults is not None
        assert result.vaults[0].public_allocator_config is not None

    def test_morpho_blue_market_minimal_no_api(self):
        """no_api branch: no loan_asset / collateral_asset / vaults."""
        d = {
            "market_id": "0xab",
            "chain_id": 1,
            "market_params": {
                "loan_token": "0xL",
                "collateral_token": "0xC",
                "oracle": "0xO",
                "irm": "0xI",
                "lltv": "0",
            },
            "state": {
                "total_supply_assets": "0",
                "total_supply_shares": "0",
                "total_borrow_assets": "0",
                "total_borrow_shares": "0",
                "liquidity_assets": "0",
                "fee_wad": "0",
                "last_update": 0,
            },
            "rates": {
                "rate_per_second_wad": "0",
                "utilization": 0.0,
                "borrow_apy": 0.0,
                "supply_apy": 0.0,
            },
        }
        MorphoBlueMarketResponse.model_validate(d)

    def test_morpho_blue_unknown_field_rejected(self):
        d = {
            "market_id": "0xab",
            "chain_id": 1,
            "market_params": {
                "loan_token": "0xL",
                "collateral_token": "0xC",
                "oracle": "0xO",
                "irm": "0xI",
                "lltv": "0",
            },
            "state": {
                "total_supply_assets": "0",
                "total_supply_shares": "0",
                "total_borrow_assets": "0",
                "total_borrow_shares": "0",
                "liquidity_assets": "0",
                "fee_wad": "0",
                "last_update": 0,
            },
            "rates": {
                "rate_per_second_wad": "0",
                "utilization": 0.0,
                "borrow_apy": 0.0,
                "supply_apy": 0.0,
            },
            "drift": "no",
        }
        with pytest.raises(ValidationError):
            MorphoBlueMarketResponse.model_validate(d)

    def test_meta_morpho_v2_validates(self):
        d = {
            "version": "v2",
            "chain_id": 1,
            "address": "0xVAULT",
            "name": "v",
            "symbol": "v",
            "asset": {"address": "0xL", "symbol": "USDC", "decimals": 6},
            "total_assets": "1000",
            "idle_assets": "0",
            "liquidity": "1000",
            "share_price": 1.0,
            "max_apy": 0.05,
            "performance_fee": 0.0,
            "performance_fee_recipient": "0xPF",
            "management_fee": 0.0,
            "management_fee_recipient": "0xMF",
            "owner": "0xOWNER",
            "curator": "0xCUR",
            "allocators": ["0xA"],
            "sentinels": [],
            "liquidity_adapter": None,
            "adapters": [],
            "caps": [],
        }
        result = MetaMorphoVaultResponse.model_validate(d)
        assert result.version == "v2"
        assert result.fee_wad is None  # v1-only stays unset

    def test_meta_morpho_without_a_curator_validates(self):
        d = {
            "version": "v1",
            "chain_id": 1,
            "address": "0xVAULT",
            "name": "v",
            "symbol": "v",
            "asset": {"address": "0xL", "symbol": "USDC", "decimals": 6},
            "total_assets": "1000",
            "owner": "0xOWNER",
            "curator": None,
            "guardian": None,
            "fee_recipient": None,
            "allocators": [],
        }
        result = MetaMorphoVaultResponse.model_validate(d)
        assert result.curator is None
        assert result.guardian is None

    def test_meta_morpho_v1_validates(self):
        d = {
            "version": "v1",
            "chain_id": 1,
            "address": "0xVAULT",
            "name": "v",
            "symbol": "v",
            "asset": {"address": "0xL", "symbol": "USDC", "decimals": 6},
            "total_assets": "1000",
            "fee_wad": "100000000000000000",
            "owner": "0xOWNER",
            "curator": "0xCUR",
            "guardian": "0xGUARD",
            "fee_recipient": "0xFR",
            "allocators": ["0xA"],
            "public_allocator": None,
            "allocations": [],
        }
        result = MetaMorphoVaultResponse.model_validate(d)
        assert result.version == "v1"
        assert result.adapters is None  # v2-only stays unset

    def test_meta_morpho_unknown_field_rejected(self):
        d = {
            "version": "v1",
            "chain_id": 1,
            "address": "0xVAULT",
            "name": "v",
            "symbol": "v",
            "asset": {},
            "total_assets": "0",
            "owner": "0x",
            "curator": "0x",
            "allocators": [],
            "drift": "no",
        }
        with pytest.raises(ValidationError):
            MetaMorphoVaultResponse.model_validate(d)

    def test_reconciliation_with_no_usd_in_implied_market_total(self):
        """implied_market_total is the only Amount in reconciliation_json that
        omits the 'usd' key. Verify Amount.usd defaults to None."""
        d = {
            "balance_fuses_total": {"raw": 1, "formatted": "1", "usd": 1.0},
            "underlying_on_vault": {"raw": 0, "formatted": "0", "usd": 0.0},
            "erc20_direct_total": {"raw": 0, "formatted": "0", "usd": 0.0},
            "sum": {"raw": 1, "formatted": "1", "usd": 1.0},
            "on_chain_total_assets": {"raw": 1, "formatted": "1", "usd": 1.0},
            "delta": {"raw": 0, "formatted": "0", "usd": 0.0, "percent": 0.0},
            "pending_withdrawals": {"raw": 0, "formatted": "0", "usd": 0.0},
            "implied_market_total": {"raw": 1, "formatted": "1"},
            "market_storage_divergence": 0,
        }
        recon = Reconciliation.model_validate(d)
        assert recon.implied_market_total.usd is None

    def test_server_info_defaults_to_the_package_preview_features(self):
        """A server that omits preview_features still reports the package's."""
        info = ServerInfoResponse(
            name="x", version="0.0.0", repository="", changelog=[]
        )
        assert [(f.name, f.scope) for f in info.preview_features] == [
            (f.name, f.scope) for f in PREVIEW_FEATURES
        ]
        assert [f.name for f in info.preview_features] == [
            "crosschain",
            "hypercore",
            "hyperlend",
        ]
        assert {f.status for f in info.preview_features} == {"preview"}


def _role_account(role_id: int, account: str, delay: int = 0) -> RoleAccount:
    return RoleAccount(
        account=account,
        role_id=RoleId(role_id),
        is_member=True,
        execution_delay=Period(delay),
    )


class TestRoleAccountsResponse:
    def test_the_shared_document_maps_and_sorts(self):
        accounts = [
            _role_account(100, "0xBBBB", delay=60),
            _role_account(1, "0xaaaa"),
            _role_account(2, "0xaaaa"),
        ]

        document = build_role_accounts_json(
            accounts,
            vault="0xVAULT",
            access_manager="0xAM",
            chain_id=ChainId(1),
        )
        resp = RoleAccountsResponse.model_validate(document)
        assert resp.model_dump(mode="json") == document

        # Sorted by (account.lower(), role_id); role_name resolved via the enum.
        assert [(e.account, e.role_id) for e in resp.accounts] == [
            ("0xaaaa", 1),
            ("0xaaaa", 2),
            ("0xBBBB", 100),
        ]
        assert resp.accounts[2].role_name == "ATOMIST_ROLE"
        assert resp.accounts[2].execution_delay == 60
        assert resp.role_filter is None

    def test_role_filter_echo(self):
        resp = RoleAccountsResponse.model_validate(
            build_role_accounts_json(
                [],
                vault="0xVAULT",
                access_manager="0xAM",
                chain_id=ChainId(1),
                role=Roles.ATOMIST_ROLE,
            )
        )
        assert resp.role_filter == "ATOMIST_ROLE"
        assert resp.accounts == []

    def test_rejects_unknown_field(self):
        with pytest.raises(ValidationError):
            RoleAccountsResponse.model_validate(
                {
                    "vault": "0xVAULT",
                    "access_manager": "0xAM",
                    "chain_id": 1,
                    "role_filter": None,
                    "accounts": [],
                    "extra": "no",
                }
            )


def _chainlink_node() -> OracleNode:
    return OracleNode(
        asset="0xUSDC",
        symbol="USDC",
        decimals=6,
        source="0xFEED",
        price=OraclePrice(
            raw="99980000",
            decimals=8,
            normalized_wad=str(99_980_000 * 10**10),
        ),
        source_type="ChainlinkAggregator",
        path=["USDC", "Chainlink feed"],
        status="resolved",
        source_detail={
            "description": "USDC / USD",
            "round_id": "1",
            "answer": "99980000",
            "decimals": 8,
            "started_at": 0,
            "started_at_utc": None,
            "updated_at": 1_700_000_000,
            "updated_at_utc": "2023-11-14T22:13:20Z",
            "answered_in_round": "1",
            "aggregator": None,
            "phase_id": None,
        },
    )


def _erc4626_node() -> OracleNode:
    return OracleNode(
        asset="0xWSR",
        symbol="wsrUSD",
        decimals=18,
        source="0xFEEDW",
        price=OraclePrice(raw=str(10**18), decimals=18, normalized_wad=str(10**18)),
        source_type="ERC4626PriceFeed",
        path=["wsrUSD", "convertToAssets(1 share)", "USDC", "Chainlink feed"],
        status="resolved",
        source_detail={
            "vault": "0xV",
            "underlying": "0xUSDC",
            "share_decimals": 18,
            "rate": str(10**18),
        },
        dependencies=[_chainlink_node()],
    )


def _partial_node() -> OracleNode:
    return OracleNode(
        asset="0xNOPE",
        symbol=None,
        decimals=None,
        source=None,
        price=None,
        path=["0xNOPE"],
        status="partial",
        reason="no_source_configured",
    )


def _oracle_mapping() -> OracleMapping:
    partial = _partial_node()
    return OracleMapping(
        vault="0xVAULT",
        vault_name="Reservoir",
        asset=OracleAsset(
            address="0xUSDC",
            symbol="USDC",
            decimals=6,
        ),
        price_oracle="0xORACLE",
        block_number=12345,
        asset_source="events",
        status="partially_resolved",
        configured_assets=[_erc4626_node(), partial],
        unresolved=[partial],
    )


class TestOracleMappingResponse:
    def test_from_mapping_maps_recursive_dependencies(self):
        resp = OracleMappingResponse.from_mapping(_oracle_mapping())

        assert resp.vault == "0xVAULT"
        assert resp.asset.address == "0xUSDC"
        assert resp.asset.symbol == "USDC"
        assert resp.asset.decimals == 6
        assert resp.block_number == 12345
        assert resp.asset_source == "events"
        assert resp.status == "partially_resolved"
        node = resp.configured_assets[0]
        assert node.source_type == "ERC4626PriceFeed"
        assert node.price is not None
        assert node.price.normalized_wad == str(10**18)
        dep = node.dependencies[0]
        assert dep.symbol == "USDC"
        assert dep.source_detail is not None
        assert dep.source_detail.model_dump() == {
            "description": "USDC / USD",
            "round_id": "1",
            "answer": "99980000",
            "decimals": 8,
            "started_at": 0,
            "started_at_utc": None,
            "updated_at": 1_700_000_000,
            "updated_at_utc": "2023-11-14T22:13:20Z",
            "answered_in_round": "1",
            "aggregator": None,
            "phase_id": None,
        }
        assert dep.dependencies == []

    def test_partial_node_fields(self):
        resp = OracleMappingResponse.from_mapping(_oracle_mapping())

        partial = resp.configured_assets[1]
        assert partial.status == "partial"
        assert partial.reason == "no_source_configured"
        assert partial.source_detail is None
        assert partial.price is None
        # mirrored into unresolved as the same shape
        assert resp.unresolved[0] == partial

    def test_model_dump_matches_to_dict(self):
        # The MCP structured output and the CLI --json output are built from
        # the same dataclasses; this pins that they serialize identically.
        mapping = _oracle_mapping()

        resp = OracleMappingResponse.from_mapping(mapping)

        assert resp.model_dump(mode="json") == mapping.to_dict()

    def test_rejects_unknown_field(self):
        with pytest.raises(ValidationError):
            OracleMappingResponse.model_validate(
                {
                    "vault": "0xVAULT",
                    "vault_name": None,
                    "asset": {"address": "0xUSDC", "symbol": "USDC", "decimals": 6},
                    "price_oracle": "0xORACLE",
                    "block_number": 1,
                    "asset_source": "getConfiguredAssets",
                    "status": "resolved",
                    "configured_assets": [],
                    "unresolved": [],
                    "extra": "no",
                }
            )

    def test_rejects_unknown_status_values(self):
        # status / asset_source are Literal-pinned — typos must not validate
        mapping = _oracle_mapping()
        payload = OracleMappingResponse.from_mapping(mapping).model_dump()

        for key, bad in (("status", "kinda_resolved"), ("asset_source", "guess")):
            with pytest.raises(ValidationError):
                OracleMappingResponse.model_validate({**payload, key: bad})
        node_payload = payload["configured_assets"][0]
        # "unresolved" is mapping-level vocabulary — must not validate on a node
        with pytest.raises(ValidationError):
            OracleNodeModel.model_validate({**node_payload, "status": "unresolved"})


class TestModelsImportGraph:
    # What models.py may import at runtime: stdlib (exempt, not listed), plus
    # exactly the three below — pydantic, ipor_fusion.types (shared Literal
    # vocabularies) and ipor_fusion.field_docs (shared field documentation).
    # The two SDK entries are import-free data/typing leaves, which is the bar
    # for extending this whitelist. Everything else — readers/, core/, rpc,
    # eth_* — must sit under TYPE_CHECKING or be deferred into a method.
    #
    # Why: models.py defines the LLM-facing wire shape, and keeping it a leaf
    # keeps that shape decoupled from SDK implementation types (addresses are
    # plain str, not eth_typing NewTypes), so an SDK refactor cannot silently
    # reshape the published schema. It also keeps importing the schema layer
    # cheap — server.py, not models.py, pays for rpc/eth_*. SDK types are used
    # only in classmethod signatures, which pydantic never resolves, so the
    # TYPE_CHECKING imports cost nothing at runtime.
    RUNTIME_IMPORT_WHITELIST = frozenset(
        {
            "pydantic",
            "ipor_fusion.types",
            "ipor_fusion.field_docs",
        }
    )

    # Column-0 anchoring scopes this to runtime module-level imports —
    # TYPE_CHECKING-block and method-deferred imports are indented. A relative
    # import keeps its leading dots in the capture, so it matches neither a
    # whitelist entry nor a stdlib name and is always reported.
    IMPORT_RE = re.compile(r"^(?:import|from) +([\w.]+)", re.MULTILINE)

    def test_runtime_imports_are_whitelisted(self):
        """models.py rule: runtime imports stay within the whitelist."""
        source = Path(mcp_models.__file__).read_text()
        offending = sorted(
            {
                name
                for name in self.IMPORT_RE.findall(source)
                if name.split(".")[0] not in sys.stdlib_module_names
                and name not in self.RUNTIME_IMPORT_WHITELIST
            }
        )
        assert offending == []


def test_debt_without_ltv_passes_through_the_published_model() -> None:
    row = LendingMarketHealthRow(
        protocol="morpho",
        market_id=IporFusionMarkets.MORPHO,
        market_name="MORPHO",
        current_ltv=None,
        max_ltv=0.86,
        health_factor=0.0,
        total_collateral_usd=None,
        total_debt_usd=None,
        ltv_usage_percent=None,
        substrate_id="0x" + "ab" * 32,
    )

    document = _lending_health_json(VaultLendingHealth(markets=[row]))
    model = mcp_models.LendingHealth.model_validate(document)

    market = model.markets[0]
    assert market.health_factor == 0.0
    assert market.current_ltv is None
    assert market.is_critical
