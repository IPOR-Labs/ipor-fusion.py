"""Public per-market decoding of PlasmaVault bytes32 market substrates.

Each Fusion market stores its substrate grants as raw ``bytes32`` values whose
internal layout is market-specific (plain padded address, typed structs,
Morpho market ids, ...). This module is the canonical decoder registry used by
the CLI/MCP rendering and importable by external services (e.g. the fusion
registry) via :func:`decode_substrate` (re-exported from :mod:`ipor_fusion`).

Encodings are sourced from the Solidity fuse libraries in the ipor-fusion
contracts repo; every non-trivial decoder cites its library.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from eth_typing import HexAddress

from ipor_fusion.fuses.euler_v2 import (
    EulerV2SwapPoolSubstrate,
    decode_euler_v2_substrate,
)
from ipor_fusion.fuses.hypercore import (
    is_hip3_asset,
    is_native_perp_asset,
    perp_dex_of,
    precompile_index_of,
)
from ipor_fusion.fuses.hyperlend import (
    HYPERLEND_MAX_LTV_SUBSTRATE_TYPE,
    HYPERLEND_MAX_LTV_VALUE_BITS,
)
from ipor_fusion.market_ids import IporFusionMarkets
from ipor_fusion.types import HyperCoreAsset, MarketId, parse_hex_address


@dataclass
class SubstrateInfo:
    address: HexAddress | None = None
    raw_hex: str = ""
    type_label: str = ""
    is_error: bool = False
    extra: dict[str, str] = field(default_factory=dict)


# ── per-market substrate decoders ────────────────────────────────────────────
#
# Bit layout "type<<160": 11 zero bytes + 1 type byte + 20 address bytes
#   hex: [22 zeros][2 type chars][40 address chars]
#
# Bit layout "type<<248": 1 type byte + 11 zero bytes + 20 address bytes
#   hex: [2 type chars][22 zeros][40 address chars]
#   Slippage variant: [2 type chars][62 value chars]


def _address(hex_digits: str) -> HexAddress:
    """The address in 40 hex digits sliced out of a substrate word."""
    return parse_hex_address("0x" + hex_digits)


def _decode_type_lshift160(hex_str: str, types: dict[int, str]) -> SubstrateInfo:
    """Decode type<<160 | address (Ebisu, Midas, Balancer, Velodrome)."""
    type_byte = int(hex_str[22:24], 16)
    addr = _address(hex_str[24:])
    label = types.get(type_byte, f"type={type_byte}")
    return SubstrateInfo(address=addr, type_label=label)


def _decode_type_lshift248(hex_str: str, types: dict[int, str]) -> SubstrateInfo:
    """Decode type<<248 | address_or_value (Odos, Velora, UTS)."""
    type_byte = int(hex_str[0:2], 16)
    if type_byte not in types:
        return _noncanonical(hex_str)
    label = types[type_byte]
    if label == "Slippage":
        value = int(hex_str[2:], 16)
        return SubstrateInfo(
            raw_hex=f"0x{hex_str}", type_label=label, extra={"slippage": str(value)}
        )
    addr = _address(hex_str[24:])
    return SubstrateInfo(address=addr, type_label=label)


def _decode_plain_address(hex_str: str) -> SubstrateInfo:
    """Decode zero-padded address: 12 zero bytes + 20 address bytes."""
    return SubstrateInfo(address=_address(hex_str[24:]))


def _noncanonical(hex_str: str) -> SubstrateInfo:
    """A word the contracts do not read as the grant it resembles. It carries
    no address, yet a balance fuse that walks the list and drops the extra bits
    may still value the address in it."""
    return SubstrateInfo(
        raw_hex=f"0x{hex_str}", type_label="noncanonical", is_error=True
    )


def _decode_strict_plain_address(hex_str: str) -> SubstrateInfo:
    """A substrate-as-asset address: ``isSubstrateAsAssetGranted`` grants only
    the zero-padded word, so dirty upper bits are no grant of the low address."""
    if hex_str[:24] != "0" * 24:
        return _noncanonical(hex_str)
    return _decode_plain_address(hex_str)


def _decode_strict_type_lshift160(hex_str: str, types: dict[int, str]) -> SubstrateInfo:
    """type<<160 | address where Solidity converts the whole ``word >> 160`` to
    the enum: any other upper bits, or a value outside it, reverts there."""
    if hex_str[:22] != "0" * 22 or int(hex_str[22:24], 16) not in types:
        return _noncanonical(hex_str)
    return _decode_type_lshift160(hex_str, types)


_SWAPPER_TYPES = {0: "Unknown", 1: "Token", 2: "Target", 3: "Slippage"}


def _decode_odos(hex_str: str) -> SubstrateInfo:
    """OdosSubstrateLib.sol: type<<248 | payload. OdosSwapperFuse grants a token
    with ``isMarketSubstrateGranted`` on the exact Token word, so bits 247..160
    are zero; a Slippage payload takes all 248 bits."""
    info = _decode_type_lshift248(hex_str, {0: "Unknown", 1: "Token", 2: "Slippage"})
    if info.address is not None and hex_str[2:24] != "0" * 22:
        return _noncanonical(hex_str)
    return info


def _decode_universal_token_swapper(hex_str: str) -> SubstrateInfo:
    """Two layouts share these markets, and the deployed fuse decides which one
    applies: UniversalTokenSwapperSubstrateLib.sol packs type<<248 | payload,
    UniversalTokenSwapperWithVerificationFuse.toBytes32 packs
    selector<<224 | target. The second leaves bytes 4..11 zero.

    A selector may start with a type byte (``0x022c0d9f``), so a non-zero byte
    1..3 selects the second layout too: no word the first library encodes has
    one there, slippages up to 100% included. The word alone cannot prove it: a
    typed fuse handed such a word takes the first byte as the type and ignores
    the rest, so there a Token or Target is granted without a selector. A
    selector of zero grants an address (a token, or a target called without a
    selector) and stays a plain address, with no label: the fuses that compare
    the whole word read it, the typed ones ignore its type byte of zero. A zero
    first byte with non-zero bytes 4..11 is read by neither layout."""
    if hex_str[:24] == "0" * 24:
        return _decode_plain_address(hex_str)
    if hex_str[:2] == "00" and hex_str[8:24] != "0" * 16:
        return _noncanonical(hex_str)
    is_type = int(hex_str[0:2], 16) in _SWAPPER_TYPES and hex_str[2:8] == "0" * 6
    if hex_str[8:24] == "0" * 16 and not is_type:
        return SubstrateInfo(
            address=_address(hex_str[24:]),
            type_label="Target",
            extra={"selector": f"0x{hex_str[:8]}"},
        )
    return _decode_type_lshift248(hex_str, _SWAPPER_TYPES)


def _decode_tac_validator(hex_str: str) -> SubstrateInfo:
    """TacValidatorAddressConverter.sol: a validator address is text split over
    two words (length byte + 31 characters, then the rest), each granted on its
    own. One word names no validator and never holds an EVM address."""
    return SubstrateInfo(raw_hex=f"0x{hex_str}", type_label="TAC_VALIDATOR_WORD")


def _decode_term_finance(hex_str: str) -> SubstrateInfo:
    """TermFinanceSubstrateLib.sol: a SERVICER is the TermRepoServicer address
    in the plain zero-padded form (the whole upper 96 bits zero, as the fuses'
    strict ``isServicerSubstrate`` requires); a COLLATERAL_TOKEN is type byte
    0x01 over ``keccak256(abi.encode(servicer, collateralToken))`` truncated to
    248 bits, a pair key and not an address. REPO_TOKEN_HOLDING is tag 0x02
    over the servicer address with the intervening 88 bits zero."""
    if hex_str[:24] == "0" * 24:
        return SubstrateInfo(address=_address(hex_str[24:]), type_label="SERVICER")
    if hex_str[:2] == "01":
        return SubstrateInfo(raw_hex=f"0x{hex_str}", type_label="COLLATERAL_TOKEN")
    if hex_str[:24] == "02" + "0" * 22:
        return SubstrateInfo(
            address=_address(hex_str[24:]), type_label="REPO_TOKEN_HOLDING"
        )
    return SubstrateInfo(
        raw_hex=f"0x{hex_str}",
        type_label=f"type={int(hex_str[:2], 16)}",
        is_error=True,
    )


def _decode_morpho(hex_str: str) -> SubstrateInfo:
    """Raw bytes32 Morpho market ID — no structure."""
    return SubstrateInfo(raw_hex=f"0x{hex_str}", type_label="morpho_market_id")


def _decode_uniswap_v4(hex_str: str) -> SubstrateInfo:
    """Uniswap V4 two-level whitelist (UniswapV4SubstrateLib.sol): a PoolId
    (raw bytes32, keccak256(abi.encode(PoolKey)) — carries the hook, fee tier
    and tick spacing, unrecoverable offline) or a pool currency granted as
    substrate-as-asset (12 zero bytes + address)."""
    if hex_str[:24] == "0" * 24:
        return SubstrateInfo(
            address=_address(hex_str[24:]), type_label="uniswap_v4_token"
        )
    return SubstrateInfo(raw_hex=f"0x{hex_str}", type_label="uniswap_v4_pool_id")


def _decode_enso(hex_str: str) -> SubstrateInfo:
    """Decode address<<96 | selector<<64 (Enso). EnsoFuse matches the whole
    word (``EnsoSubstrateLib.encode``), so the low 64 bits are zero."""
    if hex_str[48:] != "0" * 16:
        return _noncanonical(hex_str)
    addr = _address(hex_str[0:40])
    selector = f"0x{hex_str[40:48]}"
    return SubstrateInfo(
        address=addr, type_label="ENSO_TARGET", extra={"selector": selector}
    )


def _decode_dolomite(hex_str: str) -> SubstrateInfo:
    """Decode asset<<96 | subAccountId<<88 | canBorrow<<80 (Dolomite).

    DolomiteFuseLib.canSupply / canBorrow compare the whole word, built with a
    canBorrow byte of 0 or 1 and 80 zero bits below it."""
    flag = int(hex_str[42:44], 16)
    if flag > 1 or hex_str[44:] != "0" * 20:
        return _noncanonical(hex_str)
    addr = _address(hex_str[0:40])
    sub_account_id = int(hex_str[40:42], 16)
    can_borrow = flag == 1
    return SubstrateInfo(
        address=addr,
        type_label="DOLOMITE_ASSET",
        extra={"sub_account_id": str(sub_account_id), "can_borrow": str(can_borrow)},
    )


def _decode_aave_v4(hex_str: str) -> SubstrateInfo:
    """Decode type<<248 | spoke<<88 | reserveId<<56 | flags<<48 (Aave V4).

    Source: AaveV4SubstrateLib.sol — type flag 1 = Reserve; the spoke address
    is left-aligned right after the type byte (bits 247..88), followed by a
    uint32 reserveId and a flags byte (bit0 isCollateral, bit1 canBorrow);
    bits 47..0 are reserved. The (spoke, reserveId) pair — not an asset
    address — identifies the market in Aave V4's Hub & Spoke design, so the
    generic type<<248 helper (address in the low 20 bytes) rendered these as
    garbage addresses.
    """
    type_byte = int(hex_str[0:2], 16)
    if type_byte != 1:
        label = "Undefined" if type_byte == 0 else f"type={type_byte}"
        return SubstrateInfo(raw_hex=f"0x{hex_str}", type_label=label, is_error=True)
    flags = int(hex_str[50:52], 16)
    if flags & ~0x03 or int(hex_str[52:], 16):
        return _noncanonical(hex_str)
    return SubstrateInfo(
        address=_address(hex_str[2:42]),
        type_label="AAVE_V4_RESERVE",
        extra={
            "reserve_id": str(int(hex_str[42:50], 16)),
            "is_collateral": str((flags & 0x01) == 1),
            "can_borrow": str((flags & 0x02) == 2),
        },
    )


def _decode_euler_v2(hex_str: str) -> SubstrateInfo:
    """Decode a market-11 word through `decode_euler_v2_substrate`: an
    `EulerFuseLib.substrateToBytes32` eVault entry or, with bit 64 set, an
    `EulerFuseLib.swapPoolSubstrateToBytes32` pool entry (layouts in the
    `EulerV2Substrate` and `EulerV2SwapPoolSubstrate` docstrings).

    The address is left-aligned in the word, so the plain-address path would
    read flag bytes and zero padding as the address.
    """
    substrate = decode_euler_v2_substrate(bytes.fromhex(hex_str))
    sub_account = f"0x{substrate.sub_account_id:02x}"
    if isinstance(substrate, EulerV2SwapPoolSubstrate):
        # The contracts ignore a pool entry's flag bytes, so none are shown.
        return SubstrateInfo(
            address=parse_hex_address(substrate.pool),
            type_label="EULER_SWAP_POOL",
            extra={"sub_account": sub_account},
        )
    return SubstrateInfo(
        address=parse_hex_address(substrate.euler_vault),
        type_label="EULER_VAULT",
        extra={
            "is_collateral": str(substrate.is_collateral),
            "can_borrow": str(substrate.can_borrow),
            "sub_account": sub_account,
        },
    )


def _decode_async_action(hex_str: str) -> SubstrateInfo:
    """Decode AsyncActionFuse typed substrates.

    Source: AsyncActionFuseLib.sol — layout [substrateType 1 byte | data 31 bytes]:
    - ALLOWED_AMOUNT_TO_OUTSIDE (0): data = asset<<88 | uint88 amount, so the
      asset address sits directly after the type byte and the cap amount (in
      token decimals) is baked into the substrate key itself.
    - ALLOWED_TARGETS (1): data = target<<32 | bytes4 selector (7 high bytes
      of the data are zero).
    - ALLOWED_EXIT_SLIPPAGE (2): data = uint248 slippage, WAD (1e18 = 100%).
    """
    type_byte = int(hex_str[0:2], 16)
    if type_byte == 0:
        return SubstrateInfo(
            address=_address(hex_str[2:42]),
            type_label="ALLOWED_AMOUNT_TO_OUTSIDE",
            extra={"amount": str(int(hex_str[42:64], 16))},
        )
    if type_byte == 1:
        return SubstrateInfo(
            address=_address(hex_str[16:56]),
            type_label="ALLOWED_TARGETS",
            extra={"selector": f"0x{hex_str[56:64]}"},
        )
    if type_byte == 2:
        return SubstrateInfo(
            raw_hex=f"0x{hex_str}",
            type_label="ALLOWED_EXIT_SLIPPAGE",
            extra={"slippage": str(int(hex_str[2:64], 16))},
        )
    return SubstrateInfo(
        raw_hex=f"0x{hex_str}", type_label=f"type={type_byte}", is_error=True
    )


_EXTERNAL_STATE_ADDRESS_TYPES = {1: "ASSET", 3: "CUSTODIAN", 4: "BALANCE_ACCOUNT"}
# Zero bits the fuses' whole-word grant checks require, as hex spans of the
# word. CUSTODIAN has none: only ExternalStateExecutor reads it, and it takes
# the low 160 bits of whatever was granted.
_EXTERNAL_STATE_PADDING = {1: (2, 24), 2: (2, 16), 4: (2, 24)}
# Scalar guards carry their unit in the extra key, since the four types share
# one payload shape but not one unit.
_EXTERNAL_STATE_SCALAR_TYPES = {
    5: ("STALENESS_MAX", "seconds"),
    6: ("BIG_CHANGE_BPS", "bps"),
    7: ("DUST_THRESHOLD", "percent"),
    8: ("MIN_UPDATE_INTERVAL", "seconds"),
}


def _decode_external_state(hex_str: str) -> SubstrateInfo:
    """Decode ExternalState typed substrates.

    Source: ExternalStateSubstrateLib.sol — layout [substrateType 1 byte |
    payload 31 bytes]:
    - ASSET (1), CUSTODIAN (3), BALANCE_ACCOUNT (4): payload = address in the
      low 20 bytes.
    - TARGET (2): payload = selector<<160 | target, so the 4-byte selector sits
      above the address (the 7 high payload bytes are zero). Note this is the
      mirror image of the async-action TARGET layout, where the selector is
      below the address.
    - STALENESS_MAX (5), BIG_CHANGE_BPS (6), DUST_THRESHOLD (7),
      MIN_UPDATE_INTERVAL (8): payload = uint248 scalar. The extra key names
      the unit -- ``seconds``, ``bps`` or ``percent`` (of one token) -- since
      the four types share a payload shape but not a unit.
    - UNDEFINED (0), the enum's invalid member, and any tag above 8 stay raw.

    An ASSET, TARGET or BALANCE_ACCOUNT word with non-zero padding is
    ``noncanonical``: the fuses check them with ``isMarketSubstrateGranted`` on
    the encoded word (ExternalStateExecutor still reads the low 160 bits of an
    ASSET or BALANCE_ACCOUNT).
    """
    type_byte = int(hex_str[0:2], 16)
    start, end = _EXTERNAL_STATE_PADDING.get(type_byte, (0, 0))
    if hex_str[start:end].strip("0"):
        return _noncanonical(hex_str)
    if type_byte == 0:
        return SubstrateInfo(raw_hex=f"0x{hex_str}", type_label="UNDEFINED")
    if label := _EXTERNAL_STATE_ADDRESS_TYPES.get(type_byte):
        return SubstrateInfo(address=_address(hex_str[24:]), type_label=label)
    if type_byte == 2:
        return SubstrateInfo(
            address=_address(hex_str[24:]),
            type_label="TARGET",
            extra={"selector": f"0x{hex_str[16:24]}"},
        )
    if scalar := _EXTERNAL_STATE_SCALAR_TYPES.get(type_byte):
        label, unit = scalar
        return SubstrateInfo(
            raw_hex=f"0x{hex_str}",
            type_label=label,
            extra={unit: str(int(hex_str[2:], 16))},
        )
    return SubstrateInfo(
        raw_hex=f"0x{hex_str}", type_label=f"type={type_byte}", is_error=True
    )


_CROSSCHAIN_TYPES = {0: "UNDEFINED", 1: "EXECUTOR", 2: "REMOTE_VAULT"}


def _decode_crosschain(hex_str: str) -> SubstrateInfo:
    """Decode type<<248 | chainId<<160 | address (Crosschain market).

    Source: CrosschainSubstrateLib.sol -- EXECUTOR (1) is an executor on the
    vault's own chain (chain id slot zero); REMOTE_VAULT (2) is a remote
    PlasmaVault bound to the 88-bit destination chain id in bits 247..160, so
    the same vault address granted for another chain is a different grant.
    Non-canonical chain slots decode as errors: an EXECUTOR with a nonzero
    slot never matches the fuses' lookup, which uses slot zero; a REMOTE_VAULT
    with slot zero is encodable, grantable and matches the grant predicate,
    but the CCIP and Stargate contracts refuse a route to chain 0, so no
    command can reach it.
    """
    type_byte = int(hex_str[0:2], 16)
    label = _CROSSCHAIN_TYPES.get(type_byte, f"type={type_byte}")
    if type_byte not in (1, 2):
        return SubstrateInfo(
            raw_hex=f"0x{hex_str}", type_label=label, is_error=type_byte > 2
        )
    chain_id = int(hex_str[2:24], 16)
    if (type_byte == 1 and chain_id != 0) or (type_byte == 2 and chain_id == 0):
        return SubstrateInfo(
            raw_hex=f"0x{hex_str}",
            type_label=label,
            is_error=True,
            extra={"chain_id": str(chain_id)},
        )
    info = SubstrateInfo(address=_address(hex_str[24:]), type_label=label)
    if type_byte == 2:
        info.extra = {"chain_id": str(chain_id)}
    return info


_HYPERCORE_TYPES = {
    1: "SPOT_TOKEN",
    2: "PERP_MARKET",
    3: "DESTINATION",
    4: "BUILDER",
    5: "CONFIG",
    6: "SEND_CAP",
    7: "PERP_POSITION_CAP",
    8: "SPOT_MARKET",
    9: "SPOT_BALANCE_CAP",
}
# HyperCoreSubstrateLib.ConfigKey member names, by enum value.
_HYPERCORE_CONFIG_KEYS = {
    1: "WindowTransferSeconds",
    2: "WindowOrderSeconds",
    3: "MaxUsdClassTransferUsd6",
    4: "PerpDexIds",
    5: "SettlementMode",
    6: "SpotSendBridgeEnabled",
    7: "TransferTimeoutSeconds",
    8: "ActivationFeeAllowanceUsdcWei",
    9: "MaxNavJumpBps",
    10: "MaxMarkOracleDeviationBps",
    11: "NavJumpFloorUsd6",
    12: "NavZeroBaselineCapUsd6",
}
# Keys the library keeps for their stable numbering; the fuses ignore them.
_HYPERCORE_RESERVED_CONFIG_KEYS = frozenset({2, 5})


def _decode_hypercore(hex_str: str) -> SubstrateInfo:
    """Decode HyperCore typed substrates.

    Source: HyperCoreSubstrateLib.sol -- ``bytes32(uint256(type) << 248 | data)``,
    a one-byte type tag then a 31-byte (248-bit) payload:
    - SpotToken (1): ``tokenIndex << 160 | evmAsset``.
    - PerpMarket (2): ``asset << 216 | maxNotionalUsd6 << 128 |
      reduceOnlyRequired << 120``; ``asset`` is the CoreWriter action asset
      (``100000 + dex * 10000 + index`` for a HIP-3 market), the cap is USD
      with 6 decimals, the low 120 bits are zero.
    - Destination (3): address in the low 20 bytes.
    - Builder (4): ``maxFeeRateDecibps << 160 | builder``.
    - Config (5): ``key << 240 | uint240 value``. Keys 1..12 are
      WindowTransferSeconds, WindowOrderSeconds (reserved, ignored),
      MaxUsdClassTransferUsd6, PerpDexIds (bitmap: bit i enables perp dex i),
      SettlementMode (reserved, ignored), SpotSendBridgeEnabled,
      TransferTimeoutSeconds, ActivationFeeAllowanceUsdcWei, MaxNavJumpBps,
      MaxMarkOracleDeviationBps, NavJumpFloorUsd6 and NavZeroBaselineCapUsd6.
      Any value of a known key decodes, as in ``decodeConfig``, including
      values ``HyperCoreSubstrates.config`` refuses.
    - SendCap (6): ``tokenIndex << 128 | maxWei`` (Core wei).
    - PerpPositionCap (7): ``asset << 216 | maxPositionNotionalUsd6 << 128``,
      the low 128 bits zero.
    HyperCoreSpotSubstrateLib.sol adds two types that only the spot order fuse
    reads:
    - SpotMarket (8): ``spotIndex << 216 | maxNotionalUsd6 << 128 |
      maxDeviationBps << 112 | windowSeconds << 80``, the low 80 bits zero. Any
      deviation decodes; the fuse refuses 0 and values above 500 bps.
    - SpotBalanceCap (9): ``tokenIndex << 128 | capUsd6``, bits 247..192 zero.
    Words the libraries' decoders revert on come back raw with ``is_error``
    (a tag outside 1..9, an unknown config key, reserved bits set, a
    reduce-only flag other than 0/1): the fuses would reject them, so no
    field of theirs may look granted.
    """
    type_byte = int(hex_str[0:2], 16)
    label = _HYPERCORE_TYPES.get(type_byte)
    if label is None:
        return _hypercore_invalid(hex_str, f"type={type_byte}")
    if type_byte == 5:
        return _decode_hypercore_config(hex_str)
    start, end = _HYPERCORE_RESERVED_SPANS[type_byte]
    if hex_str[start:end].strip("0"):
        return _hypercore_invalid(hex_str, label)
    return _HYPERCORE_FIELD_DECODERS[type_byte](hex_str, label)


def _hypercore_spot_token(hex_str: str, label: str) -> SubstrateInfo:
    return SubstrateInfo(
        address=_address(hex_str[24:]),
        type_label=label,
        extra={"token_index": str(int(hex_str[8:24], 16))},
    )


def _hypercore_perp_market(hex_str: str, label: str) -> SubstrateInfo:
    reduce_flag = int(hex_str[32:34], 16)
    if reduce_flag > 1:
        return _hypercore_invalid(hex_str, label)
    asset = HyperCoreAsset(int(hex_str[2:10], 16))
    extra = {
        "asset": str(asset),
        "max_notional_usd6": str(int(hex_str[10:32], 16)),
        "reduce_only_required": str(reduce_flag == 1).lower(),
    }
    # The HIP-3 coordinates the read precompiles want; absent for an asset
    # outside the native and HIP-3 families, which the perp fuses reject.
    if is_native_perp_asset(asset) or is_hip3_asset(asset):
        extra["dex"] = str(perp_dex_of(asset))
        extra["read_index"] = str(precompile_index_of(asset))
    return SubstrateInfo(raw_hex=f"0x{hex_str}", type_label=label, extra=extra)


def _hypercore_destination(hex_str: str, label: str) -> SubstrateInfo:
    return SubstrateInfo(address=_address(hex_str[24:]), type_label=label)


def _hypercore_builder(hex_str: str, label: str) -> SubstrateInfo:
    return SubstrateInfo(
        address=_address(hex_str[24:]),
        type_label=label,
        extra={"max_fee_rate_decibps": str(int(hex_str[8:24], 16))},
    )


def _hypercore_send_cap(hex_str: str, label: str) -> SubstrateInfo:
    return SubstrateInfo(
        raw_hex=f"0x{hex_str}",
        type_label=label,
        extra={
            "token_index": str(int(hex_str[16:32], 16)),
            "max_wei": str(int(hex_str[32:], 16)),
        },
    )


def _hypercore_perp_position_cap(hex_str: str, label: str) -> SubstrateInfo:
    return SubstrateInfo(
        raw_hex=f"0x{hex_str}",
        type_label=label,
        extra={
            "asset": str(int(hex_str[2:10], 16)),
            "max_position_notional_usd6": str(int(hex_str[10:32], 16)),
        },
    )


def _hypercore_spot_market(hex_str: str, label: str) -> SubstrateInfo:
    return SubstrateInfo(
        raw_hex=f"0x{hex_str}",
        type_label=label,
        extra={
            "spot_index": str(int(hex_str[2:10], 16)),
            "max_notional_usd6": str(int(hex_str[10:32], 16)),
            "max_deviation_bps": str(int(hex_str[32:36], 16)),
            "window_seconds": str(int(hex_str[36:44], 16)),
        },
    )


def _hypercore_spot_balance_cap(hex_str: str, label: str) -> SubstrateInfo:
    return SubstrateInfo(
        raw_hex=f"0x{hex_str}",
        type_label=label,
        extra={
            "token_index": str(int(hex_str[16:32], 16)),
            "cap_usd6": str(int(hex_str[32:], 16)),
        },
    )


# Reserved bits the libraries require to be zero, as hex spans of the word.
_HYPERCORE_RESERVED_SPANS = {
    1: (2, 8),
    2: (34, 64),
    3: (2, 24),
    4: (2, 8),
    6: (2, 16),
    7: (32, 64),
    8: (44, 64),
    9: (2, 16),
}
_HYPERCORE_FIELD_DECODERS: dict[int, Callable[[str, str], SubstrateInfo]] = {
    1: _hypercore_spot_token,
    2: _hypercore_perp_market,
    3: _hypercore_destination,
    4: _hypercore_builder,
    6: _hypercore_send_cap,
    7: _hypercore_perp_position_cap,
    8: _hypercore_spot_market,
    9: _hypercore_spot_balance_cap,
}


def _decode_hypercore_config(hex_str: str) -> SubstrateInfo:
    key = int(hex_str[2:4], 16)
    value = int(hex_str[4:], 16)
    name = _HYPERCORE_CONFIG_KEYS.get(key)
    if name is None:
        return _hypercore_invalid(hex_str, f"CONFIG key={key}")
    extra = {"key": name, "value": str(value)}
    if key in _HYPERCORE_RESERVED_CONFIG_KEYS:
        extra["reserved"] = "true"
    return SubstrateInfo(raw_hex=f"0x{hex_str}", type_label="CONFIG", extra=extra)


def _hypercore_invalid(hex_str: str, label: str) -> SubstrateInfo:
    """A word the HyperCore libraries revert on: raw, flagged, no fields."""
    return SubstrateInfo(
        raw_hex=f"0x{hex_str}",
        type_label=label,
        is_error=True,
        extra={"error": "invalid HyperCore substrate"},
    )


def _decode_lista_lending(hex_str: str) -> SubstrateInfo:
    """ListaLendingSubstrateLib.sol: tag 0x01 (collateral token) or 0x02
    (collateral provider) over 88 zero bits and an address; every other word,
    including one with a tag and dirty bits, is a raw Lista market id."""
    label = _LISTA_LENDING_PREFIXES.get(hex_str[:24])
    if label is None:
        return SubstrateInfo(raw_hex=f"0x{hex_str}", type_label="LISTA_MARKET_ID")
    return SubstrateInfo(address=_address(hex_str[24:]), type_label=label)


_LISTA_LENDING_PREFIXES = {
    "01" + "0" * 22: "COLLATERAL",
    "02" + "0" * 22: "PROVIDER",
}


def _decode_hyperlend(hex_str: str) -> SubstrateInfo:
    """Decode Hyperlend substrates (HyperlendSubstrateLib.sol).

    - Asset: a plain address word, bits 255..160 zero and the word non-zero.
    - MaxLtv: tag 0x01 in bits 255..248, zeros in bits 247..64, the cap in WAD
      in bits 63..0; a value above 1e18 is canonical on chain (the fuse clips
      it), so it decodes without an error.

    The library skips every other word (the zero word, a tag-0x00 word with
    dirty bits, an unknown tag), and a MaxLtv word with dirty reserved bits
    reverts the cap check once the vault has debt: those are flagged, with no
    address and no fields. Works on integers, never on hex slices.
    """
    word = int(hex_str, 16)
    if word != 0 and word >> 160 == 0:
        return SubstrateInfo(address=_address(hex_str[24:]), type_label="ASSET")
    tag = word >> 248
    if tag == HYPERLEND_MAX_LTV_SUBSTRATE_TYPE:
        return _hyperlend_max_ltv(word, hex_str)
    if tag == 0:
        return _noncanonical(hex_str)
    return SubstrateInfo(
        raw_hex=f"0x{hex_str}", type_label=f"type={tag}", is_error=True
    )


def _hyperlend_max_ltv(word: int, hex_str: str) -> SubstrateInfo:
    reserved = (word & ((1 << 248) - 1)) >> HYPERLEND_MAX_LTV_VALUE_BITS
    if reserved:
        return SubstrateInfo(
            raw_hex=f"0x{hex_str}", type_label="MAX_LTV", is_error=True
        )
    value = word & ((1 << HYPERLEND_MAX_LTV_VALUE_BITS) - 1)
    return SubstrateInfo(
        raw_hex=f"0x{hex_str}",
        type_label="MAX_LTV",
        extra={"max_ltv_wad": str(value)},
    )


# Market ID → decoder function.  Markets not listed here get raw hex output.
_SUBSTRATE_DECODERS: dict[MarketId, Callable[[str], SubstrateInfo]] = {}


def _register_markets(
    market_ids: list[int], decoder: Callable[[str], SubstrateInfo]
) -> None:
    for mid in market_ids:
        _SUBSTRATE_DECODERS[MarketId(mid)] = decoder


# Address lists read with bytes32ToAddress, which drops the upper bits:
# Erc20BalanceFuse (ERC20_VAULT_BALANCE; only StEthWrapperFuse compares whole
# words there, for stETH and wstETH), the Moonwell fuses (MOONWELL and
# VENUS_CORE) and the settled reserve vaults (ReserveVaultSettlementLib).
# SPARK stays with them: SparkSupplyFuse and SparkBalanceFuse read no substrate,
# so the contracts settle nothing about its padding.
_register_markets(
    [
        IporFusionMarkets.ERC20_VAULT_BALANCE,
        IporFusionMarkets.SPARK,
        IporFusionMarkets.MOONWELL,
        IporFusionMarkets.RESERVE_VAULT_BOOST,
        IporFusionMarkets.VENUS_CORE,
    ],
    _decode_plain_address,
)
# Address lists behind isSubstrateAsAssetGranted, which grants only the
# zero-padded word (a word with dirty upper bits grants no action)
_register_markets(
    [
        1,
        2,
        3,
        4,
        5,
        6,
        8,
        9,
        10,
        13,
        16,
        17,
        18,
        19,  # MORPHO_FLASH_LOAN — flash-loanable tokens
        20,
        23,
        24,  # FLUID_REWARDS — FluidProofClaimFuse (the distributor)
        25,
        26,
        27,
        34,
        35,
        37,
        44,  # SPARK_LEND — reuses AaveV3SupplyFuse
        46,  # NAPIER
        57,  # COMPOUND_V3_INSTITUTIONAL_USDC — same Compound V3 fuses as market 2
        *range(100_001, 100_021),  # ERC4626_0001 .. ERC4626_0020
        # META_MORPHO_0001 is deployed as Erc4626SupplyFuse (the vault)
        200_001,
        # MerklClaimWrapperFuse (the reward tokens it forwards)
        IporFusionMarkets.MERKL,
        # PlasmaVaultBalanceAssetsValidationFuse
        IporFusionMarkets.ASSETS_BALANCE_VALIDATION,
        # MorphoClaimFuse (the UniversalRewardsDistributor)
        IporFusionMarkets.MORPHO_REWARDS,
        # ReserveVaultSupplyFuse, ListaLendingFlashLoanFuse, ValdoraSupplyFuse
        # and, for the two Lotus ERC4626 markets, Erc4626SupplyFuse
        IporFusionMarkets.RESERVE_VAULT,
        IporFusionMarkets.LISTA_LENDING_FLASH_LOAN,
        IporFusionMarkets.VALDORA,
        IporFusionMarkets.LOTUS_ERC4626_WRAP,
        IporFusionMarkets.LOTUS_ERC4626_YIELD,
    ],
    _decode_strict_plain_address,
)
# Morpho markets — raw bytes32 market ids. MORPHO_FLASH_LOAN (19) is NOT one:
# MorphoFlashLoanFuse gates the loan token via isSubstrateAsAssetGranted, and
# every live market-19 substrate is the zero-padded address form (registry
# census 2026-09-03: 111 of 111 rows on Ethereum, Base and Arbitrum)
_register_markets([14, 41], _decode_morpho)
# Liquity V2: LiquityBalanceFuse and LiquityStabilityPoolFuse read a plain
# registry address, but Ebisu fuses are deployed with this market id as well
# (Ethereum) and grant type<<160 words; a type byte of zero is the plain address
_register_markets(
    [29],
    lambda h: _decode_strict_type_lshift160(h, {0: "", 1: "ZAPPER", 2: "REGISTRY"}),
)
# TAC staking
_register_markets([28], _decode_tac_validator)
# Ebisu
_register_markets(
    [39],
    lambda h: _decode_strict_type_lshift160(
        h, {0: "UNDEFINED", 1: "ZAPPER", 2: "REGISTRY"}
    ),
)
# Midas
_register_markets(
    [45],
    lambda h: _decode_strict_type_lshift160(
        h,
        {
            0: "UNDEFINED",
            1: "M_TOKEN",
            2: "DEPOSIT_VAULT",
            3: "REDEMPTION_VAULT",
            4: "INSTANT_REDEMPTION_VAULT",
            5: "ASSET",
        },
    ),
)
# Balancer
_register_markets(
    [36],
    lambda h: _decode_strict_type_lshift160(
        h, {0: "UNDEFINED", 1: "GAUGE", 2: "POOL", 3: "TOKEN"}
    ),
)
# Velodrome Superchain Slipstream
_register_markets(
    [32],
    lambda h: _decode_strict_type_lshift160(h, {0: "UNDEFINED", 1: "Gauge", 2: "Pool"}),
)
# Velodrome Superchain (VelodromeSuperchainLib.sol): the same type<<160 Gauge /
# Pool layout, decoded strictly
_register_markets(
    [31],
    lambda h: _decode_strict_type_lshift160(h, {0: "UNDEFINED", 1: "Gauge", 2: "Pool"}),
)
# Aerodrome (AreodromeLib.sol) and Aerodrome Slipstream
# (AreodromeSlipstreamLib.sol): the same type<<160 Gauge / Pool layout
_register_markets(
    [30, 33],
    lambda h: _decode_strict_type_lshift160(h, {0: "UNDEFINED", 1: "Gauge", 2: "Pool"}),
)
# Agua Global Carry (AguaSubstrateLib.sol): type<<160 | address
_register_markets(
    [51],
    lambda h: _decode_strict_type_lshift160(
        h, {0: "UNDEFINED", 1: "VAULT", 2: "ASSET"}
    ),
)
# Term Finance: SERVICER / COLLATERAL_TOKEN / REPO_TOKEN_HOLDING
_register_markets([52], _decode_term_finance)
# Aave V4 (id 49 per IporFusionMarkets.sol) — typed Reserve substrates per
# AaveV4SubstrateLib.sol; an earlier draft enum (Asset/Spoke, address in the
# low bytes) shipped here and decoded live substrates to garbage addresses
_register_markets([49], _decode_aave_v4)
# Odos
_register_markets([42], _decode_odos)
# Velora: VeloraSwapperFuse decodes the token from the low 160 bits of any
# Token word, so its padding is not checked
_register_markets(
    [43],
    lambda h: _decode_type_lshift248(h, {0: "Unknown", 1: "Token", 2: "Slippage"}),
)
# Universal Token Swapper: UNIVERSAL_TOKEN_SWAPPER (12) and
# UNIVERSAL_TOKEN_SWAPPER_V2 (1202) carry the same two layouts
_register_markets([12, 1202], _decode_universal_token_swapper)
# Enso
_register_markets([38], _decode_enso)
# Dolomite (id 47 per IporFusionMarkets.sol)
_register_markets([47], _decode_dolomite)
# Euler V2 (eulerVault<<96 | isCollateral<<88 | canBorrow<<80 | subAccounts<<72;
# EulerSwap pool: pool<<96 | subAccount<<72 | 1<<64)
_register_markets([11], _decode_euler_v2)
# Async Action (typed: amount-to-outside / target+selector / exit slippage)
_register_markets([40], _decode_async_action)
# External State (typed: asset / target+selector / custodian / balance account
# / four uint248 guards).
_register_markets([50], _decode_external_state)
# Uniswap V4 (id 53 per IporFusionMarkets.sol): PoolId or pool currency.
_register_markets([53], _decode_uniswap_v4)
# Crosschain (54): EXECUTOR / REMOTE_VAULT typed substrates per
# CrosschainSubstrateLib.sol.
_register_markets([54], _decode_crosschain)
# HyperCore (55): typed substrates per HyperCoreSubstrateLib.sol at the
# release the official deployment was built from, and HyperCoreSpotSubstrateLib.sol.
_register_markets([55], _decode_hypercore)
# Hyperlend (63): Asset and MaxLtv substrates per HyperlendSubstrateLib.sol
# (contracts/fuses/hyperlend/lib/).
_register_markets([IporFusionMarkets.HYPERLEND], _decode_hyperlend)
# Lista Lending (65): market ids and typed words per ListaLendingSubstrateLib.sol.
_register_markets([IporFusionMarkets.LISTA_LENDING], _decode_lista_lending)


# Markets left without a decoder on purpose, each with the reason; they decode
# as no_decoder(NAME). tests/test_substrates.py holds every IporFusionMarkets
# member to a decoder or an entry here, so a new market cannot go unnoticed.
_UNREGISTERED_ON_PURPOSE: dict[MarketId, str] = {
    IporFusionMarkets.LITE_PSM: "IporFusionMarkets.sol declares no substrates "
    "(a ZeroBalanceFuse market)",
    IporFusionMarkets.SPOL_UNSTAKE: "SPOLUnstakeFuse is not in the public contracts "
    "repository, so its grant check cannot be verified",
    IporFusionMarkets.LOTUS: "live grants differ from the two-word layout "
    "IporFusionMarkets.sol describes, and the Lotus fuses are not in the public "
    "contracts repository",
    **{
        MarketId(mid): "no deployment or layout verified in the address registry; "
        "META_MORPHO_0001 is an Erc4626SupplyFuse, but a later one is not assumed"
        for mid in range(200_002, 200_011)
    },
    IporFusionMarkets.EXCHANGE_RATE_VALIDATOR: "packed hook and validator words "
    "(ExchangeRateValidatorConfigLib), not addresses; not mirrored here yet",
    IporFusionMarkets.ZERO_BALANCE_MARKET: "a capability market: no fuse defines a "
    "substrate layout for it",
}


def _build_market_lookup() -> dict[int, str]:
    lookup: dict[int, str] = {}
    for name in dir(IporFusionMarkets):
        if name.startswith("_"):
            continue
        val = getattr(IporFusionMarkets, name)
        if isinstance(val, int):
            lookup[val] = name
    return lookup


_MARKET_LOOKUP: dict[int, str] = _build_market_lookup()


def market_name(market_id: MarketId) -> str:
    return _MARKET_LOOKUP.get(market_id, "UNKNOWN")


_UINT256_MAX = 2**256 - 1


def format_market_label(market_id: MarketId) -> str:
    """Render a market id as ``NAME (id)`` for display.

    Special-cases the ``uint256.max`` sentinel used by burn-fee fuses
    (ZERO_BALANCE_MARKET) — printing the full 78-digit number is noisy.
    """
    if market_id == _UINT256_MAX:
        name = market_name(market_id)
        return f"{name} (uint256.max)" if name != "UNKNOWN" else "uint256.max"
    label = market_name(market_id)
    return f"{label} ({market_id})" if label != "UNKNOWN" else str(market_id)


def decode_substrate(
    raw: bytes | str, market_id: MarketId | None = None
) -> SubstrateInfo:
    """Decode one bytes32 substrate in the context of ``market_id``.

    ``raw`` is the 32-byte value either as ``bytes`` or as a hex string
    (``0x``-prefixed or bare). Anything that is not exactly 32 bytes comes
    back as ``is_error=True``; a market without a registered decoder comes
    back raw with a ``no_decoder(NAME)`` label — never a guessed address.
    """
    if isinstance(raw, str):
        try:
            raw = bytes.fromhex(raw.removeprefix("0x"))
        except ValueError:
            return SubstrateInfo(raw_hex=raw, is_error=True)
    hex_str = raw.hex()
    if len(hex_str) != 64:
        return SubstrateInfo(raw_hex=f"0x{hex_str}", is_error=True)

    if market_id is not None:
        if decoder := _SUBSTRATE_DECODERS.get(market_id):
            return decoder(hex_str)
        # Known-length but no decoder — show raw with warning
        return SubstrateInfo(
            raw_hex=f"0x{hex_str}",
            type_label=f"no_decoder({market_name(market_id)})",
        )

    # No market context — show raw hex
    return SubstrateInfo(raw_hex=f"0x{hex_str}")
