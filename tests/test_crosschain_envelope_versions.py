"""Envelope versions: the deployed CCIP and Stargate contracts write two each."""

from __future__ import annotations

import pytest
from eth_abi import decode, encode

from ipor_fusion.crosschain import (
    CCIP_VERSION,
    CODEC_VERSION,
    CcipMsgType,
    MsgType,
    ccip_envelope_version,
    decode_ccip_envelope,
    decode_envelope,
    envelope_version,
)

# MessageV1.data of two CCIPMessageSent logs on Arbitrum.
# Block 537785721, tx 0xe939378e6a439786c65205d4f153ca32beb8626006c168ac88ac3a9399e7dddc
SENT_V4 = bytes.fromhex(
    "0000000000000000000000000000000000000000000000000000000000000004"
    "0000000000000000000000000000000000000000000000000000000000000001"
    "0000000000000000000000000000000000000000000000000000000000000060"
    "0000000000000000000000000000000000000000000000000000000000000020"
    "130e4e02d21c10efcb126be0ad520ec5c838e8c4e0839d4bc4b05ed19b7b4c73"
)
# Block 535421305, tx 0x41f80a154b4f7c31cee48d614ded71f5499d9a6a03b7e8227d4443b616b27365
SENT_V3 = bytes.fromhex(
    "0000000000000000000000000000000000000000000000000000000000000003"
    "0000000000000000000000000000000000000000000000000000000000000008"
    "0000000000000000000000000000000000000000000000000000000000000060"
    "0000000000000000000000000000000000000000000000000000000000000200"
    "0000000000000000000000000000000000000000000000000000000000000008"
    "0000000000000000000000000000000000000000000000000000000000000060"
    "0000000000000000000000000000000000000000000000000000000000000140"
    "000000006b2aaff404f8fd7448f31d5823a0286f0f6a71f73503e4ed9e280e32"
    "0000000000000000000000000000000000000000000000000000000000000003"
    "0000000000000000000000000000000000000000000000000000000000000002"
    "0000000000000000000000000000000000000000000000000000000000000000"
    "0000000000000000000000000000000000000000000000000000000000110760"
    "00000000000000000000000000000000000000000000000000000000000000c0"
    "0000000000000000000000000000000000000000000000000000000000000000"
    "00000000000000000000000000000000000000000000000000000000000000a0"
    "0000000000000000000000000000000000000000000000000000000000000060"
    "0000000000000000000000000000000000000000000000000000000000000000"
    "0000000000000000000000000000000000000000000000000000000000000000"
    "0000000000000000000000000000000000000000000000000000000000000001"
    "000000000000000000000000818f59ae14b26134d83cab58b7fbdd5e6b4371e6"
)


def _envelope(version: int, msg_type: int, data: bytes) -> bytes:
    return encode(["uint8", "uint8", "bytes"], [version, msg_type, data])


def test_live_version_4_transfer():
    msg_type, data = decode_ccip_envelope(SENT_V4)
    assert msg_type == CcipMsgType.OUTBOUND_TRANSFER
    assert len(data) == 32  # operationId
    assert ccip_envelope_version(SENT_V4) == 4


def test_live_version_3_vault_update():
    msg_type, data = decode_ccip_envelope(SENT_V3)
    assert msg_type == CcipMsgType.UPDATE_VAULTS
    assert ccip_envelope_version(SENT_V3) == 3
    # extra has no sweep floors in version 3
    _, _, extra = decode(
        ["uint8", "(bytes32,uint64,uint64,uint8,uint64,bytes)", "bytes"], data
    )
    vaults, allowed, replace = decode(["address[]", "bool", "bool"], extra)
    assert len(vaults) == 1


@pytest.mark.parametrize("version", [3, 4])
def test_both_ccip_versions_are_read(version):
    raw = _envelope(version, CcipMsgType.COMMAND, b"x")
    assert decode_ccip_envelope(raw) == (CcipMsgType.COMMAND, b"x")
    assert ccip_envelope_version(raw) == version


@pytest.mark.parametrize("version", [4, 5])
def test_both_stargate_versions_are_read(version):
    raw = _envelope(version, MsgType.UPDATE_VAULTS, b"x")
    assert decode_envelope(raw) == (MsgType.UPDATE_VAULTS, b"x")
    assert envelope_version(raw) == version


def test_the_exported_version_is_the_newest():
    assert (CCIP_VERSION, CODEC_VERSION) == (4, 5)


@pytest.mark.parametrize("reader", [decode_ccip_envelope, ccip_envelope_version])
@pytest.mark.parametrize("version", [0, 2, 5, 255])
def test_an_unknown_ccip_version_is_refused(reader, version):
    with pytest.raises(ValueError, match=f"unsupported CCIP codec version {version}"):
        reader(_envelope(version, CcipMsgType.COMMAND, b""))


@pytest.mark.parametrize("reader", [decode_envelope, envelope_version])
@pytest.mark.parametrize("version", [0, 3, 6, 255])
def test_an_unknown_stargate_version_is_refused(reader, version):
    with pytest.raises(ValueError, match=f"unsupported codec version {version}"):
        reader(_envelope(version, MsgType.COMMAND, b""))
