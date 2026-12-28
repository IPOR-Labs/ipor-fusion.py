"""`FusionInstance.from_dict` parses a stored instance back into its typed
fields instead of passing raw JSON strings into role-typed addresses."""

from __future__ import annotations

from dataclasses import asdict

import pytest
from _addresses import miscased
from eth_abi import encode as abi_encode
from eth_utils import keccak, to_checksum_address
from hexbytes import HexBytes

from ipor_fusion.core.fusion_factory import FusionFactory, FusionInstance


def _stored() -> dict:
    address = {
        name: "0x" + f"{i:02x}" * 20
        for i, name in enumerate(
            [
                "underlying_token",
                "initial_owner",
                "plasma_vault",
                "plasma_vault_base",
                "access_manager",
                "fee_manager",
                "rewards_manager",
                "withdraw_manager",
                "context_manager",
                "price_manager",
            ],
            start=0xA1,
        )
    }
    return {
        "index": 3,
        "version": 2,
        "asset_name": "IPOR USDC",
        "asset_symbol": "ipUSDC",
        "asset_decimals": 8,
        "underlying_token_symbol": "USDC",
        "underlying_token_decimals": 6,
        **address,
    }


def test_from_dict_checksums_every_address_and_round_trips():
    stored = _stored()
    instance = FusionInstance.from_dict(stored)
    assert instance.plasma_vault == to_checksum_address(stored["plasma_vault"])
    assert instance.access_manager == to_checksum_address(stored["access_manager"])
    assert instance.price_manager == to_checksum_address(stored["price_manager"])
    assert FusionInstance.from_dict(asdict(instance)) == instance


@pytest.mark.parametrize(
    ("change", "match"),
    [
        (lambda d: d.pop("plasma_vault"), "missing"),
        (lambda d: d.update(extra=1), "extra"),
        (lambda d: d.update(plasma_vault="0x1234"), "address"),
        (lambda d: d.update(plasma_vault=" " + d["plasma_vault"]), "address"),
        (lambda d: d.update(plasma_vault=miscased(d["plasma_vault"])), "checksum"),
        (lambda d: d.update(price_manager=miscased(d["price_manager"])), "checksum"),
        (lambda d: d.update(asset_decimals="8"), "integer"),
        (lambda d: d.update(index=True), "integer"),
        (lambda d: d.update(asset_symbol=None), "string"),
    ],
)
def test_from_dict_rejects_a_malformed_field(change, match):
    stored = _stored()
    change(stored)
    with pytest.raises(ValueError, match=match):
        FusionInstance.from_dict(stored)


_FACTORY = to_checksum_address("0x" + "fa" * 20)
_TEXT_FIELDS = ("asset_name", "asset_symbol", "underlying_token_symbol")
_HOSTILE = "IPOR\n\x1b[31m\u202eUSDC\u200b"
_CLEAN = "IPOR [31mUSDC"


def _instance_values(texts: dict[str, str]) -> list:
    address = ["0x" + f"{i:02x}" * 20 for i in range(1, 11)]
    name, symbol, underlying_symbol = (texts[f] for f in _TEXT_FIELDS)
    return [
        3,
        2,
        name,
        symbol,
        8,
        address[0],
        underlying_symbol,
        6,
        *address[1:],
    ]


_INSTANCE_TYPES = (
    "(uint256,uint256,string,string,uint8,address,string,uint8,"
    "address,address,address,address,address,address,address,address,address)"
)


def _from_preview(texts: dict[str, str], method: str) -> FusionInstance:
    clone = getattr(FusionFactory(_FACTORY), method)
    call = clone(
        asset_name="n",
        asset_symbol="s",
        underlying_token=_FACTORY,
        redemption_delay_seconds=0,
        owner=_FACTORY,
    )
    return call.decode(abi_encode([_INSTANCE_TYPES], [_instance_values(texts)]))


def _from_result(texts: dict[str, str]) -> FusionInstance:
    raw = abi_encode([_INSTANCE_TYPES], [_instance_values(texts)])
    return FusionFactory.decode_clone_result(raw)


def _from_receipt(texts: dict[str, str]) -> FusionInstance:
    values = _instance_values(texts)

    def log(signature: str, types: list[str], data: list) -> dict:
        return {
            "address": _FACTORY,
            "topics": [HexBytes(keccak(text=signature))],
            "data": HexBytes(abi_encode(types, data)),
        }

    # index .. initialOwner, plasmaVault, plasmaVaultBase, then feeManager
    created = [*values[:11], values[12]]
    created_types = _INSTANCE_TYPES.strip("()").split(",")[:11] + ["address"]
    other = values[9]
    logs = [
        log(f"FusionInstanceCreated({','.join(created_types)})", created_types, created)
    ]
    for name, types, data in (
        ("AccessManagerCreated", ["uint256", "address", "uint256"], [3, other, 0]),
        ("RewardsManagerCreated", ["uint256"] + ["address"] * 3, [3] + [other] * 3),
        ("WithdrawManagerCreated", ["uint256"] + ["address"] * 2, [3] + [other] * 2),
        ("ContextManagerCreated", ["uint256", "address", "address[]"], [3, other, []]),
        ("PriceManagerCreated", ["uint256"] + ["address"] * 2, [3] + [other] * 2),
    ):
        logs.append(log(f"{name}({','.join(types)})", types, data))
    return FusionFactory(_FACTORY).decode_clone_receipt({"logs": logs})


_ROUTES = {
    "clone": lambda texts: _from_preview(texts, "clone"),
    "clone_supervised": lambda texts: _from_preview(texts, "clone_supervised"),
    "decode_clone_result": _from_result,
    "decode_clone_receipt": _from_receipt,
}


@pytest.mark.parametrize("field", _TEXT_FIELDS)
@pytest.mark.parametrize("route", _ROUTES)
@pytest.mark.parametrize(
    ("raw", "clean"),
    [(_HOSTILE, _CLEAN), ("a" * 300, "a" * 256 + "\u2026"), ("", "")],
    ids=["control", "overlong", "empty"],
)
def test_chain_text_is_sanitized_on_every_route(route, field, raw, clean):
    texts = dict.fromkeys(_TEXT_FIELDS, "ok") | {field: raw}
    instance = _ROUTES[route](texts)
    assert getattr(instance, field) == clean
    assert FusionInstance.from_dict(asdict(instance)) == instance


def test_decode_clone_calldata_keeps_the_raw_text():
    factory = FusionFactory(_FACTORY)
    arguments = {
        "asset_name": _HOSTILE,
        "asset_symbol": "a" * 300,
        "underlying_token": _FACTORY,
        "redemption_delay_seconds": 0,
        "owner": _FACTORY,
    }
    calldata = factory.clone(**arguments).calldata
    decoded = factory.decode_clone_calldata(calldata)
    assert (decoded.asset_name, decoded.asset_symbol) == (_HOSTILE, "a" * 300)
