"""FusionFactory.clone() calldata encoding + live BASE eth_call preview.

Two test paths:

  * `test_clone_calldata_*` — pure encoding, no RPC. Each test pulls
    `factory.clone(...).calldata` from a bare wrapper instance (no ctx) and
    asserts the selector + length layout matches the deployed BASE impl
    signature (0x8697b10a).

  * `test_simulate_clone_*_base` — uses the `web3_base` session fixture
    (set via `BASE_PROVIDER_URL`) to run `factory.clone(...).call(ctx)`,
    decoding the 17-field `FusionInstance` tuple. eth_call is read-only
    so the state-dependent CREATE addresses returned for the current factory
    index are stable within that block; running it twice returns the same
    addresses.

References:
- Real impl bytecode selector grep (2026-05-12) confirms 6-arg `clone(...)`
  on the deployed proxy 0x1455717668fA96534f675856347A973fA907e922.
- Older registry shape (5-arg) is stale — ignore.
"""

from __future__ import annotations

import logging
from dataclasses import astuple, replace

import pytest
from _live import archive_context
from eth_abi import encode as abi_encode
from eth_utils import function_signature_to_4byte_selector
from hexbytes import HexBytes
from web3 import Web3

from ipor_fusion import Web3Context
from ipor_fusion.core import CloneArgs, FactoryAddresses, FusionFactory
from ipor_fusion.core.fusion_factory import _FUSION_INSTANCE_TUPLE_TYPE

LOG = logging.getLogger(__name__)

BASE_FUSION_FACTORY = Web3.to_checksum_address(
    "0x1455717668fA96534f675856347A973fA907e922"
)
BASE_USDC = Web3.to_checksum_address("0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913")
SAMPLE_OWNER = Web3.to_checksum_address("0x533ac556E288625B267bD71B7928E0a8B46DcE82")
# A clone mined on Base: instance 304.
LIVE_CLONE_TX = "0x78401c34dc1aaa64dba22d21b5e18b9d68be4fe2267244b23bdc864e613ef240"
LIVE_CLONE_BLOCK = 66933464


def _address(byte: int):
    return Web3.to_checksum_address("0x" + f"{byte:02x}" * 20)


def _event_log(emitter, signature, abi_types, values):
    return {
        "address": emitter,
        "topics": [HexBytes(Web3.keccak(text=signature))],
        "data": HexBytes(abi_encode(abi_types, values)),
    }


def _clone_receipt(*, component_index: int = 138):
    instance_types = [
        "uint256",
        "uint256",
        "string",
        "string",
        "uint8",
        "address",
        "string",
        "uint8",
        "address",
        "address",
        "address",
        "address",
    ]
    return {
        "logs": [
            _event_log(
                _address(20),
                "AccessManagerCreated(uint256,address,uint256)",
                ["uint256", "address", "uint256"],
                [component_index, _address(12), 0],
            ),
            _event_log(
                _address(21),
                "RewardsManagerCreated(uint256,address,address,address)",
                ["uint256", "address", "address", "address"],
                [component_index, _address(14), _address(12), _address(10)],
            ),
            _event_log(
                _address(22),
                "WithdrawManagerCreated(uint256,address,address)",
                ["uint256", "address", "address"],
                [component_index, _address(15), _address(12)],
            ),
            _event_log(
                _address(23),
                "ContextManagerCreated(uint256,address,address[])",
                ["uint256", "address", "address[]"],
                [component_index, _address(16), []],
            ),
            _event_log(
                _address(24),
                "PriceManagerCreated(uint256,address,address)",
                ["uint256", "address", "address"],
                [component_index, _address(17), _address(25)],
            ),
            _event_log(
                BASE_FUSION_FACTORY,
                "FusionInstanceCreated(uint256,uint256,string,string,uint8,address,"
                "string,uint8,address,address,address,address)",
                instance_types,
                [
                    138,
                    8,
                    "IPOR USDC Vault",
                    "ipUSDC",
                    8,
                    BASE_USDC,
                    "USDC",
                    6,
                    SAMPLE_OWNER,
                    _address(10),
                    _address(11),
                    _address(13),
                ],
            ),
        ]
    }


def _bare_factory() -> FusionFactory:
    """The Base FusionFactory wrapper: an address, no context."""
    return FusionFactory(BASE_FUSION_FACTORY)


# --- pure encoding ----------------------------------------------------------


def test_clone_calldata_selector_matches_deployed():
    """Selector 0x8697b10a — verified against impl bytecode."""
    calldata = (
        _bare_factory()
        .clone(
            asset_name="IPOR USDC Vault",
            asset_symbol="ipUSDC",
            underlying_token=BASE_USDC,
            redemption_delay_seconds=86400,
            owner=SAMPLE_OWNER,
            dao_fee_package_index=0,
        )
        .calldata
    )
    assert calldata[:4].hex() == "8697b10a"


def test_clone_calldata_length_signals_six_args():
    """6-arg signature → selector (4) + 2 dynamic string offsets + 4 static
    args + 2 string heads (length+padded data). 4-arg or 5-arg variants
    would have a different byte count."""
    calldata = (
        _bare_factory()
        .clone(
            asset_name="A",
            asset_symbol="B",
            underlying_token=BASE_USDC,
            redemption_delay_seconds=0,
            owner=SAMPLE_OWNER,
        )
        .calldata
    )
    # 4 selector + 6 head slots (32 each = 192) + 2 string tails (32 len + 32 data = 64 each)
    assert len(calldata) == 4 + 6 * 32 + 2 * 64


def test_clone_calldata_defaults_dao_fee_to_zero():
    factory = _bare_factory()
    with_default = factory.clone(
        asset_name="x",
        asset_symbol="y",
        underlying_token=BASE_USDC,
        redemption_delay_seconds=0,
        owner=SAMPLE_OWNER,
    ).calldata
    with_explicit_zero = factory.clone(
        asset_name="x",
        asset_symbol="y",
        underlying_token=BASE_USDC,
        redemption_delay_seconds=0,
        owner=SAMPLE_OWNER,
        dao_fee_package_index=0,
    ).calldata
    assert with_default == with_explicit_zero


# --- public decoder helper --------------------------------------------------


def test_decode_clone_result_round_trip():
    """`FusionFactory.decode_clone_result(bytes)` is the public entry-point
    for off-context flows (agent runtimes broadcasting via external signer,
    replaying preview at a historical block). Round-trips through `eth_abi`
    encoding and the EIP-55 normalizer."""
    plasma_vault_lc = "0x" + "a1" * 20
    access_manager_lc = "0x" + "b2" * 20
    raw = abi_encode(
        [_FUSION_INSTANCE_TUPLE_TYPE],
        [
            (
                138,
                8,
                "IPOR USDC Vault",
                "ipUSDC",
                8,
                str(BASE_USDC).lower(),
                "USDC",
                6,
                str(SAMPLE_OWNER).lower(),
                plasma_vault_lc,
                "0x" + "33" * 20,
                access_manager_lc,
                "0x" + "44" * 20,
                "0x" + "55" * 20,
                "0x" + "66" * 20,
                "0x" + "77" * 20,
                "0x" + "88" * 20,
            )
        ],
    )
    inst = FusionFactory.decode_clone_result(raw)
    assert inst.index == 138
    assert inst.version == 8
    assert inst.asset_name == "IPOR USDC Vault"
    assert inst.asset_symbol == "ipUSDC"
    # Addresses normalized to EIP-55 (not raw lowercase from eth_abi).
    assert inst.underlying_token == BASE_USDC
    assert inst.initial_owner == SAMPLE_OWNER
    assert inst.plasma_vault == Web3.to_checksum_address(plasma_vault_lc)
    assert inst.access_manager == Web3.to_checksum_address(access_manager_lc)


def test_decode_clone_receipt_returns_addresses_created_by_transaction():
    factory = _bare_factory()
    instance = factory.decode_clone_receipt(_clone_receipt())

    assert instance.index == 138
    assert instance.plasma_vault == _address(10)
    assert instance.plasma_vault_base == _address(11)
    assert instance.access_manager == _address(12)
    assert instance.fee_manager == _address(13)
    assert instance.rewards_manager == _address(14)
    assert instance.withdraw_manager == _address(15)
    assert instance.context_manager == _address(16)
    assert instance.price_manager == _address(17)


def test_decode_clone_receipt_rejects_component_from_another_instance():
    factory = _bare_factory()
    receipt = _clone_receipt(component_index=139)

    with pytest.raises(ValueError, match="AccessManagerCreated.*found 0"):
        factory.decode_clone_receipt(receipt)


def test_decode_clone_receipt_rejects_another_factory_proxy():
    factory = _bare_factory()
    receipt = _clone_receipt()
    receipt["logs"][-1]["address"] = _address(99)

    with pytest.raises(ValueError, match="FusionInstanceCreated.*found 0"):
        factory.decode_clone_receipt(receipt)


def _fixture_factories() -> FactoryAddresses:
    """The emitters of `_clone_receipt()`'s component logs; the vault and fee
    manager factories emit nothing the decoder reads."""
    return FactoryAddresses(
        access_manager_factory=_address(20),
        plasma_vault_factory=_address(30),
        fee_manager_factory=_address(31),
        withdraw_manager_factory=_address(22),
        rewards_manager_factory=_address(21),
        context_manager_factory=_address(23),
        price_manager_factory=_address(24),
    )


def test_decode_clone_receipt_with_matching_factories():
    factory = _bare_factory()

    instance = factory.decode_clone_receipt(
        _clone_receipt(), component_factories=_fixture_factories()
    )

    assert instance == factory.decode_clone_receipt(_clone_receipt())


@pytest.mark.parametrize(
    ("factory_field", "event"),
    [
        ("access_manager_factory", "AccessManagerCreated"),
        ("rewards_manager_factory", "RewardsManagerCreated"),
        ("withdraw_manager_factory", "WithdrawManagerCreated"),
        ("context_manager_factory", "ContextManagerCreated"),
        ("price_manager_factory", "PriceManagerCreated"),
    ],
)
def test_decode_clone_receipt_rejects_component_from_another_factory(
    factory_field, event
):
    factories = replace(_fixture_factories(), **{factory_field: _address(99)})

    with pytest.raises(ValueError, match=rf"{event}.* from {_address(99)}; found 0"):
        _bare_factory().decode_clone_receipt(
            _clone_receipt(), component_factories=factories
        )


def _extra_access_manager_log(emitter):
    """An `AccessManagerCreated` for `_clone_receipt()`'s instance, naming
    another access manager."""
    return _event_log(
        emitter,
        "AccessManagerCreated(uint256,address,uint256)",
        ["uint256", "address", "uint256"],
        [138, _address(97), 0],
    )


def test_decode_clone_receipt_with_factories_ignores_a_look_alike_log():
    factory = _bare_factory()
    receipt = _clone_receipt()
    receipt["logs"].insert(0, _extra_access_manager_log(_address(98)))

    with pytest.raises(ValueError, match="AccessManagerCreated.*found 2"):
        factory.decode_clone_receipt(receipt)
    instance = factory.decode_clone_receipt(
        receipt, component_factories=_fixture_factories()
    )
    assert instance.access_manager == _address(12)


def test_decode_clone_receipt_with_factories_rejects_a_second_log_of_the_factory():
    receipt = _clone_receipt()
    receipt["logs"].insert(0, _extra_access_manager_log(_address(20)))

    with pytest.raises(
        ValueError, match=rf"AccessManagerCreated.* from {_address(20)}; found 2"
    ):
        _bare_factory().decode_clone_receipt(
            receipt, component_factories=_fixture_factories()
        )


def test_get_factory_addresses_calldata_is_the_bare_selector():
    """Selector 0x1ed71313 — answered by the factory proxy of every registry
    chain (eth_call, 2026-12-07)."""
    call = _bare_factory().get_factory_addresses()

    assert call.to == BASE_FUSION_FACTORY
    assert call.calldata.hex() == "1ed71313"


def test_get_factory_addresses_decodes_every_field_in_struct_order():
    # Lowercase hex with letters, so an unchecksummed field fails the compare.
    lowercase = ["0x" + f"{byte:02x}" * 20 for byte in range(0xA1, 0xA8)]
    raw = abi_encode(["(" + ",".join(["address"] * 7) + ")"], [tuple(lowercase)])

    factories = _bare_factory().get_factory_addresses().decode(raw)

    assert astuple(factories) == tuple(
        Web3.to_checksum_address(address) for address in lowercase
    )
    assert factories.access_manager_factory == Web3.to_checksum_address(lowercase[0])
    assert factories.price_manager_factory == Web3.to_checksum_address(lowercase[6])


# --- live eth_call preview (no gas, no state change) ------------------------


def test_simulate_clone_preview_base(web3_base):
    """eth_call against IporFusionFactoryProxy on BASE — decodes FusionInstance
    and verifies the returned CREATE address layout."""
    ctx = Web3Context(web3=web3_base, chain_id=8453, signer=SAMPLE_OWNER)
    factory = FusionFactory(BASE_FUSION_FACTORY)
    instance = factory.clone(
        asset_name="IPOR USDC Vault",
        asset_symbol="ipUSDC",
        underlying_token=BASE_USDC,
        redemption_delay_seconds=86400,
        owner=SAMPLE_OWNER,
        dao_fee_package_index=0,
    ).call(ctx)

    # Sanity on structural fields.
    assert instance.index > 0
    assert instance.version >= 1
    assert instance.asset_name == "IPOR USDC Vault"
    assert instance.asset_symbol == "ipUSDC"
    assert instance.underlying_token == BASE_USDC
    assert instance.underlying_token_symbol == "USDC"  # noqa: S105  # token symbol, not a secret
    assert instance.underlying_token_decimals == 6
    assert instance.initial_owner == SAMPLE_OWNER

    # All 8 cloned addresses must be non-zero.
    cloned = [
        instance.plasma_vault,
        instance.plasma_vault_base,
        instance.access_manager,
        instance.fee_manager,
        instance.rewards_manager,
        instance.withdraw_manager,
        instance.context_manager,
        instance.price_manager,
    ]
    for addr in cloned:
        assert int(addr, 16) != 0, f"unexpected zero address in clone preview: {addr}"
        assert len(addr) == 42

    LOG.info(
        "clone preview: index=%d version=%d plasmaVault=%s",
        instance.index,
        instance.version,
        instance.plasma_vault,
    )


def test_simulate_clone_two_calls_same_index(web3_base):
    """eth_call is read-only — calling clone() twice without intervening
    state changes returns the same FusionInstance.index (factory storage
    not mutated)."""
    ctx = Web3Context(web3=web3_base, chain_id=8453, signer=SAMPLE_OWNER)
    factory = FusionFactory(BASE_FUSION_FACTORY)
    first = factory.clone(
        asset_name="a",
        asset_symbol="b",
        underlying_token=BASE_USDC,
        redemption_delay_seconds=86400,
        owner=SAMPLE_OWNER,
    ).call(ctx)
    second = factory.clone(
        asset_name="a",
        asset_symbol="b",
        underlying_token=BASE_USDC,
        redemption_delay_seconds=86400,
        owner=SAMPLE_OWNER,
    ).call(ctx)
    assert first.index == second.index, (
        "eth_call must not mutate the factory index; got "
        f"first={first.index} second={second.index}"
    )


def test_simulate_get_factory_addresses_base(web3_base):
    """The Base proxy names seven distinct component factories, each with code."""
    ctx = Web3Context(web3=web3_base, chain_id=8453)
    factories = FusionFactory(BASE_FUSION_FACTORY).get_factory_addresses().call(ctx)

    addresses = astuple(factories)
    assert len(set(addresses)) == 7
    for address in addresses:
        assert web3_base.eth.get_code(address), f"no code at {address}"


def test_decode_clone_receipt_binds_factories_base():
    """A mined Base clone: each component log comes from the factory the proxy
    named at the receipt's block."""
    ctx = archive_context("BASE_PROVIDER_URL", LIVE_CLONE_BLOCK, BASE_FUSION_FACTORY)
    receipt = ctx.web3.eth.get_transaction_receipt(LIVE_CLONE_TX)
    assert receipt["blockNumber"] == LIVE_CLONE_BLOCK
    factory = FusionFactory(BASE_FUSION_FACTORY)
    factories = factory.get_factory_addresses().call(ctx, block=receipt["blockHash"])

    instance = factory.decode_clone_receipt(receipt, component_factories=factories)

    assert instance.index == 304
    assert instance.plasma_vault == Web3.to_checksum_address(
        "0x26D9E7951E06A42B4b32c9580cb88A960bA851A7"
    )
    assert instance.access_manager == Web3.to_checksum_address(
        "0xB42550F844BE1C5A46B83784fDeddD3Cb6c89291"
    )
    assert instance.price_manager == Web3.to_checksum_address(
        "0x737D3512Ad1FD121028DA1845468555bede992EB"
    )


def test_clone_func_sig_constant_matches_deployed_selector():
    """`CLONE_FUNC_SIG` is the single source of truth — derived selector
    must equal the deployed impl bytecode selector and the
    `CLONE_SELECTOR` byte constant."""
    derived = function_signature_to_4byte_selector(FusionFactory.CLONE_FUNC_SIG)
    assert derived.hex() == "8697b10a"
    assert FusionFactory.CLONE_SELECTOR == derived


def test_decode_clone_calldata_round_trip():
    """Build calldata via `clone(...).calldata`, decode back to `CloneArgs`,
    assert all 6 fields survive ABI encoding round-trip (incl. EIP-55
    normalization on address fields)."""
    encoded = (
        _bare_factory()
        .clone(
            asset_name="IPOR USDC Vault",
            asset_symbol="ipUSDC",
            underlying_token=BASE_USDC,
            redemption_delay_seconds=86400,
            owner=SAMPLE_OWNER,
            dao_fee_package_index=2,
        )
        .calldata
    )
    args = FusionFactory.decode_clone_calldata(encoded)
    assert isinstance(args, CloneArgs)
    assert args.asset_name == "IPOR USDC Vault"
    assert args.asset_symbol == "ipUSDC"
    assert args.underlying_token == BASE_USDC
    assert args.redemption_delay_seconds == 86400
    assert args.owner == SAMPLE_OWNER
    assert args.dao_fee_package_index == 2


def test_decode_clone_calldata_rejects_unknown_selector():
    """Selector mismatch raises — guards callers that route by tx selector."""
    with pytest.raises(ValueError, match="does not match"):
        FusionFactory.decode_clone_calldata(b"\xde\xad\xbe\xef" + b"\x00" * 32)


def test_decode_clone_calldata_rejects_short_calldata():
    """Calldata too short for a selector also raises (no silent garbage)."""
    with pytest.raises(ValueError, match="does not match"):
        FusionFactory.decode_clone_calldata(b"\x86\x97\xb1")


def test_wrapper_builds_clone_calldata_offline():
    """`FusionFactory(addr)` is an address and nothing chain-bound: the clone
    Call targets the factory and its calldata needs no context."""
    f = FusionFactory(BASE_FUSION_FACTORY)
    assert f.address == BASE_FUSION_FACTORY
    call = f.clone(
        asset_name="a",
        asset_symbol="b",
        underlying_token=BASE_USDC,
        redemption_delay_seconds=0,
        owner=SAMPLE_OWNER,
    )
    assert call.to == BASE_FUSION_FACTORY
    assert call.calldata[:4] == FusionFactory.CLONE_SELECTOR


def test_clone_calldata_known_layout():
    """Spot-check: leading word after selector is the offset to the first
    dynamic string (assetName). For 6-arg signature with 2 strings, both
    dynamic-arg head slots point past the 6-word header (offset >= 0xa0)."""
    calldata = (
        _bare_factory()
        .clone(
            asset_name="IPOR USDC Vault",
            asset_symbol="ipUSDC",
            underlying_token=BASE_USDC,
            redemption_delay_seconds=0,
            owner=SAMPLE_OWNER,
            dao_fee_package_index=0,
        )
        .calldata
    )
    first_head = int.from_bytes(calldata[4:36], "big")
    second_head = int.from_bytes(calldata[36:68], "big")
    # 6 head slots × 32 bytes = 0xc0 — first string body starts right after.
    assert first_head == 0xC0
    assert second_head > first_head, "assetSymbol offset must point past assetName"
