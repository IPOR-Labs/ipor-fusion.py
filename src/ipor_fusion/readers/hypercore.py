"""HyperCore (market 55) read side.

Three reads a keeper or an operator needs on a HyperCore vault and no fuse
exposes:

- the HyperCore read precompiles (``HyperCoreLib`` calls them from the
  fuses): plain :class:`Call`s against the same fixed addresses with raw
  ABI-encoded input and no selector, so they batch through
  :class:`~ipor_fusion.core.multicall.Multicall3` like any other read;
- the vault's pending-action state through ``HyperCorePendingReader``, a
  stateless helper the vault delegatecalls through ``UniversalReader.read``
  because the ERC-7201 slot lives in the vault's own storage;
- the NAV identity ``HyperCoreValuationLib.liveValueWad`` computes inside
  ``HyperCoreBalanceFuse.balanceOf``: the granted spot tokens at the oracle
  price plus the signed ``accountValue`` of the native perp dex and of every
  HIP-3 dex the ``PerpDexIds`` config enables, summed in USDC units and
  priced through the oracle key of the ``SpotToken(0)`` grant (without that
  grant, perp equity counts as 0).

Every read runs at ``ctx.default_block``; pin it to compare
:func:`read_hypercore_nav` with :meth:`PlasmaVault.balance_fuse_value` at one
block. Precompile reads need a live HyperEVM node: they fail inside
``eth_simulateV1`` and have no historical Core state.

Status: preview, not production. The contracts behind it are under active development, the SDK follows only their official deployment, and interfaces may change or be removed between minor versions, with no backward compatibility; see ``ipor_fusion.about.PREVIEW_FEATURES``.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Self, TypeVar

from eth_abi import decode
from eth_abi.exceptions import DecodingError
from eth_typing import ChecksumAddress
from eth_utils import function_signature_to_4byte_selector, to_checksum_address

from ipor_fusion.abi_encoding import encode
from ipor_fusion.core.block_witness import (
    BLOCK_NUMBER_CHAINS,
    BlockWitness,
    WitnessLog,
)
from ipor_fusion.core.context import Web3Context, witness_batches
from ipor_fusion.core.contract import Call
from ipor_fusion.core.multicall import Multicall3
from ipor_fusion.core.oracle import PriceOracleMiddleware
from ipor_fusion.core.plasma_vault import PlasmaVault
from ipor_fusion.errors import (
    HyperCorePreHookWiringError,
    HyperCoreValuationError,
    UnsupportedContractVersionError,
)
from ipor_fusion.fuses.hypercore import (
    NATIVE_PERP_DEX,
    SUPPORTED_HIP3_DEXES,
    USDC_TOKEN_INDEX,
    is_hip3_asset,
    is_native_perp_asset,
    perp_dex_of,
    precompile_index_of,
)
from ipor_fusion.fuses.hypercore_pre_hooks import (
    HYPERCORE_CAPITAL_FLOW_PRE_HOOK_ID,
    HyperCorePreHookWiring,
    capital_flow_pre_hook_id,
)
from ipor_fusion.market_ids import IporFusionMarkets
from ipor_fusion.onchain_text import sanitize_onchain_text
from ipor_fusion.substrates import decode_substrate
from ipor_fusion.types import (
    ChainId,
    Decimals,
    FuseAddress,
    HyperCoreActionId,
    HyperCoreAsset,
    HyperCoreTokenIndex,
    MarginTableId,
    MarketId,
    PayloadHash,
    PlasmaVaultAddress,
    Price,
    Timestamp,
)

T = TypeVar("T")

#: The HyperCore market id.
HYPERCORE_MARKET = IporFusionMarkets.HYPERCORE
#: The only chain with the HyperCore precompiles.
HYPEREVM_CHAIN_ID = ChainId(999)
#: ``HyperCorePendingReader`` per chain, as ``ipor-abi`` publishes it. The
#: reader is a stateless helper the vault delegatecalls, so one deployment
#: serves every vault of the released contracts build.
HYPERCORE_PENDING_READERS: dict[ChainId, ChecksumAddress] = {
    HYPEREVM_CHAIN_ID: to_checksum_address(
        "0x43bfe673E7305CDF6cfF85f38117563A41683305"
    ),
}
WAD_DECIMALS = 18
#: ``accountMarginSummary`` reports amounts in USDC units with 6 decimals.
USD6_DECIMALS = 6
#: The most decimals a perp price can carry: Hyperliquid's ``MAX_DECIMALS``,
#: which is 6 for perps (8 for spot). A perp's price has
#: ``PERP_MAX_DECIMALS - szDecimals`` decimals (:func:`perp_px_decimals`).
PERP_MAX_DECIMALS = 6
_INT256_MAX = (1 << 255) - 1
_INT256_MIN = -(1 << 255)


def _precompile(index: int) -> ChecksumAddress:
    return to_checksum_address(f"0x{index:040x}")


SPOT_BALANCE_PRECOMPILE = _precompile(0x801)
WITHDRAWABLE_PRECOMPILE = _precompile(0x803)
MARK_PX_PRECOMPILE = _precompile(0x806)
ORACLE_PX_PRECOMPILE = _precompile(0x807)
L1_BLOCK_NUMBER_PRECOMPILE = _precompile(0x809)
PERP_ASSET_INFO_PRECOMPILE = _precompile(0x80A)
TOKEN_INFO_PRECOMPILE = _precompile(0x80C)
BBO_PRECOMPILE = _precompile(0x80E)
ACCOUNT_MARGIN_SUMMARY_PRECOMPILE = _precompile(0x80F)
CORE_USER_EXISTS_PRECOMPILE = _precompile(0x810)
#: ``position2``: same layout as ``position`` (``0x800``), which reads indexes up
#: to 65535; ``position2`` also reads the HIP-3 ones above. The fuses read
#: ``0x800`` for native perp assets and this one for HIP-3.
POSITION2_PRECOMPILE = _precompile(0x813)
#: ``HyperCoreLib.PRECOMPILE_GAS``: the gas each precompile read gets on chain.
PRECOMPILE_GAS = 100_000

#: The order ``HyperCoreValuationLib`` sums the enabled HIP-3 dexes in.
HIP3_VALUATION_ORDER = (1, 6, 8, 9, 10)


def _validate_uint(value: int, bits: int, name: str) -> None:
    if not 0 <= value < (1 << bits):
        raise ValueError(f"{name} must fit in uint{bits}, got {value}")


def perp_px_decimals(sz_decimals: Decimals) -> Decimals:
    """Decimals of a perp's :meth:`HyperCoreReader.mark_px` and
    :meth:`HyperCoreReader.oracle_px`, from its ``szDecimals``."""
    if not 0 <= sz_decimals <= PERP_MAX_DECIMALS:
        raise ValueError(
            f"sz_decimals must be in 0..{PERP_MAX_DECIMALS}, got {sz_decimals}"
        )
    return Decimals(PERP_MAX_DECIMALS - sz_decimals)


def format_fixed(value: int, decimals: int, places: int = 6) -> str:
    """``value / 10**decimals`` with exactly ``places`` digits after the point,
    rounded half away from zero, in integer arithmetic (``:.6f`` goes through a
    float and loses digits past 2**53). A result of zero carries no sign."""
    if places >= decimals:
        scaled = abs(value) * 10 ** (places - decimals)
    else:
        unit = 10 ** (decimals - places)
        scaled, remainder = divmod(abs(value), unit)
        if 2 * remainder >= unit:
            scaled += 1
    sign = "-" if value < 0 and scaled else ""
    whole, fraction = divmod(scaled, 10**places)
    return f"{sign}{whole}.{fraction:0{places}d}" if places else f"{sign}{whole}"


@dataclass(frozen=True, slots=True)
class HyperCoreSpotBalance:
    """``spotBalance`` precompile result: ``total`` (the held part included)
    and ``hold`` in Core wei of the token, ``entry_ntl`` the entry notional in
    USD as Core reports it, not a token amount."""

    total: int
    hold: int
    entry_ntl: int


@dataclass(frozen=True, slots=True)
class HyperCoreAccountMarginSummary:
    """``accountMarginSummary`` precompile result, USDC units with 6 decimals;
    ``account_value`` and ``raw_usd`` are signed."""

    account_value: int
    margin_used: int
    ntl_pos: int
    raw_usd: int


@dataclass(frozen=True, slots=True)
class HyperCoreTokenInfo:
    """``tokenInfo`` precompile result. ``name`` is sanitized for display, so
    two names can read alike: identify a token by its index."""

    name: str
    spots: tuple[int, ...]
    deployer_trading_fee_share: int
    deployer: ChecksumAddress
    evm_contract: ChecksumAddress
    sz_decimals: Decimals
    wei_decimals: Decimals
    evm_extra_wei_decimals: Decimals


@dataclass(frozen=True, slots=True)
class HyperCorePerpAssetInfo:
    """``perpAssetInfo`` precompile result. ``coin`` is sanitized for display,
    so two names can read alike: identify a market by its index."""

    coin: str
    margin_table_id: MarginTableId
    sz_decimals: Decimals
    max_leverage: int
    only_isolated: bool


@dataclass(frozen=True, slots=True)
class HyperCoreBbo:
    """``bbo`` precompile result: the best bid and ask, ``None`` for an empty
    side of the book, which the precompile answers as 0 (never a real price)."""

    bid: int | None
    ask: int | None


@dataclass(frozen=True, slots=True)
class HyperCorePosition:
    """``position`` precompile result; ``szi`` and ``isolated_raw_usd`` are
    signed."""

    szi: int
    entry_ntl: int
    isolated_raw_usd: int
    leverage: int
    is_isolated: bool


def _spot_balance(values: tuple[int, int, int]) -> HyperCoreSpotBalance:
    return HyperCoreSpotBalance(*values)


def _margin_summary(
    values: tuple[int, int, int, int],
) -> HyperCoreAccountMarginSummary:
    return HyperCoreAccountMarginSummary(*values)


def _token_info(
    values: tuple[str, tuple[int, ...], int, str, str, int, int, int],
) -> HyperCoreTokenInfo:
    name, spots, fee_share, deployer, evm_contract, sz, wei, extra = values
    return HyperCoreTokenInfo(
        name=sanitize_onchain_text(name),
        spots=tuple(spots),
        deployer_trading_fee_share=fee_share,
        deployer=to_checksum_address(deployer),
        evm_contract=to_checksum_address(evm_contract),
        sz_decimals=Decimals(sz),
        wei_decimals=Decimals(wei),
        evm_extra_wei_decimals=Decimals(extra),
    )


def _perp_asset_info(
    values: tuple[str, int, int, int, bool],
) -> HyperCorePerpAssetInfo:
    coin, margin_table_id, sz_decimals, max_leverage, only_isolated = values
    return HyperCorePerpAssetInfo(
        coin=sanitize_onchain_text(coin),
        margin_table_id=MarginTableId(margin_table_id),
        sz_decimals=Decimals(sz_decimals),
        max_leverage=max_leverage,
        only_isolated=only_isolated,
    )


def _position(values: tuple[int, int, int, int, bool]) -> HyperCorePosition:
    return HyperCorePosition(*values)


def _bbo(values: tuple[int, int]) -> HyperCoreBbo:
    bid, ask = values
    return HyperCoreBbo(bid=bid or None, ask=ask or None)


class HyperCoreReader:
    """The HyperCore read precompiles as :class:`Call`s.

    Mirrors ``HyperCoreLib``'s reads, plus :meth:`bbo`: a precompile takes its
    arguments as raw ABI-encoded words (no selector) and answers one
    ABI-encoded value. The perp reads take the *read index* of a market
    (:func:`ipor_fusion.hypercore.precompile_index_of`: the action asset without the HIP-3
    offset); only :meth:`bbo` takes the action asset itself.
    """

    def _read(
        self,
        precompile: ChecksumAddress,
        input_types: Sequence[str],
        values: Sequence[object],
        output_types: list[str],
        decoder: Callable[..., T] | None = None,
    ) -> Call[T]:
        return Call(
            to=precompile,
            data=encode(list(input_types), list(values)) if input_types else b"",
            output_types=output_types,
            decoder=decoder,
        )

    def core_user_exists(self, user: ChecksumAddress) -> Call[bool]:
        """Whether ``user`` has a Core account (a vault gets one with its
        first EVM -> Core deposit; NAV is 0 before that)."""
        return self._read(
            CORE_USER_EXISTS_PRECOMPILE, ["address"], [user], ["bool"], bool
        )

    def spot_balance(
        self, user: ChecksumAddress, token_index: HyperCoreTokenIndex
    ) -> Call[HyperCoreSpotBalance]:
        _validate_uint(token_index, 64, "token_index")
        return self._read(
            SPOT_BALANCE_PRECOMPILE,
            ["address", "uint64"],
            [user, token_index],
            ["uint64", "uint64", "uint64"],
            _spot_balance,
        )

    def account_margin_summary(
        self, dex: int, user: ChecksumAddress
    ) -> Call[HyperCoreAccountMarginSummary]:
        """Equity of ``user`` on perp ``dex`` (0 native, otherwise a HIP-3 dex
        index): margin, PnL, funding and fees already netted."""
        _validate_uint(dex, 32, "dex")
        return self._read(
            ACCOUNT_MARGIN_SUMMARY_PRECOMPILE,
            ["uint32", "address"],
            [dex, user],
            ["int64", "uint64", "uint64", "int64"],
            _margin_summary,
        )

    def token_info(self, token_index: HyperCoreTokenIndex) -> Call[HyperCoreTokenInfo]:
        _validate_uint(token_index, 64, "token_index")
        return self._read(
            TOKEN_INFO_PRECOMPILE,
            ["uint64"],
            [token_index],
            ["(string,uint64[],uint64,address,address,uint8,uint8,int8)"],
            _token_info,
        )

    def perp_asset_info(self, read_index: int) -> Call[HyperCorePerpAssetInfo]:
        _validate_uint(read_index, 32, "read_index")
        return self._read(
            PERP_ASSET_INFO_PRECOMPILE,
            ["uint32"],
            [read_index],
            ["(string,uint32,uint8,uint8,bool)"],
            _perp_asset_info,
        )

    def position(
        self, user: ChecksumAddress, read_index: int
    ) -> Call[HyperCorePosition]:
        _validate_uint(read_index, 32, "read_index")
        return self._read(
            POSITION2_PRECOMPILE,
            ["address", "uint32"],
            [user, read_index],
            ["int64", "uint64", "int64", "uint32", "bool"],
            _position,
        )

    def withdrawable(self, user: ChecksumAddress) -> Call[int]:
        """USD (6 decimals) ``user`` could withdraw from the native perp dex."""
        return self._read(WITHDRAWABLE_PRECOMPILE, ["address"], [user], ["uint64"])

    def oracle_px(self, read_index: int) -> Call[int]:
        """A perp's oracle price, with :func:`perp_px_decimals` decimals."""
        _validate_uint(read_index, 32, "read_index")
        return self._read(ORACLE_PX_PRECOMPILE, ["uint32"], [read_index], ["uint64"])

    def mark_px(self, read_index: int) -> Call[int]:
        """A perp's mark price, with :func:`perp_px_decimals` decimals."""
        _validate_uint(read_index, 32, "read_index")
        return self._read(MARK_PX_PRECOMPILE, ["uint32"], [read_index], ["uint64"])

    def bbo(self, asset: HyperCoreAsset) -> Call[HyperCoreBbo]:
        """The best bid and ask of ``asset``, the action asset an order takes
        (a HIP-3 read index answers another market's book). A perp's prices
        have :func:`perp_px_decimals` decimals."""
        _validate_uint(asset, 32, "asset")
        return self._read(
            BBO_PRECOMPILE, ["uint32"], [asset], ["uint64", "uint64"], _bbo
        )

    def l1_block_number(self) -> Call[int]:
        return self._read(L1_BLOCK_NUMBER_PRECOMPILE, [], [], ["uint64"])


class _OpenIntEnum(IntEnum):
    """An ``IntEnum`` that decodes an undeclared int to an ``UNKNOWN_<n>``
    pseudo-member, so a value a later contracts release adds keeps the rest of
    the decoded struct. Each decode builds a new pseudo-member: compare them
    with ``==``, since ``is`` holds only for declared members."""

    @classmethod
    def _missing_(cls, value: object) -> Self | None:
        if not isinstance(value, int):
            return None
        member = int.__new__(cls, value)
        member._name_ = f"UNKNOWN_{value}"
        member._value_ = value
        return member


class HyperCoreActionClass(_OpenIntEnum):
    """``HyperCorePendingLib.ActionClass``.

    An undeclared value decodes to an ``UNKNOWN_<n>`` pseudo-member: it equals
    ``n`` and is not in ``list(HyperCoreActionClass)``. A ``match`` over the
    members is therefore not exhaustive, although type checkers accept it as
    such.
    """

    NONE = 0
    TRANSFER = 1
    ORDER = 2


class HyperCoreEffectKind(_OpenIntEnum):
    """``HyperCorePendingLib.EFFECT_*``: the balance a transfer waits for
    before it counts as settled.

    An undeclared value decodes to an ``UNKNOWN_<n>`` pseudo-member, as in
    :class:`HyperCoreActionClass`.
    """

    NONE = 0
    CORE_SPOT = 1
    EVM_BALANCE = 2


@dataclass(frozen=True, slots=True)
class HyperCorePendingState:
    """``HyperCorePendingReader.pendingState()``: the ``PendingAction`` struct
    and the predicates the pre-hooks apply.

    Only ``pending`` and ``settled`` are authoritative: a settled action keeps
    its fields until a pre-hook's ``settleIfReady()`` clears every field of
    the record except ``action_nonce`` and ``last_order_l1_block``. A
    transfer with an effect settles once the window has passed and the Core
    L1 block moved past the enqueue, and then only when the expected balance
    is observed (``expected_balance`` of ``effect_token_index`` on Core spot,
    or of ``effect_evm_asset`` on the EVM) or ``timeout_at`` has passed.

    The ``effect_rewards_*`` and ``expected_rewards_*`` fields are non-zero
    only for a Core -> EVM bridge of the vault's underlying sent while a
    rewards manager is set. ``effect_rewards_manager`` is that manager;
    ``expected_rewards_raw_sum`` and ``expected_rewards_vested_sum`` are
    thresholds like ``expected_balance``; the other three
    ``effect_rewards_*`` fields are the manager's ``getVestingData()`` at
    send.

    With ``l1_block_available`` false and a record present, the reader does
    not evaluate the predicates and reports ``pending`` true and ``settled``
    false, as the pre-hooks keep the vault blocked then.
    """

    pending_until: Timestamp
    enqueued_l1_block: int
    enqueued_evm_block: int
    action_class: HyperCoreActionClass
    action_id: HyperCoreActionId
    payload_hash: PayloadHash
    cached_value_wad: int
    action_nonce: int
    effect_kind: HyperCoreEffectKind
    effect_token_index: HyperCoreTokenIndex
    effect_evm_asset: ChecksumAddress
    timeout_at: Timestamp
    expected_balance: int
    last_order_l1_block: int
    effect_rewards_manager: ChecksumAddress
    effect_rewards_update_balance_timestamp: Timestamp
    expected_rewards_raw_sum: int
    expected_rewards_vested_sum: int
    effect_rewards_transferred_tokens: int
    effect_rewards_last_update_balance: int
    pending: bool
    settled: bool
    current_l1_block: int
    current_timestamp: Timestamp
    l1_block_available: bool


# The four deprecated fields (settlement mode, reported result, result L1
# block, refreshing) keep their slots and are never written.
_PENDING_ACTION_TYPE = (
    "(uint64,uint64,uint64,uint8,uint8,uint8,uint64,uint24,bytes32,bool,uint256,"
    "uint256,uint8,uint64,address,uint64,uint256,uint64,"
    "address,uint32,uint256,uint256,uint128,uint128)"
)
PENDING_STATE_TYPE = f"({_PENDING_ACTION_TYPE},bool,bool,uint64,uint64,bool)"
_PENDING_STATE_SELECTOR = function_signature_to_4byte_selector("pendingState()")
_IS_ACTION_PENDING_SELECTOR = function_signature_to_4byte_selector("isActionPending()")
_IS_ORDER_IN_FLIGHT_SELECTOR = function_signature_to_4byte_selector("isOrderInFlight()")

_PendingAction = tuple[
    int, int, int, int, int, int, int, int, bytes, bool, int, int,
    int, int, str, int, int, int, str, int, int, int, int, int,
]  # fmt: skip


def _decode_pending_state(
    values: tuple[_PendingAction, bool, bool, int, int, bool],
) -> HyperCorePendingState:
    state, pending, settled, l1_block, timestamp, l1_available = values
    (
        pending_until,
        enqueued_l1_block,
        enqueued_evm_block,
        action_class,
        _settlement_mode,
        _reported_result,
        _result_l1_block,
        action_id,
        payload_hash,
        _refreshing,
        cached_value_wad,
        action_nonce,
        effect_kind,
        effect_token_index,
        effect_evm_asset,
        timeout_at,
        expected_balance,
        last_order_l1_block,
        effect_rewards_manager,
        effect_rewards_update_balance_timestamp,
        expected_rewards_raw_sum,
        expected_rewards_vested_sum,
        effect_rewards_transferred_tokens,
        effect_rewards_last_update_balance,
    ) = state
    return HyperCorePendingState(
        pending_until=Timestamp(pending_until),
        enqueued_l1_block=enqueued_l1_block,
        enqueued_evm_block=enqueued_evm_block,
        action_class=HyperCoreActionClass(action_class),
        action_id=HyperCoreActionId(action_id),
        payload_hash=PayloadHash(bytes(payload_hash)),
        cached_value_wad=cached_value_wad,
        action_nonce=action_nonce,
        effect_kind=HyperCoreEffectKind(effect_kind),
        effect_token_index=HyperCoreTokenIndex(effect_token_index),
        effect_evm_asset=to_checksum_address(effect_evm_asset),
        timeout_at=Timestamp(timeout_at),
        expected_balance=expected_balance,
        last_order_l1_block=last_order_l1_block,
        effect_rewards_manager=to_checksum_address(effect_rewards_manager),
        effect_rewards_update_balance_timestamp=Timestamp(
            effect_rewards_update_balance_timestamp
        ),
        expected_rewards_raw_sum=expected_rewards_raw_sum,
        expected_rewards_vested_sum=expected_rewards_vested_sum,
        effect_rewards_transferred_tokens=effect_rewards_transferred_tokens,
        effect_rewards_last_update_balance=effect_rewards_last_update_balance,
        pending=bool(pending),
        settled=bool(settled),
        current_l1_block=l1_block,
        current_timestamp=Timestamp(timestamp),
        l1_block_available=bool(l1_available),
    )


_PENDING_STATE_SIZE = 29 * 32


def _decode_pending_payload(data: bytes) -> HyperCorePendingState:
    if len(data) != _PENDING_STATE_SIZE:
        raise UnsupportedContractVersionError(
            f"HyperCorePendingReader.pendingState() returned {len(data)} bytes, "
            f"not the {_PENDING_STATE_SIZE} of the released reader "
            f"({HYPERCORE_PENDING_READERS[HYPEREVM_CHAIN_ID]})"
        )
    (values,) = decode([PENDING_STATE_TYPE], data)
    return _decode_pending_state(values)


def _decode_optional_pending_payload(data: bytes) -> HyperCorePendingState | None:
    # A payload the SDK cannot decode leaves only the pending state unknown.
    try:
        return _decode_pending_payload(data)
    except (UnsupportedContractVersionError, DecodingError):
        return None


class HyperCorePendingReader:
    """``HyperCorePendingReader`` through the vault's ``UniversalReader``.

    ``reader`` is the deployed helper (one per chain, never called directly);
    the vault delegatecalls it so it sees the vault's pending slot. Keepers
    gate every action on :meth:`is_action_pending`: the pending-action
    pre-hook reverts ``execute`` and ``updateMarketsBalances`` while it is
    true. :meth:`is_order_in_flight` is the order rate limit: an order placed
    in the current Core L1 block blocks the next one.
    """

    def __init__(self, vault: PlasmaVaultAddress, reader: ChecksumAddress):
        self._vault = PlasmaVault(vault)
        self._reader = reader

    def pending_state(self) -> Call[HyperCorePendingState]:
        """Raises ``UnsupportedContractVersionError`` unless the payload is the
        released reader's 29 words. An action class or effect kind the SDK
        does not know decodes to an ``UNKNOWN_<n>`` pseudo-member."""
        return self._pending_state_payload().map(_decode_pending_payload)

    def _optional_pending_state(self) -> Call[HyperCorePendingState | None]:
        return self._pending_state_payload().map(_decode_optional_pending_payload)

    def _pending_state_payload(self) -> Call[bytes]:
        return self._vault.universal_read(self._reader, _PENDING_STATE_SELECTOR)

    def is_action_pending(self) -> Call[bool]:
        return self._vault.universal_read_decoded(
            self._reader,
            _IS_ACTION_PENDING_SELECTOR,
            output_types=["bool"],
            decoder=bool,
        )

    def is_order_in_flight(self) -> Call[bool]:
        return self._vault.universal_read_decoded(
            self._reader,
            _IS_ORDER_IN_FLIGHT_SELECTOR,
            output_types=["bool"],
            decoder=bool,
        )


def _scale_to_wad(value: int, decimals: int) -> int:
    """Rescale to 18 decimals with ``IporMath``'s rounding, unbounded: for the
    display legs, which the library never computes."""
    if value == 0 or decimals == WAD_DECIMALS:
        return value
    if decimals < WAD_DECIMALS:
        return value * 10 ** (WAD_DECIMALS - decimals)
    divisor = 10 ** (decimals - WAD_DECIMALS)
    quotient, remainder = divmod(abs(value), divisor)
    if value < 0:
        return -(quotient + (2 * remainder > divisor))
    return quotient + (2 * remainder >= divisor)


def convert_to_wad_int(value: int, decimals: int) -> int:
    """``IporMath.convertToWadInt``: rescale a signed ``decimals``-decimal
    integer to 18 decimals, rounding a division half up (ties toward
    +infinity: 2.5 -> 3, -2.5 -> -2), as the contract does.

    Raises :class:`~ipor_fusion.errors.HyperCoreValuationError` where the
    contract reverts ``MathOverflow``: a scale-up whose result leaves
    ``int256``, and ``type(int256).min`` rescaled either way. Also where
    ``10 ** (decimals - 18)`` does not fit ``int256`` (95 decimals and up):
    the contract's cast wraps it negative at 95 and its power overflows from
    96, so it has no value the SDK could report."""
    if value == 0 or decimals == WAD_DECIMALS:
        return value
    if value == _INT256_MIN:
        raise HyperCoreValuationError(
            f"wad conversion overflow: int256 min with {decimals} decimals"
        )
    if decimals < WAD_DECIMALS:
        if abs(value) > _INT256_MAX // 10 ** (WAD_DECIMALS - decimals):
            raise HyperCoreValuationError(
                f"wad conversion overflow: {value} with {decimals} decimals"
            )
    elif 10 ** (decimals - WAD_DECIMALS) > _INT256_MAX:
        raise HyperCoreValuationError(
            f"wad conversion overflow: 10**{decimals - WAD_DECIMALS} divisor"
        )
    return _scale_to_wad(value, decimals)


@dataclass(frozen=True, slots=True)
class HyperCoreSpotLeg:
    """One granted spot token in the NAV: ``total`` Core wei priced through
    the substrate's EVM asset; ``value_wad`` is 0 when ``total`` is."""

    token_index: HyperCoreTokenIndex
    evm_asset: ChecksumAddress
    total: int
    hold: int
    wei_decimals: Decimals | None
    price: Price | None
    value_wad: int


@dataclass(frozen=True, slots=True)
class HyperCorePerpLeg:
    """One perp dex in the NAV: its signed ``accountValue`` (USDC units,
    6 decimals) and that amount priced at :attr:`HyperCoreNav.perp_price` in
    USD wad, 0 when the price is unknown. The priced value is for display:
    the NAV prices the summed equity of all dexes (:class:`HyperCoreNav`)."""

    dex: int
    account_value: int
    value_wad: int


@dataclass(frozen=True, slots=True)
class HyperCoreNav:
    """``HyperCoreValuationLib.liveValueWad`` reproduced leg by leg.

    ``value_wad`` is the signed sum the library computes; the balance fuse
    reverts (``HyperCoreNegativeBalance``) when it is negative, so
    :attr:`balance_wad` raises in that case. The library prices the perp
    equity once, on the sum of the dexes, and counts it as 0 when the sum
    is 0, so the perp legs' ``value_wad`` need not add up to the perp part of
    ``value_wad``: rounding can split them, and legs that cancel out each
    show a value while the perp part is 0.

    ``perp_price`` is the oracle price of the ``SpotToken(0)`` grant's EVM
    asset: ``None`` without a Core account, without that grant, or when the
    read failed. A failed read leaves a value only when the perp equity sums
    to 0; otherwise :func:`read_hypercore_nav` raises.
    """

    core_user_exists: bool
    perp_dex_bitmap: int
    spot: tuple[HyperCoreSpotLeg, ...]
    native_perp: HyperCorePerpLeg | None
    hip3: tuple[HyperCorePerpLeg, ...]
    perp_price: Price | None
    value_wad: int

    @property
    def balance_wad(self) -> int:
        """What ``HyperCoreBalanceFuse.balanceOf()`` returns."""
        if self.value_wad < 0:
            raise HyperCoreValuationError(
                f"HyperCore NAV is negative: {self.value_wad}"
            )
        return self.value_wad


def _supported_hip3_mask() -> int:
    mask = 0
    for dex in SUPPORTED_HIP3_DEXES:
        mask |= 1 << dex
    return mask


# HyperCoreSubstrateLib.SubstrateType.Config. Config words are selected by
# this byte, as substrateType does: a word with an unknown key decodes under
# a "CONFIG key=N" label, so matching the "CONFIG" label would skip it.
_CONFIG_SUBSTRATE_TYPE = 5


def _perp_dex_bitmap(substrates: Sequence[bytes]) -> int:
    """The validated ``PerpDexIds`` bitmap, as ``getPerpDexBitmap``: a Config
    word with an unknown key raises where ``decodeConfig`` reverts
    ``HyperCoreInvalidConfigKey``, a second ``PerpDexIds`` grant where
    ``getConfig`` reverts ``HyperCoreDuplicateConfig``. Always the HyperCore
    layout, whatever id the vault keys the market under."""
    bitmap: int | None = None
    for raw in substrates:
        if raw[0] != _CONFIG_SUBSTRATE_TYPE:
            continue
        info = decode_substrate(raw, HYPERCORE_MARKET)
        if info.is_error:
            raise HyperCoreValuationError(f"invalid Config substrate 0x{raw.hex()}")
        if info.extra["key"] != "PerpDexIds":
            continue
        if bitmap is not None:
            raise HyperCoreValuationError("duplicate PerpDexIds config")
        bitmap = int(info.extra["value"])
    bitmap = bitmap or 0
    if bitmap & ~_supported_hip3_mask():
        raise HyperCoreValuationError(f"unsupported HIP-3 perp dex bitmap {bitmap:#x}")
    return bitmap


def _spot_tokens(
    substrates: Sequence[bytes],
) -> list[tuple[HyperCoreTokenIndex, ChecksumAddress]]:
    """The spot tokens as ``getSpotTokens`` lists them: first grant per token
    index wins, and a ``SpotToken`` word with reserved bits set raises where
    ``decodeSpotToken`` reverts ``HyperCoreInvalidSubstrate``."""
    tokens: list[tuple[HyperCoreTokenIndex, ChecksumAddress]] = []
    seen: set[int] = set()
    for raw in substrates:
        info = decode_substrate(raw, HYPERCORE_MARKET)
        if info.type_label != "SPOT_TOKEN":
            continue
        if info.is_error or info.address is None:
            raise HyperCoreValuationError(f"invalid SpotToken substrate 0x{raw.hex()}")
        index = HyperCoreTokenIndex(int(info.extra["token_index"]))
        if index in seen:
            continue
        seen.add(index)
        tokens.append((index, to_checksum_address(info.address)))
    return tokens


def _spot_leg(
    token_index: HyperCoreTokenIndex,
    evm_asset: ChecksumAddress,
    balance: HyperCoreSpotBalance | None,
    token: HyperCoreTokenInfo | None,
    price: Price | None,
) -> HyperCoreSpotLeg:
    if balance is None:
        raise HyperCoreValuationError(
            f"spotBalance precompile failed for token {token_index}"
        )
    if balance.total == 0:
        return HyperCoreSpotLeg(
            token_index,
            evm_asset,
            0,
            balance.hold,
            token.wei_decimals if token else None,
            price,
            0,
        )
    if token is None:
        raise HyperCoreValuationError(
            f"tokenInfo precompile failed for token {token_index}"
        )
    if price is None or price.amount == 0:
        raise HyperCoreValuationError(
            f"the oracle prices no {evm_asset} (token {token_index})"
        )
    if price.amount > _INT256_MAX // balance.total:
        raise HyperCoreValuationError(f"price overflow for token {token_index}")
    value = convert_to_wad_int(
        balance.total * price.amount, token.wei_decimals + price.decimals
    )
    return HyperCoreSpotLeg(
        token_index,
        evm_asset,
        balance.total,
        balance.hold,
        token.wei_decimals,
        price,
        value,
    )


def _account_value(dex: int, summary: HyperCoreAccountMarginSummary | None) -> int:
    if summary is None:
        raise HyperCoreValuationError(
            f"accountMarginSummary precompile failed for dex {dex}"
        )
    return summary.account_value


def _perp_leg(dex: int, account_value: int, price: Price | None) -> HyperCorePerpLeg:
    if price is None:
        return HyperCorePerpLeg(dex, account_value, 0)
    return HyperCorePerpLeg(
        dex,
        account_value,
        _scale_to_wad(account_value * price.amount, USD6_DECIMALS + price.decimals),
    )


def _perp_value_wad(equity: int, usdc_leg: HyperCoreSpotLeg | None) -> int:
    """``HyperCoreValuationLib._perpValueWad``: the summed perp equity priced
    once, after its two short-circuits (no equity, no ``SpotToken(0)``
    grant)."""
    if equity == 0 or usdc_leg is None:
        return 0
    price = usdc_leg.price
    if price is None or price.amount == 0:
        raise HyperCoreValuationError(
            f"the oracle prices no {usdc_leg.evm_asset} (token "
            f"{USDC_TOKEN_INDEX}) for the perp equity"
        )
    if price.amount > _INT256_MAX // abs(equity):
        raise HyperCoreValuationError(f"price overflow for token {USDC_TOKEN_INDEX}")
    return convert_to_wad_int(equity * price.amount, USD6_DECIMALS + price.decimals)


def _checked_int256(value: int) -> int:
    if not _INT256_MIN <= value <= _INT256_MAX:
        raise HyperCoreValuationError(f"NAV overflow: {value} leaves int256")
    return value


def read_hypercore_nav(
    ctx: Web3Context,
    vault: PlasmaVaultAddress,
    market_id: MarketId = HYPERCORE_MARKET,
) -> HyperCoreNav:
    """Reproduce ``HyperCoreValuationLib.liveValueWad(market_id)`` for the
    vault at ``ctx.default_block``, in two Multicall3 batches. ``market_id``
    is the id the vault keys its HyperCore market under; the grants are
    decoded with the HyperCore layout either way.

    Mirrors the library's order and short-circuits: the Config grants and the
    dex bitmap are validated first, a vault without a Core account values at
    0 before its spot grants are decoded or any perp equity is read, a spot
    token with no balance values at 0 whatever its price (the SDK still reads
    the price, for display, and a failed price read does not raise), perp
    equity that
    sums to 0 or comes without a ``SpotToken(0)`` grant counts as 0 whatever
    the price, and the conditions the library reverts on (an invalid Config
    or ``SpotToken`` grant, no price, overflow, a failed precompile) raise
    :class:`~ipor_fusion.errors.HyperCoreValuationError`.

    The library's NAV-jump check, which compares the live value with the one
    the vault stores for the market, is not reproduced: where the balance
    fuse reverts ``HyperCoreNavJumpExceeded``,
    ``HyperCoreNavJumpFloorNotConfigured``, ``HyperCoreNavJumpConfigInvalid``,
    ``HyperCoreNavJumpReferenceUnavailable`` or
    ``HyperCoreNavZeroBaselineCapExceeded``, this function still returns a
    value.
    """
    pv = PlasmaVault(vault)
    reader = HyperCoreReader()
    multicall = Multicall3(ctx)
    batch = multicall.batch()
    substrates = batch.add(pv.get_market_substrates(market_id))
    oracle_address = batch.add(pv.get_price_oracle_middleware_address())
    exists = batch.add(reader.core_user_exists(vault))
    batch.run()
    bitmap = _perp_dex_bitmap(substrates.value)
    if not exists.value:
        return HyperCoreNav(False, bitmap, (), None, (), None, 0)
    tokens = _spot_tokens(substrates.value)
    oracle = PriceOracleMiddleware(oracle_address.value)
    dexes = [dex for dex in HIP3_VALUATION_ORDER if bitmap & (1 << dex)]
    batch = multicall.batch()
    spot_reads = [
        (
            index,
            evm_asset,
            batch.try_add(reader.spot_balance(vault, index)),
            batch.try_add(reader.token_info(index)),
            batch.try_add(oracle.get_asset_price(evm_asset)),
        )
        for index, evm_asset in tokens
    ]
    native = batch.try_add(reader.account_margin_summary(NATIVE_PERP_DEX, vault))
    summaries = [
        (dex, batch.try_add(reader.account_margin_summary(dex, vault))) for dex in dexes
    ]
    batch.run()
    spot = tuple(
        _spot_leg(index, evm_asset, balance.value, token.value, price.value)
        for index, evm_asset, balance, token, price in spot_reads
    )
    native_value = _account_value(NATIVE_PERP_DEX, native.value)
    hip3_values = [
        (dex, _account_value(dex, summary.value)) for dex, summary in summaries
    ]
    usdc_leg = next((leg for leg in spot if leg.token_index == USDC_TOKEN_INDEX), None)
    perp_price = usdc_leg.price if usdc_leg is not None else None
    equity = native_value + sum(account_value for _, account_value in hip3_values)
    # The library adds the spot legs, then the perp equity, in checked int256
    # arithmetic: it reverts as soon as a running sum leaves the range (the
    # spot legs are non-negative, so their sum is the largest spot partial).
    value = _checked_int256(sum(leg.value_wad for leg in spot))
    value = _checked_int256(value + _perp_value_wad(equity, usdc_leg))
    return HyperCoreNav(
        True,
        bitmap,
        spot,
        _perp_leg(NATIVE_PERP_DEX, native_value, perp_price),
        tuple(
            _perp_leg(dex, account_value, perp_price)
            for dex, account_value in hip3_values
        ),
        perp_price,
        value,
    )


@dataclass(frozen=True, slots=True)
class HyperCorePerpMarket:
    """One granted ``PerpMarket`` substrate with its HIP-3 coordinates and the
    coin name the ``perpAssetInfo`` precompile reports (``None`` when the read
    failed, e.g. a delisted market)."""

    asset: HyperCoreAsset
    dex: int
    read_index: int
    coin: str | None
    max_notional_usd6: int
    reduce_only_required: bool


@dataclass(frozen=True, slots=True)
class HyperCoreVaultState:
    """Everything ``vault info`` shows for a HyperCore market: the NAV legs,
    the balance fuse's own figure, the pending-action state and the granted
    perp markets. ``unsupported_perp_assets`` are the granted ``PerpMarket``
    assets that are neither native nor HIP-3: the contracts accept the grant,
    but it authorizes no order."""

    market_id: MarketId
    balance_fuse: FuseAddress
    nav: HyperCoreNav
    balance_fuse_value_wad: int | None
    pending: HyperCorePendingState | None
    perp_markets: tuple[HyperCorePerpMarket, ...]
    unsupported_perp_assets: tuple[HyperCoreAsset, ...] = ()
    # Which blocks the batches ran in; None when the context named no number.
    block_witness: BlockWitness | None = field(default=None, compare=False)

    @property
    def expected_balance_fuse_value_wad(self) -> int | None:
        """What the balance fuse's ``balanceOf()`` should return: the value
        cached at enqueue while an action is pending, the live NAV otherwise.
        ``None`` when the pending state is unknown."""
        if self.pending is None:
            return None
        if self.pending.pending:
            return self.pending.cached_value_wad
        return self.nav.value_wad

    @property
    def nav_matches_balance_fuse(self) -> bool | None:
        """Whether the balance fuse returns `expected_balance_fuse_value_wad`.
        ``None`` when the fuse value is unavailable. With the pending state
        unknown, ``True`` when the fuse returns the live NAV and ``None`` when
        it does not: the difference may be a pending action's cached value."""
        if self.balance_fuse_value_wad is None:
            return None
        expected = self.expected_balance_fuse_value_wad
        if expected is None:
            return True if self.balance_fuse_value_wad == self.nav.value_wad else None
        return self.balance_fuse_value_wad == expected


def _granted_perp_markets(
    substrates: Sequence[bytes],
) -> list[tuple[HyperCoreAsset, int, bool]]:
    markets: list[tuple[HyperCoreAsset, int, bool]] = []
    for raw in substrates:
        info = decode_substrate(raw, HYPERCORE_MARKET)
        if info.type_label != "PERP_MARKET" or info.is_error:
            continue
        markets.append(
            (
                HyperCoreAsset(int(info.extra["asset"])),
                int(info.extra["max_notional_usd6"]),
                info.extra["reduce_only_required"] == "true",
            )
        )
    return markets


def _is_perp_asset(asset: HyperCoreAsset) -> bool:
    return is_native_perp_asset(asset) or is_hip3_asset(asset)


def read_hypercore_vault_state(
    ctx: Web3Context,
    vault: PlasmaVaultAddress,
    balance_fuse: FuseAddress,
    market_id: MarketId = HYPERCORE_MARKET,
    *,
    pending_reader: ChecksumAddress | None = None,
) -> HyperCoreVaultState:
    """:func:`read_hypercore_nav` plus the balance fuse's ``balanceOf()`` in
    the vault's context, the pending state (when a reader is known for the
    chain or given, and its answer decodes; ``None`` otherwise, without
    affecting the rest) and the granted perp markets with their coin names, all
    at ``ctx.default_block``. A granted asset outside both perp families goes
    in ``unsupported_perp_assets``.

    The reads take several batches, and a node can answer each from another
    block. With a context pinned to a number, ``block_witness`` says whether
    they all ran in it (its ``status``); the substrate read between the batches
    is not covered."""
    block = ctx.default_block
    log = None
    if (
        isinstance(ctx, Web3Context)
        and isinstance(block, int)
        and ctx.chain_id in BLOCK_NUMBER_CHAINS
    ):
        log = WitnessLog("number", block, block)
        ctx = ctx.at_block(block)
        witness_batches(ctx, log)
    nav = read_hypercore_nav(ctx, vault, market_id)
    pv = PlasmaVault(vault)
    reader = HyperCoreReader()
    pending_reader = pending_reader or HYPERCORE_PENDING_READERS.get(ctx.chain_id)
    grants = _granted_perp_markets(pv.get_market_substrates(market_id).call(ctx))
    granted = [grant for grant in grants if _is_perp_asset(grant[0])]
    batch = Multicall3(ctx).batch()
    fuse_value = batch.try_add(pv.balance_fuse_value(balance_fuse))
    pending = (
        batch.try_add(
            HyperCorePendingReader(vault, pending_reader)._optional_pending_state()
        )
        if pending_reader is not None
        else None
    )
    infos = [
        batch.try_add(reader.perp_asset_info(precompile_index_of(asset)))
        for asset, _, _ in granted
    ]
    batch.run()
    perp_markets = tuple(
        HyperCorePerpMarket(
            asset=asset,
            dex=perp_dex_of(asset),
            read_index=precompile_index_of(asset),
            coin=info.value.coin if info.value is not None else None,
            max_notional_usd6=cap,
            reduce_only_required=reduce_only,
        )
        for (asset, cap, reduce_only), info in zip(granted, infos, strict=True)
    )
    return HyperCoreVaultState(
        market_id=market_id,
        balance_fuse=balance_fuse,
        nav=nav,
        balance_fuse_value_wad=fuse_value.value,
        pending=pending.value if pending is not None else None,
        perp_markets=perp_markets,
        unsupported_perp_assets=tuple(
            asset for asset, _, _ in grants if not _is_perp_asset(asset)
        ),
        block_witness=log.report() if log else None,
    )


def read_hypercore_pre_hook_check(
    ctx: Web3Context, wiring: HyperCorePreHookWiring
) -> None:
    """Raise `HyperCorePreHookWiringError` unless ``wiring``'s capital-flow
    hook answers the capital-flow marker, and its pending-action hook has code
    and does not answer the marker.

    Run it before ``wiring.set_pre_hook_implementations``. Governance refuses
    capital-flow selectors not wired to a hook with the marker (so a swapped
    pair) only once the market-55 balance fuse is registered; before that, and
    for a pending-action hook without code at any time, the wiring installs
    without error, then every deposit, exit, ``execute`` and
    ``updateMarketsBalances`` reverts until the hooks are re-wired. The check also catches a ``capital_flow_hook`` that is
    not a capital-flow hook. It cannot prove ``pending_action_hook`` is a
    pending-action hook: any contract without the marker passes as one."""
    # Raw return data, compared whole: the action fuses accept exactly the
    # 32-byte marker, which a bytes32 decode cannot tell from a longer answer.
    results = (
        Multicall3(ctx)
        .aggregate3(
            [
                capital_flow_pre_hook_id(wiring.capital_flow_hook),
                capital_flow_pre_hook_id(wiring.pending_action_hook),
            ]
        )
        .call(ctx)
    )
    # A revert and an empty answer (no code) are both no answer.
    answers = [data if ok and data else None for ok, data in results]
    capital_flow_answer, pending_action_answer = answers
    problem = _pre_hook_marker_problem(capital_flow_answer, pending_action_answer)
    if problem is None and not ctx.rpc.get_code(
        wiring.pending_action_hook, block=ctx.default_block
    ):
        problem = "pending_action_hook has no code"
    if problem is not None:
        raise HyperCorePreHookWiringError(
            f"{problem} (capital_flow_hook={wiring.capital_flow_hook}, "
            f"pending_action_hook={wiring.pending_action_hook})"
        )


def _pre_hook_marker_problem(
    capital_flow_answer: bytes | None, pending_action_answer: bytes | None
) -> str | None:
    """What the two marker answers say is wrong with the pair; ``None`` when
    only the capital-flow hook carries the marker."""
    capital_flow = capital_flow_answer == HYPERCORE_CAPITAL_FLOW_PRE_HOOK_ID
    pending_action = pending_action_answer == HYPERCORE_CAPITAL_FLOW_PRE_HOOK_ID
    if capital_flow and pending_action:
        return "both hooks carry the capital-flow marker"
    if pending_action:
        # A reverting capital-flow slot is what the pending-action hook does.
        if capital_flow_answer is None:
            return "the hooks are swapped"
        return "pending_action_hook carries the capital-flow marker"
    if not capital_flow:
        return "capital_flow_hook does not carry the capital-flow marker"
    return None
