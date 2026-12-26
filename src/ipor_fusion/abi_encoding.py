"""ABI encoding that refuses a mistyped address.

``eth_abi`` encodes any 40 hex digits as an address, a wrong EIP-55 checksum
included, so a mistyped character would become a valid address of nobody. Every
encoder of the SDK takes ``encode`` and ``encode_packed`` from here instead.

A leaf module, so that every layer can use it.
"""

from eth_abi import decoding, encoding
from eth_abi.codec import ABICodec, ABIEncoder
from eth_abi.registry import BaseEquals, registry, registry_packed
from eth_utils import (
    is_checksum_address,
    is_checksum_formatted_address,
)


def validate_address_checksum(value: object) -> None:
    """Raise ``ValueError`` for a mixed-case address with a wrong EIP-55
    checksum. All-lowercase and all-uppercase digits carry no checksum and pass,
    and so does anything that is not a hex address: the encoder reports that."""
    if is_checksum_formatted_address(value) and not is_checksum_address(value):
        raise ValueError(
            f"invalid address checksum, a character is mistyped or miscased: {value!r}"
        )


class _AddressEncoder(encoding.AddressEncoder):
    @classmethod
    def validate_value(cls, value: object) -> None:
        super().validate_value(value)
        validate_address_checksum(value)


class _PackedAddressEncoder(encoding.PackedAddressEncoder):
    @classmethod
    def validate_value(cls, value: object) -> None:
        super().validate_value(value)
        validate_address_checksum(value)


def _strict_codecs() -> tuple[ABICodec, ABIEncoder]:
    strict = registry.copy()
    strict.unregister("address")
    strict.register(
        BaseEquals("address"),
        _AddressEncoder,
        decoding.AddressDecoder,
        label="address",
    )
    packed = registry_packed.copy()
    packed.unregister_encoder("address")
    packed.register_encoder(
        BaseEquals("address"), _PackedAddressEncoder, label="address"
    )
    return ABICodec(strict), ABIEncoder(packed)


_codec, _packed_encoder = _strict_codecs()

encode = _codec.encode
encode_packed = _packed_encoder.encode
