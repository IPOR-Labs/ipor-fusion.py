"""Offline witness: text a deployer chose leaves `FusionFactory` sanitized."""

from eth_abi import encode as abi_encode

from ipor_fusion.core.fusion_factory import FusionFactory


def test_clone_result_name_carries_no_escape_sequence() -> None:
    address = "0x" + "11" * 20
    raw = abi_encode(
        [
            "(uint256,uint256,string,string,uint8,address,string,uint8,"
            "address,address,address,address,address,address,address,address,address)"
        ],
        [[1, 2, "IPOR\x1b[31m", "s", 8, address, "u", 6] + [address] * 9],
    )
    name = FusionFactory.decode_clone_result(raw).asset_name
    assert name == "IPOR[31m"
