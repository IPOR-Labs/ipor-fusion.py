# pyright: reportOperatorIssue=false
from unittest.mock import MagicMock

import pytest
from _simulate import run_with_response, simulate_response
from eth_abi import encode as abi_encode
from eth_utils import function_signature_to_4byte_selector, keccak
from web3 import Web3

from ipor_fusion import VaultSimulator
from ipor_fusion.abi_signature import split_param_types
from ipor_fusion.core.fuse_action import FuseAction
from ipor_fusion.errors import (
    TransactionError,
    _decode_revert_reason,
    get_revert_reason,
)
from ipor_fusion.types import parse_tx_hash

_TX_HASH = parse_tx_hash(bytes(32))

ERROR_SELECTOR = bytes.fromhex("08c379a0")
PANIC_SELECTOR = bytes.fromhex("4e487b71")


def test_decode_error_string():
    payload = abi_encode(["string"], ["Insufficient balance"])
    data = ERROR_SELECTOR + payload
    result = _decode_revert_reason(data)
    assert result == 'Error("Insufficient balance")'


def test_decode_error_empty_string():
    payload = abi_encode(["string"], [""])
    data = ERROR_SELECTOR + payload
    result = _decode_revert_reason(data)
    assert result == 'Error("")'


def test_decode_panic_overflow():
    payload = abi_encode(["uint256"], [0x11])
    data = PANIC_SELECTOR + payload
    result = _decode_revert_reason(data)
    assert result == "Panic(0x11: arithmetic overflow/underflow)"


def test_decode_panic_division_by_zero():
    payload = abi_encode(["uint256"], [0x12])
    data = PANIC_SELECTOR + payload
    result = _decode_revert_reason(data)
    assert result == "Panic(0x12: division or modulo by zero)"


def test_decode_panic_assert_failure():
    payload = abi_encode(["uint256"], [0x01])
    data = PANIC_SELECTOR + payload
    result = _decode_revert_reason(data)
    assert result == "Panic(0x01: assert failure)"


def test_decode_panic_unknown_code():
    payload = abi_encode(["uint256"], [0xFF])
    data = PANIC_SELECTOR + payload
    result = _decode_revert_reason(data)
    assert result == "Panic(0xff: unknown panic code)"


def test_decode_unknown_selector():
    data = bytes.fromhex("deadbeef" + "00" * 32)
    result = _decode_revert_reason(data)
    assert result.startswith("0x")
    assert "deadbeef" in result


def test_decode_empty_data():
    result = _decode_revert_reason(b"")
    assert result == "empty revert data"


def test_decode_short_data():
    data = bytes.fromhex("abcd")
    result = _decode_revert_reason(data)
    assert result == "0xabcd"


def test_decode_long_unknown_data_truncated():
    data = bytes(range(256)) * 2
    result = _decode_revert_reason(data)
    assert result.endswith("...")
    assert len(result) <= 76  # "0x" + 70 hex chars + "..."


def test_transaction_error_with_revert_reason():
    err = TransactionError(
        "Transaction failed",
        tx_hash="0xabc",
        revert_reason='Error("Insufficient balance")',
    )
    assert "Insufficient balance" in str(err)
    assert "0xabc" in str(err)
    assert err.revert_reason == 'Error("Insufficient balance")'
    assert err.tx_hash == "0xabc"


def test_transaction_error_without_revert_reason():
    err = TransactionError("Transaction failed", tx_hash="0xabc")
    assert str(err) == "Transaction failed, tx_hash=0xabc"
    assert err.revert_reason is None


def test_transaction_error_no_optional_fields():
    err = TransactionError("Transaction failed")
    assert str(err) == "Transaction failed"
    assert err.tx_hash is None
    assert err.revert_reason is None


# ---------------------------------------------------------------------------
# _decode_revert_reason — decode failure branches
# ---------------------------------------------------------------------------


def test_decode_error_selector_malformed_payload():
    """Error selector with payload that cannot be decoded as string."""
    bad_payload = b"\xff" * 4
    data = ERROR_SELECTOR + bad_payload
    result = _decode_revert_reason(data)
    assert result.startswith("Error(<decode failed>: 0x")


def test_decode_panic_selector_malformed_payload():
    """Panic selector with payload that cannot be decoded as uint256."""
    bad_payload = b"\xff" * 4
    data = PANIC_SELECTOR + bad_payload
    result = _decode_revert_reason(data)
    assert result.startswith("Panic(<decode failed>: 0x")


# ---------------------------------------------------------------------------
# get_revert_reason — mocked web3
# ---------------------------------------------------------------------------


def _make_web3(*, call_side_effect=None, tx_has_gas=True):
    """Build a mock Web3 wired for get_revert_reason."""
    web3 = MagicMock()
    tx = {
        "from": "0xaaaa",
        "to": "0xbbbb",
        "input": b"\x00",
        "value": 0,
    }
    if tx_has_gas:
        tx["gas"] = 21000
    web3.eth.get_transaction.return_value = tx
    if call_side_effect:
        web3.eth.call.side_effect = call_side_effect
    return web3


def _receipt(block=100):
    return {"blockNumber": block}


def test_get_revert_reason_replay_succeeds():
    """When eth_call replays without error, return None."""
    web3 = _make_web3()
    web3.eth.call.return_value = b""
    assert get_revert_reason(web3, _TX_HASH, _receipt()) is None


def test_get_revert_reason_exception_with_hex_data():
    """Exception with .data attribute containing 0x-prefixed revert data."""
    reason_bytes = abi_encode(["string"], ["not enough"])
    hex_data = "0x" + (ERROR_SELECTOR + reason_bytes).hex()
    exc = Exception("reverted")
    exc.data = hex_data  # type: ignore[attr-defined]

    web3 = _make_web3(call_side_effect=exc)
    result = get_revert_reason(web3, _TX_HASH, _receipt())
    assert result == 'Error("not enough")'


def test_get_revert_reason_message_contains_revert():
    """Exception message containing 'revert' is returned as-is."""
    exc = Exception("execution reverted: some reason")
    web3 = _make_web3(call_side_effect=exc)
    result = get_revert_reason(web3, _TX_HASH, _receipt())
    assert "execution reverted" in result


def test_get_revert_reason_message_contains_revert_case_insensitive():
    """Case-insensitive match on 'Revert'."""
    exc = Exception("Revert happened")
    web3 = _make_web3(call_side_effect=exc)
    result = get_revert_reason(web3, _TX_HASH, _receipt())
    assert "Revert" in result


def test_get_revert_reason_unrecognised_exception():
    """Unrelated exception returns None."""
    exc = Exception("network timeout")
    web3 = _make_web3(call_side_effect=exc)
    assert get_revert_reason(web3, _TX_HASH, _receipt()) is None


def test_get_revert_reason_tx_without_gas():
    """Transaction without 'gas' field still works."""
    web3 = _make_web3(tx_has_gas=False)
    web3.eth.call.return_value = b""
    assert get_revert_reason(web3, _TX_HASH, _receipt()) is None


def test_get_revert_reason_data_not_hex_prefix():
    """Exception with .data that is a string but not 0x-prefixed."""
    exc = Exception("something")
    exc.data = "not-hex"  # type: ignore[attr-defined]
    web3 = _make_web3(call_side_effect=exc)
    # Message doesn't contain "revert", data doesn't start with "0x"
    assert get_revert_reason(web3, _TX_HASH, _receipt()) is None


# ---------------------------------------------------------------------------
# VaultSimulator.run response parsing — eth_simulateV1 client-variant error shapes.
# The spec's error-object form ({code,message,data} with the revert payload in
# error.data) is verified against a real provider by
# test_simulate_claim_merkl_wrapper_base.py::
# test_simulate_merkl_wrapper_claim_rejects_ungranted_received_token.
# The variants below cannot be reproduced on that provider, so they are the
# only synthetic-response tests: a plain-string error and an error object
# carrying no revert payload at all.
# ---------------------------------------------------------------------------

_SIM_VAULT = Web3.to_checksum_address("0x1111111111111111111111111111111111111111")
_SIM_ALPHA = Web3.to_checksum_address("0x2222222222222222222222222222222222222222")


def _sim_with_one_execute() -> VaultSimulator:
    sim = VaultSimulator(MagicMock(), vault=_SIM_VAULT, alpha=_SIM_ALPHA)
    sim.execute([FuseAction(fuse=_SIM_VAULT, data=b"\x01")])
    return sim


def _failed_call_response(error: object, return_data: str = "0x") -> list[dict]:
    return simulate_response(
        status="0x0", returnData=return_data, gasUsed="0x100", error=error
    )


def test_parse_response_error_object_without_data():
    """Error object with no revert payload falls back to its message."""
    result = run_with_response(
        _sim_with_one_execute(),
        _failed_call_response({"code": -32000, "message": "out of gas"}),
    )
    assert result.revert_reason == "out of gas"
    assert result.calls[0].error == "out of gas"


def test_parse_response_plain_string_error_passthrough():
    """Clients reporting error as a plain string keep the old behavior."""
    result = run_with_response(
        _sim_with_one_execute(), _failed_call_response("execution reverted")
    )
    assert result.revert_reason == "execution reverted"
    assert result.calls[0].error == "execution reverted"


# ---------------------------------------------------------------------------
# Registered custom errors
# ---------------------------------------------------------------------------


def _custom(signature: str, *args) -> bytes:
    return keccak(text=signature)[:4] + abi_encode(
        split_param_types(signature), list(args)
    )


def test_registered_custom_error_decodes_every_argument_kind():
    from ipor_fusion.errors import register_custom_errors

    signature = "SdkTestError(uint256,address,bytes32,bool,string)"
    register_custom_errors([signature])
    owner = "0x" + "ab" * 20
    data = _custom(signature, 42, owner, b"\x01" * 32, True, "why")
    assert _decode_revert_reason(data) == (
        f'SdkTestError(42, {Web3.to_checksum_address(owner)}, 0x{"01" * 32}, true, "why")'
    )


def test_registered_custom_error_keeps_a_tuple_parameter_whole():
    from ipor_fusion.errors import CUSTOM_ERRORS, register_custom_errors

    signature = "SdkTestTuple((uint256,address),bool)"
    register_custom_errors([signature])
    selector = function_signature_to_4byte_selector(signature)
    assert CUSTOM_ERRORS[selector] == ("SdkTestTuple", ("(uint256,address)", "bool"))
    owner = "0x" + "ab" * 20
    data = _custom(signature, (5, owner), True)
    assert _decode_revert_reason(data) == (
        f"SdkTestTuple((5, {Web3.to_checksum_address(owner)}), true)"
    )


def test_registered_custom_error_decodes_a_nested_tuple():
    from ipor_fusion.errors import register_custom_errors

    signature = "SdkTestNested((uint256,(address,bytes32)))"
    register_custom_errors([signature])
    owner = "0x" + "cd" * 20
    data = _custom(signature, (9, (owner, b"\x03" * 32)))
    assert _decode_revert_reason(data) == (
        f"SdkTestNested((9, ({Web3.to_checksum_address(owner)}, 0x{'03' * 32})))"
    )


def test_registered_custom_error_sanitizes_its_strings():
    from ipor_fusion.errors import register_custom_errors

    signature = "SdkTestText(string,(uint256,string))"
    register_custom_errors([signature])
    data = _custom(signature, "a\x1b[31mb\nc", (1, "d\re"))
    assert _decode_revert_reason(data) == 'SdkTestText("a[31mb c", (1, "d e"))'


def test_registered_custom_error_formats_array_elements():
    from ipor_fusion.errors import register_custom_errors

    signature = "SdkTestArrays(address[],(uint256,string)[],bytes2[2])"
    register_custom_errors([signature])
    owner = "0x" + "ef" * 20
    data = _custom(signature, [owner], [(1, "a\nb")], [b"\x01\x02", b"\x03\x04"])
    assert _decode_revert_reason(data) == (
        f'SdkTestArrays([{Web3.to_checksum_address(owner)}], [(1, "a b")], '
        "[0x0102, 0x0304])"
    )


def test_registered_custom_error_formats_nested_arrays():
    from ipor_fusion.errors import register_custom_errors

    signature = "SdkTestDims(uint256[2][],(uint256,string)[2])"
    register_custom_errors([signature])
    data = _custom(signature, [[1, 2], [3, 4]], [(5, "a"), (6, "b")])
    assert _decode_revert_reason(data) == (
        'SdkTestDims([[1, 2], [3, 4]], [(5, "a"), (6, "b")])'
    )


def test_register_ignores_spaces_around_brackets():
    from ipor_fusion.errors import CUSTOM_ERRORS, register_custom_errors

    register_custom_errors(["SdkTestBrackets(uint256 [ 2 ] [], bool)"])
    selector = function_signature_to_4byte_selector(
        "SdkTestBrackets(uint256[2][],bool)"
    )
    assert CUSTOM_ERRORS[selector] == ("SdkTestBrackets", ("uint256[2][]", "bool"))


def test_registered_custom_error_normalizes_a_type_alias():
    from ipor_fusion.errors import CUSTOM_ERRORS, register_custom_errors

    register_custom_errors(["SdkTestAlias( uint , (int)[] )"])
    canonical = "SdkTestAlias(uint256,(int256)[])"
    selector = function_signature_to_4byte_selector(canonical)
    assert CUSTOM_ERRORS[selector] == ("SdkTestAlias", ("uint256", "(int256)[]"))
    assert _decode_revert_reason(_custom(canonical, 7, [(-1,)])) == (
        "SdkTestAlias(7, [(-1)])"
    )


def test_registered_custom_error_without_arguments():
    from ipor_fusion.errors import register_custom_errors

    register_custom_errors(["SdkTestPlain()"])
    assert _decode_revert_reason(_custom("SdkTestPlain()")) == "SdkTestPlain()"


def test_registered_custom_error_with_malformed_payload():
    from ipor_fusion.errors import register_custom_errors

    register_custom_errors(["SdkTestBroken(uint256,bytes32)"])
    data = _custom("SdkTestBroken(uint256,bytes32)", 1, b"\x02" * 32)[:12]
    assert _decode_revert_reason(data).startswith("SdkTestBroken(<decode failed>: 0x")


def test_register_rejects_a_non_signature():
    from ipor_fusion.errors import register_custom_errors

    try:
        register_custom_errors(["not a signature"])
    except ValueError as exc:
        assert "not a signature" in str(exc)
    else:
        raise AssertionError("expected ValueError")


@pytest.mark.parametrize(
    "signature",
    [
        "SdkTestEmpty(uint256,,bool)",
        "SdkTestOpen((uint256)",
        "SdkTestNamed(uint256 amount)",
        "SdkTestUnknown(foo)",
        "SdkTestTrailing(uint256,)",
        "SdkTestSpaced(uint 256)",
    ],
)
def test_register_rejects_a_malformed_parameter_type(signature: str):
    from ipor_fusion.errors import CUSTOM_ERRORS, register_custom_errors

    before = dict(CUSTOM_ERRORS)
    with pytest.raises(ValueError, match="not a custom error signature"):
        register_custom_errors([signature])
    assert before == CUSTOM_ERRORS


@pytest.mark.parametrize(
    "signature",
    [
        "SdkTestFunction(function)",
        "SdkTestFunctionArray(function[])",
        "SdkTestFunctionField((uint256,function)[],bool)",
    ],
)
def test_register_rejects_a_function_type(signature: str):
    """eth_abi names the type ``bytes24``; Solidity hashes ``function``."""
    from eth_utils import function_signature_to_4byte_selector

    from ipor_fusion.errors import CUSTOM_ERRORS, register_custom_errors

    before = dict(CUSTOM_ERRORS)
    with pytest.raises(ValueError, match="function types are not supported"):
        register_custom_errors([signature])
    assert before == CUSTOM_ERRORS
    as_bytes24 = signature.replace("function", "bytes24")
    for spelling in (signature, as_bytes24):
        assert function_signature_to_4byte_selector(spelling) not in CUSTOM_ERRORS


def test_get_revert_reason_uses_the_registry():
    from ipor_fusion.errors import register_custom_errors

    register_custom_errors(["SdkTestGated(uint256)"])
    web3 = MagicMock()
    web3.eth.get_transaction.return_value = {
        "from": "0x" + "11" * 20,
        "to": "0x" + "22" * 20,
        "input": "0x",
        "value": 0,
    }
    exc = Exception("execution reverted")
    exc.data = "0x" + _custom("SdkTestGated(uint256)", 7).hex()  # type: ignore[attr-defined]
    web3.eth.call.side_effect = exc
    assert get_revert_reason(web3, _TX_HASH, {"blockNumber": 1}) == ("SdkTestGated(7)")
