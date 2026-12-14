"""The IPOR Fusion custom-error registry: every signature is canonical and
registered, the vault's reverts decode by name, and the generator canonicalizes
Solidity declarations the way the compiler does."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest
from eth_abi import encode as abi_encode
from eth_utils import keccak
from hexbytes import HexBytes

from ipor_fusion import errors
from ipor_fusion.abi_signature import split_param_types
from ipor_fusion.core.simulation_result import _decode_revert
from ipor_fusion.errors import CUSTOM_ERRORS, _decode_revert_reason
from ipor_fusion.fusion_errors import (
    FUSION_ERROR_SIGNATURES,
    RETIRED_FUSION_ERROR_SIGNATURES,
)

SCRIPT = (
    Path(__file__).resolve().parent.parent / "scripts" / "fusion_error_signatures.py"
)
CALLER = "0x48d3615d78B152819ea0367adF7b9944e399ac9a"
MOONWELL_REDEEM_FAILED = "MoonwellSupplyFuseRedeemFailed(uint256)"
NAV_ZERO_BASELINE_CAP_EXCEEDED = "HyperCoreNavZeroBaselineCapExceeded(uint256,uint256)"
DAO_FEE_PACKAGE_MISMATCH = (
    "DaoFeePackageMismatch(uint256,(uint256,uint256,address),(uint256,uint256,address))"
)
AAVE_V4_NEGATIVE_BALANCE = "AaveV4BalanceFuseNegativeBalance(int256)"


def _revert(signature: str, *args: object) -> bytes:
    payload = abi_encode(split_param_types(signature), list(args))
    return keccak(text=signature)[:4] + payload


@pytest.mark.parametrize(
    "signatures",
    [
        pytest.param(FUSION_ERROR_SIGNATURES, id="current"),
        pytest.param(RETIRED_FUSION_ERROR_SIGNATURES, id="retired"),
    ],
)
def test_every_signature_is_canonical_and_registered(signatures: tuple[str, ...]):
    assert list(signatures) == sorted(set(signatures))
    canonical = _load_script()._CANONICAL
    for signature in signatures:
        assert canonical.fullmatch(signature), signature
        # Also the selector-collision gate.  A failure here means two errors
        # share a selector: drop the retired one from the generated file.
        name, types = CUSTOM_ERRORS[keccak(text=signature)[:4]]
        assert signature == f"{name}({','.join(types)})"


def test_no_signature_is_both_current_and_retired():
    assert not set(FUSION_ERROR_SIGNATURES) & set(RETIRED_FUSION_ERROR_SIGNATURES)


def test_a_current_error_wins_a_selector_shared_with_a_retired_one(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(errors, "CUSTOM_ERRORS", {})
    monkeypatch.setattr(
        errors, "function_signature_to_4byte_selector", lambda _: b"\x00" * 4
    )
    errors._register_fusion_errors(retired=["Old(uint256)"], current=["New(address)"])
    assert errors.CUSTOM_ERRORS == {b"\x00" * 4: ("New", ("address",))}


def test_retired_and_current_errors_both_decode_by_name(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(errors, "CUSTOM_ERRORS", {})
    errors._register_fusion_errors(
        retired=["RetiredForTest(uint256)"], current=["CurrentForTest(address)"]
    )
    retired = _revert("RetiredForTest(uint256)", 7)
    current = _revert("CurrentForTest(address)", CALLER)
    assert _decode_revert_reason(retired) == "RetiredForTest(7)"
    assert _decode_revert_reason(current) == f"CurrentForTest({CALLER})"


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (
            _revert("AccessManagedUnauthorized(address)", CALLER),
            f"AccessManagedUnauthorized({CALLER})",
        ),
        (_revert("FailedInnerCall()"), "FailedInnerCall()"),
        (_revert("UnsupportedFuse()"), "UnsupportedFuse()"),
        (
            _revert("AddressEmptyCode(address)", CALLER),
            f"AddressEmptyCode({CALLER})",
        ),
        (
            _revert("ERC20InsufficientBalance(address,uint256,uint256)", CALLER, 1, 2),
            f"ERC20InsufficientBalance({CALLER}, 1, 2)",
        ),
        (
            _revert(MOONWELL_REDEEM_FAILED, 9),
            "MoonwellSupplyFuseRedeemFailed(9)",
        ),
        (
            _revert(NAV_ZERO_BASELINE_CAP_EXCEEDED, 3, 2),
            "HyperCoreNavZeroBaselineCapExceeded(3, 2)",
        ),
        (
            _revert(DAO_FEE_PACKAGE_MISMATCH, 1, (2, 3, CALLER), (4, 5, CALLER)),
            f"DaoFeePackageMismatch(1, (2, 3, {CALLER}), (4, 5, {CALLER}))",
        ),
        pytest.param(
            _revert(AAVE_V4_NEGATIVE_BALANCE, -7),
            "AaveV4BalanceFuseNegativeBalance(-7)",
            id="retired",
        ),
    ],
)
def test_vault_reverts_decode_by_name(data: bytes, expected: str):
    assert _decode_revert_reason(data) == expected
    assert _decode_revert(HexBytes(data), "execution reverted") == expected


@pytest.mark.parametrize(
    ("signature", "selector"),
    [
        (MOONWELL_REDEEM_FAILED, "4baee721"),
        (NAV_ZERO_BASELINE_CAP_EXCEEDED, "e0f7ebe8"),
        (DAO_FEE_PACKAGE_MISMATCH, "3fea9c06"),
        (AAVE_V4_NEGATIVE_BALANCE, "edfe0763"),
    ],
)
def test_the_signature_has_the_compiled_selector(signature: str, selector: str):
    assert keccak(text=signature)[:4].hex() == selector


def _load_script():
    spec = importlib.util.spec_from_file_location("fusion_error_signatures", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_the_generator_follows_imports_and_canonicalizes(tmp_path: Path):
    _write(
        tmp_path,
        "foundry.toml",
        "[profile.default]\nlibs = ['node_modules']\n"
        "remappings = ['@vendor/=contracts/vendor/']\n",
    )
    _write(
        tmp_path,
        "contracts/Vault.sol",
        'import {Lib} from "@oz/Lib.sol";\n'
        'import "@vendor/Thing.sol";\n'
        "enum Kind { A, B }\n"
        "interface IFuse {}\n"
        "contract Vault {\n"
        "    // error Commented(uint256);\n"
        "    error Bad(uint amount, Kind kind, IFuse fuse,\n"
        "        bytes32 id);\n"
        "    error Plain();\n"
        "}\n",
    )
    _write(tmp_path, "contracts/vendor/Thing.sol", "error Vendored(int x);\n")
    _write(
        tmp_path, "node_modules/@oz/Lib.sol", "library Lib { error Oz(address a); }\n"
    )
    _write(tmp_path, "node_modules/@oz/Unused.sol", "error Unreached();\n")

    assert _load_script().collect(tmp_path) == [
        "Bad(uint256,uint8,address,bytes32)",
        "Oz(address)",
        "Plain()",
        "Vendored(int256)",
    ]


def _collect_one(root: Path, source: str) -> list[str]:
    _write(root, "foundry.toml", "[profile.default]\nlibs = []\nremappings = []\n")
    _write(root, "contracts/A.sol", source)
    return _load_script().collect(root)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(
            "struct Pair { uint a; address b; }\ncontract A { error E(Pair p); }\n",
            "E((uint256,address))",
            id="flat",
        ),
        pytest.param(
            "struct In { bool x; }\nstruct Out { In i; uint8 n; }\n"
            "contract A { error E(uint256 k, Out o); }\n",
            "E(uint256,((bool),uint8))",
            id="nested",
        ),
        pytest.param(
            "library L { struct Pair { int a; } }\ncontract A { error E(L.Pair p); }\n",
            "E((int256))",
            id="qualified",
        ),
        pytest.param(
            "enum Kind { A }\ninterface IFoo {}\n"
            "library L { struct In { bool x; } }\n"
            "struct S { Kind k; IFoo f; L.In i; }\n"
            "contract A { error E(S s); }\n",
            "E((uint8,address,(bool)))",
            id="enum-contract-and-qualified-fields",
        ),
        pytest.param(
            "library L { struct Pair { int a; } }\n"
            "library M { struct Pair { bool a; } }\n"
            "contract A { error E(); }\n",
            "E()",
            id="unused-duplicate",
        ),
        pytest.param(
            "library L { struct Pair { uint a; } }\n"
            "library M { struct Pair { uint256 b; } }\n"
            "contract A { error E(L.Pair p); }\n",
            "E((uint256))",
            id="identical-duplicate",
        ),
    ],
)
def test_the_generator_canonicalizes_structs(
    tmp_path: Path, source: str, expected: str
):
    assert _collect_one(tmp_path, source) == [expected]


@pytest.mark.parametrize(
    ("source", "match"),
    [
        pytest.param(
            "library L { struct Pair { int a; } }\n"
            "library M { struct Pair { bool a; } }\n"
            "contract A { error E(L.Pair p); }\n",
            "'Pair' has conflicting definitions",
            id="used-duplicate",
        ),
        pytest.param(
            "library L { struct Pair { int a; } }\n"
            "library M { struct Pair { bool a; } }\n"
            "struct Out { L.Pair p; }\n"
            "contract A { error E(Out o); }\n",
            "E -> Out: struct 'Pair' has conflicting definitions",
            id="nested-conflict",
        ),
        pytest.param(
            "contract Box {}\nlibrary L { struct Box { int a; } }\n"
            "contract A { error E(Box b); }\n",
            "'Box' is declared as struct, contract$",
            id="struct-and-contract",
        ),
        pytest.param(
            "enum Box { A }\nlibrary L { struct Box { int a; } }\n"
            "contract A { error E(Box b); }\n",
            "'Box' is declared as struct, enum$",
            id="struct-and-enum",
        ),
        pytest.param(
            "enum Box { A }\ncontract Box {}\ncontract A { error E(Box b); }\n",
            "'Box' is declared as enum, contract$",
            id="enum-and-contract",
        ),
        pytest.param(
            "type Box is uint256;\nlibrary L { struct Box { int a; } }\n"
            "contract A { error E(Box b); }\n",
            "'Box' is declared as struct, user-defined value type$",
            id="struct-and-value-type",
        ),
        pytest.param(
            "type Price is uint256;\ncontract A { error E(Price p); }\n",
            "no canonical form for parameter type 'Price'",
            id="value-type",
        ),
        pytest.param(
            "struct Pair { int a; }\ncontract A { error E(Pair[] p); }\n",
            r"'Pair\[\]'",
            id="struct-array",
        ),
        pytest.param(
            "contract A { error E(uint256 [2] values); }\n",
            r"E: no canonical form for parameter type 'uint256\[2\]'",
            id="spaced-array",
        ),
        pytest.param(
            "struct Pair { uint256 [ 2 ] [] values; }\n"
            "contract A { error E(Pair p); }\n",
            r"E -> Pair: no canonical form for parameter type 'uint256\[2\]\[\]'",
            id="spaced-array-field",
        ),
        pytest.param(
            "uint256 constant N = 2;\nstruct Pair { uint256 [N * 2] values; }\n"
            "contract A { error E(Pair p); }\n",
            r"E -> Pair: no canonical form for parameter type 'uint256\[N\*2\]'",
            id="spaced-array-expression",
        ),
        pytest.param(
            "type Price is uint256;\nstruct Pair { Price p; }\n"
            "contract A { error E(Pair p); }\n",
            "E -> Pair: no canonical form for parameter type 'Price'",
            id="unsupported-field",
        ),
    ],
)
def test_the_generator_refuses_a_type_it_cannot_canonicalize(
    tmp_path: Path, source: str, match: str
):
    with pytest.raises(SystemExit, match=match):
        _collect_one(tmp_path, source)


@pytest.mark.parametrize(
    ("user", "match"),
    [
        pytest.param(
            'import {Actual as Payload} from "./Actual.sol";\n'
            "contract A { error E(Payload p); }\n",
            "E: some import in the source tree renames a symbol to 'Payload'",
            id="parameter",
        ),
        pytest.param(
            'import {Other, Actual as Payload} from "./Actual.sol";\n'
            "struct Outer { Payload p; }\ncontract A { error E(Outer o); }\n",
            "E -> Outer: some import in the source tree renames a symbol to 'Payload'",
            id="field",
        ),
        pytest.param(
            'import {\n    Other,\n    Actual as Payload\n} from "./Actual.sol";\n'
            "contract A { error E(Payload p); }\n",
            "E: some import in the source tree renames a symbol to 'Payload'",
            id="multi-line",
        ),
    ],
)
def test_the_generator_refuses_an_import_alias(tmp_path: Path, user: str, match: str):
    """The alias names ``Actual``; an unrelated ``Payload`` exists elsewhere."""
    _write(tmp_path, "contracts/Actual.sol", "struct Actual { uint256 v; }\n")
    _write(tmp_path, "contracts/Payload.sol", "struct Payload { address a; }\n")
    with pytest.raises(SystemExit, match=match):
        _collect_one(tmp_path, user)


def test_the_generator_refuses_an_alias_from_another_file(tmp_path: Path):
    """Aliases are not tracked per file, so a correct ``Payload`` stops too."""
    _write(tmp_path, "contracts/Actual.sol", "struct Actual { uint256 v; }\n")
    _write(
        tmp_path,
        "contracts/Other.sol",
        'import {Actual as Payload} from "./Actual.sol";\n',
    )
    source = "struct Payload { address a; }\ncontract A { error E(Payload p); }\n"
    with pytest.raises(SystemExit, match="renames a symbol to 'Payload'"):
        _collect_one(tmp_path, source)


def test_the_generator_ignores_an_alias_no_error_uses(tmp_path: Path):
    _write(tmp_path, "contracts/Actual.sol", "struct Actual { uint256 v; }\n")
    source = (
        'import {Actual as Payload} from "./Actual.sol";\n'
        "contract A { error E(Actual a); }\n"
    )
    assert _collect_one(tmp_path, source) == ["E((uint256))"]


@pytest.mark.parametrize(
    "imported",
    [
        pytest.param('import * as Lib from "./Actual.sol";\n', id="star"),
        pytest.param('import "./Actual.sol" as Lib;\n', id="path"),
    ],
)
def test_the_generator_resolves_a_namespace_import(tmp_path: Path, imported: str):
    """A namespace alias only qualifies names, so ``Lib.Actual`` is ``Actual``."""
    _write(tmp_path, "contracts/Actual.sol", "struct Actual { uint256 v; }\n")
    source = imported + "contract A { error E(Lib.Actual a); }\n"
    assert _collect_one(tmp_path, source) == ["E((uint256))"]


def test_the_generator_matches_the_compiled_struct_error_selector(tmp_path: Path):
    (signature,) = _collect_one(
        tmp_path,
        "library FusionFactoryStorageLib {\n"
        "    struct FeePackage {\n"
        "        uint256 managementFee;\n"
        "        uint256 performanceFee;\n"
        "        address feeRecipient;\n"
        "    }\n"
        "}\n"
        "library FusionFactoryLogicLib {\n"
        "    error DaoFeePackageMismatch(\n"
        "        uint256 index,\n"
        "        FusionFactoryStorageLib.FeePackage expected,\n"
        "        FusionFactoryStorageLib.FeePackage actual\n"
        "    );\n"
        "}\n",
    )
    # The selector solc gives DaoFeePackageMismatch in the 2026-11-19 ipor-fusion
    # contracts sync.
    assert keccak(text=signature)[:4].hex() == "3fea9c06"


@pytest.mark.parametrize(
    ("previous", "current", "expected"),
    [
        pytest.param({"A()", "B()"}, {"A()"}, ["B()"], id="removed"),
        pytest.param({"A()", "B()"}, {"A()", "B()"}, [], id="kept"),
        pytest.param({"A()"}, {"A()", "C()"}, [], id="added"),
    ],
)
def test_the_generator_retires_the_errors_the_source_lacks(
    previous: set[str], current: set[str], expected: list[str]
):
    assert _load_script().retire(previous, current) == expected


def test_the_generator_reads_an_output_without_a_retired_tuple(tmp_path: Path):
    path = tmp_path / "fusion_errors.py"
    path.write_text(
        '"""Doc."""\n\nFUSION_ERROR_SIGNATURES: tuple[str, ...] = (\n    "A()",\n)\n'
    )
    assert _load_script().read_previous(path) == ({"A()"}, set())


def test_the_generator_reads_only_the_two_tuples(tmp_path: Path):
    path = tmp_path / "fusion_errors.py"
    path.write_text(
        "import os\n"
        'HOME = os.environ.get("HOME")\n'
        'FUSION_ERROR_SIGNATURES = ("A()",)\n'
        'RETIRED_FUSION_ERROR_SIGNATURES = ("B()",)\n'
    )
    assert _load_script().read_previous(path) == ({"A()"}, {"B()"})


def test_the_generator_reads_a_missing_output_as_empty(tmp_path: Path):
    assert _load_script().read_previous(tmp_path / "absent.py") == (set(), set())


@pytest.mark.parametrize(
    ("text", "match"),
    [
        pytest.param(
            'RETIRED_FUSION_ERROR_SIGNATURES = ("B()",)\n',
            "no FUSION_ERROR_SIGNATURES$",
            id="no-current",
        ),
        pytest.param(
            "FUSION_ERROR_SIGNATURES: tuple[str, ...]\n",
            "no FUSION_ERROR_SIGNATURES$",
            id="bare-annotation",
        ),
        pytest.param(
            "FUSION_ERROR_SIGNATURES = tuple(sorted([]))\n",
            "FUSION_ERROR_SIGNATURES is not a literal",
            id="call",
        ),
        pytest.param(
            'FUSION_ERROR_SIGNATURES = "A()"\n',
            "not a tuple of canonical signatures",
            id="string",
        ),
        pytest.param(
            "FUSION_ERROR_SIGNATURES = (1,)\n",
            "not a tuple of canonical signatures",
            id="not-str",
        ),
        pytest.param(
            'FUSION_ERROR_SIGNATURES = ("A()",)\n'
            "RETIRED_FUSION_ERROR_SIGNATURES = ('B(\"x\")',)\n",
            "RETIRED_FUSION_ERROR_SIGNATURES is not a tuple of canonical signatures",
            id="quote",
        ),
        pytest.param(
            'FUSION_ERROR_SIGNATURES = ("A()", "Bad(uint257)")\n',
            "FUSION_ERROR_SIGNATURES is not a tuple of canonical signatures",
            id="unencodable-type",
        ),
        pytest.param(
            'FUSION_ERROR_SIGNATURES = ("A()",)\n'
            'RETIRED_FUSION_ERROR_SIGNATURES = ("Bad((uint256,Pair)[])",)\n',
            "RETIRED_FUSION_ERROR_SIGNATURES is not a tuple of canonical signatures",
            id="unknown-nested-type",
        ),
        pytest.param(
            'FUSION_ERROR_SIGNATURES = ("Bad(uint)",)\n',
            "not a tuple of canonical signatures",
            id="alias",
        ),
        pytest.param(
            'FUSION_ERROR_SIGNATURES = ("Bad(function)",)\n',
            "not a tuple of canonical signatures",
            id="function-type",
        ),
        pytest.param(
            'FUSION_ERROR_SIGNATURES = ("Bad(uint256,)",)\n',
            "not a tuple of canonical signatures",
            id="trailing-comma",
        ),
        pytest.param(
            'FUSION_ERROR_SIGNATURES = ("Bad(uint256)(bool)",)\n',
            "not a tuple of canonical signatures",
            id="two-parameter-lists",
        ),
        pytest.param(
            "FUSION_ERROR_SIGNATURES = {[]}\n",
            "FUSION_ERROR_SIGNATURES is not a literal",
            id="unhashable",
        ),
        pytest.param(
            "FUSION_ERROR_SIGNATURES = (\n", "not Python source", id="syntax-error"
        ),
    ],
)
def test_the_generator_refuses_a_previous_output_it_cannot_trust(
    tmp_path: Path, text: str, match: str
):
    path = tmp_path / "fusion_errors.py"
    path.write_text(text)
    with pytest.raises(SystemExit, match=match):
        _load_script().read_previous(path)


def test_the_committed_registry_is_what_the_generator_renders():
    script = _load_script()
    text = script._OUTPUT.read_text()
    source = re.search(r"holds the errors of ipor-fusion (\S+)\.\n", text)
    assert source is not None, "no source line in the docstring; did render change?"
    rendered = script.render(
        list(FUSION_ERROR_SIGNATURES),
        list(RETIRED_FUSION_ERROR_SIGNATURES),
        source.group(1),
    )
    assert rendered == text


def test_the_generator_retires_what_a_regeneration_drops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    script = _load_script()
    output = tmp_path / "fusion_errors.py"
    output.write_text(script.render(["Kept()", "Dropped()"], ["Back()"], "old"))
    monkeypatch.setattr(script, "_OUTPUT", output)
    monkeypatch.setattr(script, "collect", lambda _root: ["Back()", "Kept()"])
    monkeypatch.setattr(
        sys, "argv", ["fusion_error_signatures.py", str(tmp_path), "--source", "new"]
    )
    script.main()
    assert script.read_previous(output) == ({"Back()", "Kept()"}, {"Dropped()"})
    assert "holds the errors of ipor-fusion new.\n" in output.read_text()


@pytest.mark.parametrize(
    ("current", "retired"),
    [
        pytest.param(["A()", "B(uint256)"], ["C(address)"], id="both"),
        pytest.param(["A()"], [], id="none-retired"),
        pytest.param(
            ["E((uint256,(address,bool)),bool)"], ["R((uint8,address))"], id="structs"
        ),
    ],
)
def test_the_generator_reads_back_what_it_renders(
    tmp_path: Path, current: list[str], retired: list[str]
):
    script = _load_script()
    path = tmp_path / "fusion_errors.py"
    path.write_text(script.render(current, retired, "abc123"))
    assert script.read_previous(path) == (set(current), set(retired))
