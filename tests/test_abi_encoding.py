"""The SDK's ABI encoder refuses an address whose EIP-55 checksum is wrong."""

import ast
from pathlib import Path

import pytest
from eth_abi import decode
from eth_abi import encode as plain_encode
from eth_abi.packed import encode_packed as plain_encode_packed
from eth_utils import keccak
from hypothesis import given
from hypothesis import strategies as st

import ipor_fusion
from ipor_fusion import (
    AsyncActionFuse,
    AsyncActionSubstrates,
    ExternalStateOperationFuse,
    FuseAction,
    UniswapV3SwapFuse,
)
from ipor_fusion.abi_encoding import address_bytes, encode, encode_packed
from ipor_fusion.core.erc20 import ERC20
from ipor_fusion.crosschain.stargate.layerzero import address_to_bytes32

FUSE = "0x" + "11" * 20
TOKEN = "0x" + "22" * 20
GOOD = "0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed"
MISTYPED = "0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAee"
PACKAGE = Path(ipor_fusion.__file__).parent


def _eip55(payload: bytes) -> str:
    """EIP-55 written from its text, not from the library the SDK calls."""
    digits = payload.hex()
    mask = keccak(text=digits).hex()
    return "0x" + "".join(
        c.upper() if int(m, 16) >= 8 else c for c, m in zip(digits, mask, strict=False)
    )


@given(
    payload=st.binary(min_size=20, max_size=20),
    casing=st.lists(st.booleans(), min_size=40, max_size=40),
    spelling=st.sampled_from(["checksum", "lower", "upper", "random"]),
    prefix=st.sampled_from(["0x", "0X", ""]),
)
def test_an_address_is_encoded_exactly_when_its_casing_is_valid(
    payload: bytes, casing: list[bool], spelling: str, prefix: str
) -> None:
    checksummed = _eip55(payload)
    digits = payload.hex()
    text = {
        "checksum": checksummed,
        "lower": "0x" + digits,
        "upper": "0x" + digits.upper(),
        "random": "0x"
        + "".join(c.upper() if up else c for c, up in zip(digits, casing, strict=True)),
    }[spelling][2:]
    valid = text in (digits, digits.upper(), checksummed[2:])
    text = prefix + text

    if valid:
        assert encode(["address"], [text]) == bytes(12) + payload
        assert encode_packed(["address"], [text]) == payload
        assert address_bytes(text) == payload
    else:
        for encoder in (encode, encode_packed):
            with pytest.raises(ValueError, match="invalid address checksum"):
                encoder(["address"], [text])


def test_everything_but_a_bad_checksum_encodes_as_eth_abi_does() -> None:
    types = ["(address,(uint24,address[])[],bytes)", "address", "int24", "string"]
    values = [
        (GOOD, [(500, [TOKEN, GOOD.lower()])], b"\x01"),
        bytes.fromhex(GOOD[2:]),
        -5,
        "ź",
    ]
    assert encode(types, values) == plain_encode(types, values)
    packed = (["uint24", "address"], [3000, GOOD])
    assert encode_packed(*packed) == plain_encode_packed(*packed)


@pytest.mark.parametrize(
    "build",
    [
        pytest.param(
            lambda a: encode(["(uint256,(address,bytes)[])"], [(1, [(a, b"")])]),
            id="nested",
        ),
        pytest.param(
            lambda a: AsyncActionFuse(FUSE).transfer_out(
                token_out=TOKEN, amount_out=1, destination=a
            ),
            id="transfer-destination",
        ),
        pytest.param(
            lambda a: UniswapV3SwapFuse(FUSE).swap_path(
                tokens=[TOKEN, a], fees=[500], amount_in=1, min_amount_out=0
            ),
            id="packed-path",
        ),
        pytest.param(lambda a: FuseAction(a, b"").encode(), id="fuse"),
        pytest.param(lambda a: ERC20(TOKEN).transfer(a, 1), id="contract-call"),
        pytest.param(
            lambda a: AsyncActionSubstrates.target(a, b"\x01\x02\x03\x04"),
            id="substrate",
        ),
        pytest.param(address_to_bytes32, id="layerzero"),
    ],
)
def test_no_encoder_accepts_a_mistyped_address(build) -> None:
    build(GOOD)
    with pytest.raises(ValueError, match="invalid address checksum"):
        build(MISTYPED)


@pytest.mark.parametrize(
    "spelled",
    [MISTYPED + " ", " " + GOOD, GOOD[:10] + " " + GOOD[10:], GOOD + "\n", GOOD[:-2]],
)
def test_hand_packed_addresses_reject_what_fromhex_would_skip(spelled: str) -> None:
    for pack in (
        address_to_bytes32,
        lambda a: AsyncActionSubstrates.target(a, b"\x01\x02\x03\x04"),
    ):
        with pytest.raises(ValueError, match="not a 20-byte address"):
            pack(spelled)


def test_only_the_strict_encoder_is_used_in_the_package() -> None:
    offenders = [
        f"{path.relative_to(PACKAGE)}:{node.lineno}"
        for path in PACKAGE.rglob("*.py")
        if path.name != "abi_encoding.py"
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.ImportFrom)
        and (node.module or "").split(".")[0] == "eth_abi"
        and {alias.name for alias in node.names} & {"encode", "encode_packed"}
    ]
    assert offenders == [], "import encode from ipor_fusion.abi_encoding instead"


@pytest.mark.parametrize("method", ["enter", "exit"])
def test_external_state_actions_survive_an_iterator(method: str) -> None:
    fuse = ExternalStateOperationFuse(FUSE)
    pairs = [(TOKEN, b"\x01\x02\x03\x04"), (GOOD, b"\x05")]
    call = getattr(fuse, method)
    data = call(asset=TOKEN, amount=1, balance_account=GOOD, actions=iter(pairs)).data

    (decoded,) = decode(["(address,uint256,address,(address,bytes)[])"], data[4:])
    assert decoded[3] == tuple((t.lower(), d) for t, d in pairs)
