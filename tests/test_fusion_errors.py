"""The IPOR Fusion custom-error registry: every signature is canonical and
registered, the vault's reverts decode by name, and the generator canonicalizes
Solidity declarations the way the compiler does."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest
from eth_abi import encode as abi_encode
from eth_utils import keccak
from hexbytes import HexBytes

from ipor_fusion.core.simulation_result import _decode_revert
from ipor_fusion.errors import CUSTOM_ERRORS, _decode_revert_reason
from ipor_fusion.fusion_errors import FUSION_ERROR_SIGNATURES

SIGNATURE = re.compile(r"^[A-Za-z_]\w*\((\w+(,\w+)*)?\)$")
SCRIPT = (
    Path(__file__).resolve().parent.parent / "scripts" / "fusion_error_signatures.py"
)
CALLER = "0x48d3615d78B152819ea0367adF7b9944e399ac9a"


def _revert(signature: str, *args: object) -> bytes:
    types = signature[signature.index("(") + 1 : -1]
    payload = abi_encode(types.split(",") if types else [], list(args))
    return keccak(text=signature)[:4] + payload


def test_every_signature_is_canonical_and_registered():
    assert list(FUSION_ERROR_SIGNATURES) == sorted(set(FUSION_ERROR_SIGNATURES))
    for signature in FUSION_ERROR_SIGNATURES:
        assert SIGNATURE.fullmatch(signature), signature
        name, types = CUSTOM_ERRORS[keccak(text=signature)[:4]]
        assert signature == f"{name}({','.join(types)})"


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
    ],
)
def test_vault_reverts_decode_by_name(data: bytes, expected: str):
    assert _decode_revert_reason(data) == expected
    assert _decode_revert(HexBytes(data), "execution reverted") == expected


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
