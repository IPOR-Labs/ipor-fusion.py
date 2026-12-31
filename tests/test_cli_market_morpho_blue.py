# pyright: reportAttributeAccessIssue=false
"""Unit tests for `fusion market morpho-blue` / `meta-morpho` and the
deprecated Morpho API client (whose `fetch_*` calls warn; the warning itself
is pinned in `test_morpho_vault_reader.py`)."""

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
    IporFusionError,
    MorphoMarketNotFoundError,
    MorphoVaultNotFoundError,
)
from ipor_fusion.morpho_api import (
    MorphoApiError,
    MorphoApiMarket,
    VaultAllocation,
    VaultFlowCap,
    _parse_market,
    fetch_market,
    fetch_vault,
)
from ipor_fusion.types import ChainId, parse_morpho_market_id

pytestmark = [
    pytest.mark.filterwarnings(
        "ignore:fetch_(market|vault) reads the Morpho GraphQL API:FutureWarning"
    ),
    pytest.mark.usefixtures("mocked_context_chain"),
]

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


def _api_market(with_flow_cap=True, role_granted=True):
    flow_cap = (
        VaultFlowCap(
            fee_wei=0,
            max_in=749_817_674_338,
            max_out=2_000_182_325_662,
            admin=ADMIN_ADDR,
        )
        if with_flow_cap
        else None
    )
    allocators = [ADMIN_ADDR]
    if role_granted:
        allocators = [PUBLIC_ALLOCATOR_ETH] + allocators
    vault = VaultAllocation(
        vault_address=VAULT_ADDR,
        vault_name="Yearn OG USDC",
        vault_symbol="ymvOG-USDC",
        asset_symbol="USDC",
        asset_decimals=6,
        total_assets=2_026_303_515_163,
        supply_assets=0,
        supply_cap=1_500_000_000_000,
        allocators=allocators,
        flow_cap=flow_cap,
    )
    return MorphoApiMarket(
        market_id="0x" + MARKET_ID,
        lltv=915 * 10**15,
        loan_token=LOAN_TOKEN,
        loan_symbol="USDC",
        loan_decimals=6,
        collateral_token=COLLATERAL_TOKEN,
        collateral_symbol="WOUSD",
        collateral_decimals=18,
        oracle=ORACLE,
        irm=IRM,
        supply_assets=1_008_277,
        borrow_assets=908_170,
        liquidity_assets=100_107,
        utilization=0.9007,
        supply_apy=0.0327,
        borrow_apy=0.0364,
        fee_wad=0,
        timestamp=1777532711,
        vaults=[vault],
    )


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


_NO_FLOW_STATE = {
    "supplyAssets": 0,
    "borrowAssets": 0,
    "liquidityAssets": 0,
    "utilization": 0,
    "supplyApy": 0,
    "borrowApy": 0,
    "fee": 0,
    "timestamp": 0,
}


class TestMorphoApiClient:
    def test_fetch_market_parses_full_response(self):
        body = {
            "data": {
                "marketById": {
                    "marketId": "0x" + MARKET_ID,
                    "lltv": "915000000000000000",
                    "loanAsset": {
                        "address": LOAN_TOKEN,
                        "symbol": "USDC",
                        "decimals": 6,
                    },
                    "collateralAsset": {
                        "address": COLLATERAL_TOKEN,
                        "symbol": "WOUSD",
                        "decimals": 18,
                    },
                    "oracle": {"address": ORACLE},
                    "irmAddress": IRM,
                    "state": {
                        "supplyAssets": 1008277,
                        "borrowAssets": 908170,
                        "liquidityAssets": 100107,
                        "utilization": 0.9,
                        "supplyApy": 0.03,
                        "borrowApy": 0.036,
                        "fee": 0,
                        "timestamp": 1777532711,
                    },
                    "supplyingVaults": [
                        {
                            "address": VAULT_ADDR,
                            "symbol": "ymvOG-USDC",
                            "name": "Yearn OG USDC",
                            "asset": {"symbol": "USDC", "decimals": 6},
                            "state": {
                                "totalAssets": 2026303515163,
                                "allocation": [
                                    {
                                        "market": {"marketId": "0x" + MARKET_ID},
                                        "supplyAssets": 0,
                                        "supplyCap": 1500000000000,
                                    },
                                    {
                                        "market": {"marketId": "0xdeadbeef"},
                                        "supplyAssets": 99,
                                        "supplyCap": 0,
                                    },
                                ],
                            },
                            "allocators": [
                                {"address": PUBLIC_ALLOCATOR_ETH},
                                {"address": ADMIN_ADDR},
                            ],
                            "publicAllocatorConfig": {
                                "fee": 0,
                                "admin": ADMIN_ADDR,
                                "flowCaps": [
                                    {
                                        "market": {"marketId": "0x" + MARKET_ID},
                                        "maxIn": 749817674338,
                                        "maxOut": 2000182325662,
                                    },
                                ],
                            },
                        },
                    ],
                }
            }
        }
        with patch("ipor_fusion.morpho_api.urlopen") as mock_open:
            mock_resp = MagicMock()
            mock_resp.read.return_value = json.dumps(body).encode()
            mock_open.return_value.__enter__.return_value = mock_resp

            result = fetch_market(MARKET_ID, 1)

        assert result.market_id == "0x" + MARKET_ID
        assert result.lltv == 915 * 10**15
        assert result.loan_symbol == "USDC"
        assert len(result.vaults) == 1
        vault = result.vaults[0]
        assert vault.vault_symbol == "ymvOG-USDC"
        # Picks the allocation matching this market, not the deadbeef one
        assert vault.supply_assets == 0
        assert vault.supply_cap == 1500000000000
        assert vault.flow_cap is not None
        assert vault.flow_cap.max_in == 749817674338
        assert vault.flow_cap.fee_wei == 0
        assert vault.flow_cap.admin == ADMIN_ADDR
        assert vault.allocators == [PUBLIC_ALLOCATOR_ETH, ADMIN_ADDR]

    def test_fetch_market_matches_allocations_in_any_spelling(self):
        upper = "0x" + MARKET_ID.upper()
        market = {"market": {"marketId": upper}}
        body = {
            "data": {
                "marketById": {
                    "marketId": upper,
                    "lltv": "915000000000000000",
                    "loanAsset": {
                        "address": LOAN_TOKEN,
                        "symbol": "USDC",
                        "decimals": 6,
                    },
                    "collateralAsset": {
                        "address": COLLATERAL_TOKEN,
                        "symbol": "WOUSD",
                        "decimals": 18,
                    },
                    "oracle": {"address": ORACLE},
                    "irmAddress": IRM,
                    "state": _NO_FLOW_STATE,
                    "supplyingVaults": [
                        {
                            "address": VAULT_ADDR,
                            "symbol": "v",
                            "name": "v",
                            "asset": {"symbol": "USDC", "decimals": 6},
                            "state": {
                                "totalAssets": 0,
                                "allocation": [
                                    {**market, "supplyAssets": 123, "supplyCap": 456}
                                ],
                            },
                            "publicAllocatorConfig": {
                                "fee": 0,
                                "flowCaps": [{**market, "maxIn": 7, "maxOut": 8}],
                            },
                        }
                    ],
                }
            }
        }
        with patch("ipor_fusion.morpho_api.urlopen") as mock_open:
            mock_resp = MagicMock()
            mock_resp.read.return_value = json.dumps(body).encode()
            mock_open.return_value.__enter__.return_value = mock_resp

            result = fetch_market(parse_morpho_market_id(MARKET_ID), 1)

        assert result.market_id == "0x" + MARKET_ID.lower()
        vault = result.vaults[0]
        assert (vault.supply_assets, vault.supply_cap) == (123, 456)
        assert vault.flow_cap is not None
        assert (vault.flow_cap.max_in, vault.flow_cap.max_out) == (7, 8)

    def test_fetch_market_handles_missing_market(self):
        with patch("ipor_fusion.morpho_api.urlopen") as mock_open:
            mock_resp = MagicMock()
            mock_resp.read.return_value = json.dumps(
                {"data": {"marketById": None}}
            ).encode()
            mock_open.return_value.__enter__.return_value = mock_resp

            try:
                fetch_market(MARKET_ID, 1)
            except MorphoApiError as exc:
                assert "not found" in str(exc)
            else:
                raise AssertionError("expected MorphoApiError")

    def test_fetch_market_propagates_graphql_errors(self):
        with patch("ipor_fusion.morpho_api.urlopen") as mock_open:
            mock_resp = MagicMock()
            mock_resp.read.return_value = json.dumps(
                {"errors": [{"message": "bad query"}]}
            ).encode()
            mock_open.return_value.__enter__.return_value = mock_resp

            try:
                fetch_market(MARKET_ID, 1)
            except MorphoApiError as exc:
                assert "bad query" in str(exc)
            else:
                raise AssertionError("expected MorphoApiError")

    def test_fetch_market_handles_vault_without_public_allocator(self):
        body = {
            "data": {
                "marketById": {
                    "marketId": "0x" + MARKET_ID,
                    "lltv": "0",
                    "loanAsset": {
                        "address": LOAN_TOKEN,
                        "symbol": "USDC",
                        "decimals": 6,
                    },
                    "collateralAsset": {
                        "address": COLLATERAL_TOKEN,
                        "symbol": "X",
                        "decimals": 18,
                    },
                    "oracle": {"address": ORACLE},
                    "irmAddress": IRM,
                    "state": _NO_FLOW_STATE,
                    "supplyingVaults": [
                        {
                            "address": VAULT_ADDR,
                            "symbol": "v",
                            "name": "v",
                            "asset": {"symbol": "USDC", "decimals": 6},
                            "state": {"totalAssets": 0, "allocation": []},
                            "publicAllocatorConfig": None,
                        }
                    ],
                }
            }
        }
        with patch("ipor_fusion.morpho_api.urlopen") as mock_open:
            mock_resp = MagicMock()
            mock_resp.read.return_value = json.dumps(body).encode()
            mock_open.return_value.__enter__.return_value = mock_resp

            result = fetch_market(MARKET_ID, 1)

        assert result.vaults[0].flow_cap is None
        assert result.vaults[0].supply_assets == 0


# ── meta-morpho subcommand + fetch_vault ──────────────────────────────


def _v2_id_data_for(loan, collateral, oracle, irm, lltv):
    """Encode an idData payload as Vault V2 does for MarketV1 caps."""
    return (
        "0x"
        + encode(
            [
                "string",
                "address",
                "address",
                "address",
                "address",
                "address",
                "uint256",
            ],
            ["this/marketParams", loan, loan, collateral, oracle, irm, lltv],
        ).hex()
    )


def _v2_response():
    return {
        "data": {
            "vaultV2ByAddress": {
                "address": "0xB885F6d448dA7E2C642Ec31190B629E40E87B069",
                "name": "Yearn OG USDC",
                "symbol": "yOG-USDC-V2",
                "asset": {"address": LOAN_TOKEN, "symbol": "USDC", "decimals": 6},
                "totalAssets": 857_498_945_341,
                "idleAssets": 0,
                "liquidity": 844_616_692_135,
                "sharePrice": 1.018620,
                "performanceFee": 0,
                "performanceFeeRecipient": "0x" + "0" * 40,
                "managementFee": 0,
                "managementFeeRecipient": "0x" + "0" * 40,
                "maxApy": 1.71,
                "owner": {"address": "0x" + "1" * 40},
                "curator": {"address": "0x" + "2" * 40},
                "allocators": [{"allocator": {"address": "0x" + "3" * 40}}],
                "sentinels": [],
                "liquidityAdapter": {
                    "__typename": "MorphoMarketV1Adapter",
                    "address": "0x" + "5" * 40,
                    "type": "MorphoMarketV1",
                    "assets": 100,
                },
                "adapters": {
                    "items": [
                        {
                            "__typename": "MorphoMarketV1Adapter",
                            "address": "0x" + "5" * 40,
                            "type": "MorphoMarketV1",
                            "assets": 100,
                        }
                    ]
                },
                "caps": {
                    "items": [
                        {
                            "id": "0xcap0",
                            "idData": _v2_id_data_for(
                                LOAN_TOKEN,
                                COLLATERAL_TOKEN,
                                ORACLE,
                                IRM,
                                915 * 10**15,
                            ),
                            "type": "MarketV1",
                            "absoluteCap": 1_500_000_000_000,
                            "relativeCap": "1000000000000000000",
                            "allocation": 57,
                        },
                        {
                            "id": "0xcap1",
                            "idData": "0x",
                            "type": "Adapter",
                            "absoluteCap": 1000,
                            "relativeCap": "1000000000000000000",
                            "allocation": 0,
                        },
                    ]
                },
            }
        }
    }


def _api_info(*bodies):
    """The snapshot the deprecated API client parses from ``bodies``, served
    to the CLI as the on-chain read would return it."""
    replies = iter(bodies)

    def answer(*_args, **_kwargs):
        resp = MagicMock()
        resp.read.return_value = json.dumps(next(replies)).encode()
        ctx_mgr = MagicMock()
        ctx_mgr.__enter__.return_value = resp
        return ctx_mgr

    with patch("ipor_fusion.morpho_api.urlopen", side_effect=answer):
        return fetch_vault(VAULT_ADDR, ChainId(1))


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
            _api_info(_v2_response()),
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

    def test_v2_market_filter_keeps_only_match(self, tmp_path, monkeypatch):
        _setup_provider(tmp_path, monkeypatch)
        body = _v2_response()
        with patch("ipor_fusion.morpho_api.urlopen") as mock_open:
            mock_resp = MagicMock()
            mock_resp.read.return_value = json.dumps(body).encode()
            mock_open.return_value.__enter__.return_value = mock_resp

            v = fetch_vault("0xB885F6d448dA7E2C642Ec31190B629E40E87B069", 1)

        market_caps = [c for c in v.caps if c.cap_type == "MarketV1"]
        assert len(market_caps) == 1
        cap = market_caps[0]
        assert cap.loan_token == LOAN_TOKEN
        assert cap.collateral_token == COLLATERAL_TOKEN
        assert cap.lltv == 915 * 10**15
        assert cap.market_id is not None
        assert cap.market_id.startswith("0x")
        assert cap.absolute_cap == 1_500_000_000_000
        assert cap.allocation == 57
        assert cap.room == 1_500_000_000_000 - 57

    def test_renders_v1_vault_when_v2_not_found(self, tmp_path, monkeypatch):
        _setup_provider(tmp_path, monkeypatch)
        v2_not_found = {
            "data": {"vaultV2ByAddress": None},
            "errors": [{"status": "NOT_FOUND"}],
        }
        v1_body = {
            "data": {
                "vaultByAddress": {
                    "address": VAULT_ADDR,
                    "name": "Test V1 Vault",
                    "symbol": "tv1",
                    "asset": {"address": LOAN_TOKEN, "symbol": "USDC", "decimals": 6},
                    "state": {
                        "totalAssets": 1_000_000_000,
                        "fee": 10**17,
                        "owner": "0x" + "1" * 40,
                        "curator": "0x" + "2" * 40,
                        "guardian": "0x" + "3" * 40,
                        "feeRecipient": "0x" + "4" * 40,
                        "allocation": [
                            {
                                "market": {
                                    "marketId": "0x" + MARKET_ID,
                                    "lltv": "915000000000000000",
                                    "loanAsset": {"symbol": "USDC", "decimals": 6},
                                    "collateralAsset": {"symbol": "WOUSD"},
                                    "state": {
                                        "supplyAssets": 1000,
                                        "borrowAssets": 500,
                                        "supplyApy": 0.03,
                                    },
                                },
                                "supplyAssets": 0,
                                "supplyCap": 1_500_000_000_000,
                            }
                        ],
                    },
                    "allocators": [{"address": PUBLIC_ALLOCATOR_ETH}],
                    "publicAllocatorConfig": {
                        "fee": 0,
                        "admin": ADMIN_ADDR,
                        "flowCaps": [
                            {
                                "market": {"marketId": "0x" + MARKET_ID},
                                "maxIn": 750_000_000_000,
                                "maxOut": 0,
                            }
                        ],
                    },
                }
            }
        }
        result, _, _ = _meta_morpho(
            _api_info(v2_not_found, v1_body), VAULT_ADDR, "--chain", "1"
        )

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
            _api_info(_v2_response()), VAULT_ADDR, "--chain", "1", "--block", "123"
        )

        assert result.exit_code == 0, result.output
        pinned = ctx_cls.from_url.return_value.at_block
        pinned.assert_called_once_with(123)
        reader.assert_called_once_with(pinned.return_value, VAULT_ADDR)

    def test_json_output_v2(self, tmp_path, monkeypatch):
        _setup_provider(tmp_path, monkeypatch)

        result, _, _ = _meta_morpho(
            _api_info(_v2_response()),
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


class TestMorphoApiAddresses:
    def _raw(self, oracle: str) -> dict:
        return {
            "marketId": "0x" + MARKET_ID,
            "lltv": "915000000000000000",
            "loanAsset": {"address": LOAN_TOKEN.lower(), "symbol": "U", "decimals": 6},
            "collateralAsset": {
                "address": COLLATERAL_TOKEN,
                "symbol": "C",
                "decimals": 18,
            },
            "oracle": {"address": oracle},
            "irmAddress": IRM.lower(),
            "state": _NO_FLOW_STATE,
            "supplyingVaults": [],
        }

    def test_addresses_are_checksummed(self):
        market = _parse_market(self._raw(ORACLE.lower()))
        assert market.loan_token == LOAN_TOKEN
        assert market.oracle == ORACLE
        assert market.irm == IRM

    def test_a_malformed_address_is_an_api_error(self):
        with pytest.raises(MorphoApiError):
            _parse_market(self._raw("invalid oracle"))


def _answer(monkeypatch: pytest.MonkeyPatch, body: bytes) -> None:
    """Make every Morpho API request answer ``body``."""
    resp = MagicMock()
    resp.read.return_value = body
    opened = MagicMock()
    opened.__enter__.return_value = resp
    monkeypatch.setattr(
        "ipor_fusion.morpho_api.urlopen", MagicMock(return_value=opened)
    )


class TestMorphoApiResponseShape:
    """Every way an answer can fail to match the query surfaces from
    `fetch_market` / `fetch_vault` as `MorphoApiError`, never as the parser's
    KeyError, TypeError or ValueError."""

    MARKET = parse_morpho_market_id(MARKET_ID)

    @staticmethod
    def _market(**overrides) -> bytes:
        raw = TestMorphoApiAddresses()._raw(ORACLE) | overrides
        return json.dumps({"data": {"marketById": raw}}).encode()

    @pytest.mark.parametrize(
        "overrides",
        [
            {"loanAsset": {"symbol": "U", "decimals": 6}},
            {"loanAsset": None},
            {"lltv": "not a number"},
            # 1e309 in the JSON text loads as inf, which int() cannot convert
            {"lltv": float("inf")},
            {"state": {"supplyAssets": float("inf")}},
            {"supplyingVaults": [{"name": "no address"}]},
            {"state": ["not an object"]},
            {"supplyingVaults": "not an array"},
            {"loanAsset": {"address": LOAN_TOKEN, "symbol": 7, "decimals": 6}},
            {"lltv": [915]},
            {"state": {"utilization": {"value": 0.5}}},
        ],
        ids=[
            "missing-key",
            "null-object",
            "bad-int",
            "overflow",
            "state-overflow",
            "vault-missing-key",
            "list",
            "not-an-array",
            "symbol-not-text",
            "int-not-a-number",
            "float-not-a-number",
        ],
    )
    def test_malformed_market_is_an_api_error(self, monkeypatch, overrides):
        _answer(monkeypatch, self._market(**overrides))
        with pytest.raises(MorphoApiError, match="unexpected response"):
            fetch_market(self.MARKET, ChainId(1))

    @pytest.mark.parametrize(
        "body",
        [b"[1, 2]", b"\xff\xfe\x00", b"{not json", b'{"errors": ["boom"]}'],
        ids=["not-an-object", "not-utf8", "invalid-json", "error-not-an-object"],
    )
    def test_malformed_body_is_an_api_error(self, monkeypatch, body):
        _answer(monkeypatch, body)
        with pytest.raises(MorphoApiError):
            fetch_market(self.MARKET, ChainId(1))
        with pytest.raises(MorphoApiError):
            fetch_vault(VAULT_ADDR, ChainId(1))

    @pytest.mark.parametrize(
        ("field", "value"),
        [("adapters", ["not an object"]), ("totalAssets", float("inf"))],
        ids=["list", "overflow"],
    )
    def test_malformed_vault_is_an_api_error(self, monkeypatch, field, value):
        body = _v2_response()
        body["data"]["vaultV2ByAddress"][field] = value
        _answer(monkeypatch, json.dumps(body).encode())
        with pytest.raises(MorphoApiError, match="unexpected response"):
            fetch_vault(VAULT_ADDR, ChainId(1))

    def test_a_dropped_connection_is_an_api_error(self, monkeypatch):
        monkeypatch.setattr(
            "ipor_fusion.morpho_api.urlopen",
            MagicMock(side_effect=ConnectionResetError("reset by peer")),
        )
        with pytest.raises(MorphoApiError, match="unreachable"):
            fetch_market(self.MARKET, ChainId(1))

    def test_api_error_is_an_sdk_error_and_still_a_runtime_error(self):
        assert issubclass(MorphoApiError, IporFusionError)
        assert issubclass(MorphoApiError, RuntimeError)
        assert not issubclass(MorphoApiError, ValueError)
