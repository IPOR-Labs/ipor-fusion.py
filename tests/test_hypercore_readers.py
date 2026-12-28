"""HyperCore read side, offline: the precompile ``Call``s, the pending-state
decode through the vault's universal reader, the wad conversion and the NAV
identity against ``HyperCoreValuationLib`` on the HIP-3 test vault's live
state of 2026-10-02 (block 47452386)."""

from __future__ import annotations

import copy
import pickle
from unittest.mock import MagicMock

import pytest
from _multicall import multicall_aware
from eth_abi import decode, encode
from eth_utils import function_signature_to_4byte_selector
from web3 import Web3
from web3.exceptions import ContractLogicError

from ipor_fusion import (
    HyperCoreValuationError,
    PlasmaVault,
    UnsupportedContractVersionError,
)
from ipor_fusion.hypercore import (
    HyperCoreActionClass,
    HyperCoreBbo,
    HyperCoreConfigKey,
    HyperCoreEffectKind,
    HyperCoreNav,
    HyperCorePendingReader,
    HyperCorePendingState,
    HyperCoreReader,
    HyperCoreSpotBalance,
    HyperCoreSubstrates,
    HyperCoreTokenInfo,
    convert_to_wad_int,
    perp_px_decimals,
    read_hypercore_nav,
)
from ipor_fusion.onchain_text import MAX_ONCHAIN_TEXT_CHARS
from ipor_fusion.readers.hypercore import (
    ACCOUNT_MARGIN_SUMMARY_PRECOMPILE,
    CORE_USER_EXISTS_PRECOMPILE,
    L1_BLOCK_NUMBER_PRECOMPILE,
    NATIVE_PERP_DEX,
    PENDING_STATE_TYPE,
    PERP_ASSET_INFO_PRECOMPILE,
    POSITION2_PRECOMPILE,
    SPOT_BALANCE_PRECOMPILE,
    TOKEN_INFO_PRECOMPILE,
    HyperCoreVaultState,
    format_fixed,
    read_hypercore_vault_state,
)
from ipor_fusion.types import (
    Amount,
    Decimals,
    HyperCoreTokenIndex,
    MarketId,
    Price,
)

ZERO = Web3.to_checksum_address("0x" + "00" * 20)
VAULT = Web3.to_checksum_address("0x41c46c328036fa7865d5cb15d531d7c5120f05c8")
READER = Web3.to_checksum_address("0x01fcd96f5049946bd10396b86e0b3d3ae7fff539")
BALANCE_FUSE = Web3.to_checksum_address("0x66f605b579dbe23c552edcf480de71198f3c4cd1")
ORACLE = Web3.to_checksum_address("0x310ab1069ef88bc7752f3a64299cbdc80cc223f7")
USDC = Web3.to_checksum_address("0xb88339cb7199b77e23db6e890353e22632ba630f")
USDC_CORE_EVM = Web3.to_checksum_address("0x6b9e773128f453f5c2c60935ee2de2cbc5390a24")
MARKET = MarketId(54)

# The vault's market grants on 2026-10-02, as `getMarketSubstrates(54)` returned them.
SUBSTRATES = [
    bytes.fromhex(word)
    for word in (
        "010000000000000000000000b88339cb7199b77e23db6e890353e22632ba630f",
        "020001adb20000000000000000e4e1c000000000000000000000000000000000",
        "03000000000000000000000041c46c328036fa7865d5cb15d531d7c5120f05c8",
        "0300000000000000000000002000000000000000000000000000000000000000",
        "06000000000000000000000000000000000000000000000000000002540be400",
        "0501000000000000000000000000000000000000000000000000000000000002",
        "050200000000000000000000000000000000000000000000000000000000001e",
        "0503000000000000000000000000000000000000000000000000000002625a00",
        "0505000000000000000000000000000000000000000000000000000000000001",
        "0506000000000000000000000000000000000000000000000000000000000001",
        "0504000000000000000000000000000000000000000000000000000000000002",
        "040000000000000000000001cee5c4272e246a424aede992c987966736e0f63b",
    )
]
SPOT_TOTAL = 824_500  # Core wei, 8 decimals
USDC_PRICE = (10**8, 8)
TOKEN_INFO = ("USDC", [], 0, "0x" + "00" * 20, USDC_CORE_EVM, 8, 8, -2)
XYZ_ACCOUNT_VALUE = 123_456  # USD6, signed in the ABI


def _selector(signature: str) -> bytes:
    return function_signature_to_4byte_selector(signature)


def _ctx() -> MagicMock:
    ctx = MagicMock()
    ctx.default_block = "latest"
    return ctx


class TestPrecompileCalls:
    reader = HyperCoreReader()

    def test_reads_carry_raw_abi_input_without_a_selector(self):
        call = self.reader.spot_balance(VAULT, 0)
        assert call.to == SPOT_BALANCE_PRECOMPILE
        assert call.data == encode(["address", "uint64"], [VAULT, 0])
        assert self.reader.l1_block_number().data == b""
        assert self.reader.l1_block_number().to == L1_BLOCK_NUMBER_PRECOMPILE
        assert self.reader.core_user_exists(VAULT).to == CORE_USER_EXISTS_PRECOMPILE
        assert self.reader.position(VAULT, 10_002).to == POSITION2_PRECOMPILE
        assert self.reader.account_margin_summary(1, VAULT).data == encode(
            ["uint32", "address"], [1, VAULT]
        )

    def test_results_decode_to_the_library_structs(self):
        balance = self.reader.spot_balance(VAULT, 0).decode(
            encode(["uint64", "uint64", "uint64"], [SPOT_TOTAL, 7, 9])
        )
        assert balance == HyperCoreSpotBalance(SPOT_TOTAL, 7, 9)
        summary = self.reader.account_margin_summary(0, VAULT).decode(
            encode(["int64", "uint64", "uint64", "int64"], [-5, 1, 2, -3])
        )
        assert (summary.account_value, summary.raw_usd) == (-5, -3)
        token = self.reader.token_info(0).decode(
            encode(
                ["(string,uint64[],uint64,address,address,uint8,uint8,int8)"],
                [TOKEN_INFO],
            )
        )
        assert token == HyperCoreTokenInfo(
            "USDC",
            (),
            0,
            Web3.to_checksum_address("0x" + "00" * 20),
            USDC_CORE_EVM,
            8,
            8,
            -2,
        )
        info = self.reader.perp_asset_info(10_000).decode(
            encode(
                ["(string,uint32,uint8,uint8,bool)"], [("xyz:XYZ100", 30, 4, 30, False)]
            )
        )
        assert (info.coin, info.max_leverage, info.only_isolated) == (
            "xyz:XYZ100",
            30,
            False,
        )
        assert info.margin_table_id == 30
        position = self.reader.position(VAULT, 10_002).decode(
            encode(
                ["int64", "uint64", "int64", "uint32", "bool"], [-4, 100, -1, 5, True]
            )
        )
        assert (position.szi, position.leverage, position.is_isolated) == (-4, 5, True)
        assert self.reader.perp_asset_info(10_000).to == PERP_ASSET_INFO_PRECOMPILE
        assert self.reader.token_info(0).to == TOKEN_INFO_PRECOMPILE
        assert (
            self.reader.core_user_exists(VAULT).decode(encode(["bool"], [True])) is True
        )

    @pytest.mark.parametrize(
        ("raw", "shown"),
        [
            ("xyz:NVDA", "xyz:NVDA"),
            ("", ""),
            ("BTC\x1b]0;title\x07", "BTC]0;title"),
            ("BTC\n  NAV: 1.00 USD", "BTC   NAV: 1.00 USD"),
            ("B\u202eT\u200bC", "BTC"),
            ("x" * 10_000, "x" * MAX_ONCHAIN_TEXT_CHARS + "…"),
        ],
        ids=["plain", "empty", "terminal-escape", "line-break", "invisible", "long"],
    )
    def test_names_a_deployer_chose_are_sanitized(self, raw, shown):
        info = self.reader.perp_asset_info(1).decode(
            encode(["(string,uint32,uint8,uint8,bool)"], [(raw, 1, 5, 50, False)])
        )
        token = self.reader.token_info(1).decode(
            encode(
                ["(string,uint64[],uint64,address,address,uint8,uint8,int8)"],
                [(raw, *TOKEN_INFO[1:])],
            )
        )

        assert (info.coin, token.name) == (shown, shown)

    def test_bbo_takes_the_action_asset(self):
        call = self.reader.bbo(110_002)
        # The literal, so a wrong BBO_PRECOMPILE fails.
        assert call.to == Web3.to_checksum_address("0x" + "00" * 18 + "080e")
        assert call.data == encode(["uint32"], [110_002])
        bbo = call.decode(encode(["uint64", "uint64"], [213_750, 213_770]))
        assert bbo == HyperCoreBbo(bid=213_750, ask=213_770)

    def test_bbo_reads_an_empty_side_as_none(self):
        empty_ask = self.reader.bbo(10_200).decode(
            encode(["uint64", "uint64"], [18_700_000, 0])
        )
        assert empty_ask == HyperCoreBbo(bid=18_700_000, ask=None)
        empty_bid = self.reader.bbo(10_200).decode(
            encode(["uint64", "uint64"], [0, 18_800_000])
        )
        assert empty_bid == HyperCoreBbo(bid=None, ask=18_800_000)
        empty = self.reader.bbo(10_220).decode(encode(["uint64", "uint64"], [0, 0]))
        assert empty == HyperCoreBbo(bid=None, ask=None)

    def test_arguments_are_width_checked(self):
        with pytest.raises(ValueError, match="uint64"):
            self.reader.spot_balance(VAULT, 1 << 64)
        with pytest.raises(ValueError, match="uint32"):
            self.reader.perp_asset_info(1 << 32)
        with pytest.raises(ValueError, match="uint32"):
            self.reader.bbo(1 << 32)


USDC = Web3.to_checksum_address("0xb88339cb7199b77e23db6e890353e22632ba630f")
REWARDS_MANAGER = Web3.to_checksum_address("0x" + "5e" * 20)


def _pending_action(**over) -> tuple:
    """``HyperCorePendingLib.PendingAction`` of the released build, a Core ->
    EVM transfer of the underlying waiting for its EVM balance, bound to the
    rewards manager, unless overridden."""
    fields = {
        "pending_until": 1_790_609_642,
        "enqueued_l1_block": 1_164_341_828,
        "enqueued_evm_block": 47_125_670,
        "action_class": 1,  # Transfer
        "deprecated": (0, 0, 0),
        "action_id": 13,  # sendAsset
        "payload_hash": b"\x30" * 32,
        "deprecated_refreshing": False,
        "cached_value_wad": 10**16,
        "action_nonce": 32,
        "effect_kind": 2,  # EVM balance
        "effect_token_index": 0,
        "effect_evm_asset": USDC,
        "timeout_at": 1_790_610_242,
        "expected_balance": 15_000_000,
        "last_order_l1_block": 1_164_000_000,
        "effect_rewards_manager": REWARDS_MANAGER,
        "effect_rewards_update_balance_timestamp": 1_790_600_000,
        "expected_rewards_raw_sum": 15_400_000,
        "expected_rewards_vested_sum": 15_300_000,
        "effect_rewards_transferred_tokens": 7,
        "effect_rewards_last_update_balance": 900_000,
    }
    fields.update(over)
    return (
        fields["pending_until"],
        fields["enqueued_l1_block"],
        fields["enqueued_evm_block"],
        fields["action_class"],
        *fields["deprecated"],
        fields["action_id"],
        fields["payload_hash"],
        fields["deprecated_refreshing"],
        fields["cached_value_wad"],
        fields["action_nonce"],
        fields["effect_kind"],
        fields["effect_token_index"],
        fields["effect_evm_asset"],
        fields["timeout_at"],
        fields["expected_balance"],
        fields["last_order_l1_block"],
        fields["effect_rewards_manager"],
        fields["effect_rewards_update_balance_timestamp"],
        fields["expected_rewards_raw_sum"],
        fields["expected_rewards_vested_sum"],
        fields["effect_rewards_transferred_tokens"],
        fields["effect_rewards_last_update_balance"],
    )


def _pending_state_raw(*, pending: bool, settled: bool, **over) -> bytes:
    inner = encode(
        [PENDING_STATE_TYPE],
        [
            (
                _pending_action(**over),
                pending,
                settled,
                1_168_823_034,
                1_790_931_001,
                True,
            )
        ],
    )
    return encode(["(bytes)"], [(inner,)])


# The pilot reader's answer: 18 words.
PILOT_PENDING_STATE_RAW = encode(["(bytes)"], [(b"\x00" * 18 * 32,)])
# The 2026-10-21 release's reader answers 23 words.
EARLIER_PENDING_STATE_RAW = encode(["(bytes)"], [(b"\x00" * 23 * 32,)])


class TestUniversalRead:
    def test_pending_state_reads_through_the_vault(self):
        ctx = _ctx()
        ctx.call.return_value = _pending_state_raw(pending=True, settled=False)
        reader = HyperCorePendingReader(VAULT, READER)

        state = reader.pending_state().call(ctx)

        to, data = ctx.call.call_args.args[:2]
        assert to == VAULT
        assert data == _selector("read(address,bytes)") + encode(
            ["address", "bytes"], [READER, _selector("pendingState()")]
        )
        assert isinstance(state, HyperCorePendingState)
        assert state.action_class is HyperCoreActionClass.TRANSFER
        assert (state.action_id, state.action_nonce, state.cached_value_wad) == (
            13,
            32,
            10**16,
        )
        assert (state.pending, state.settled) == (True, False)
        assert state.effect_kind is HyperCoreEffectKind.EVM_BALANCE
        assert (state.effect_evm_asset, state.expected_balance) == (USDC, 15_000_000)
        assert (state.timeout_at, state.last_order_l1_block) == (
            1_790_610_242,
            1_164_000_000,
        )
        assert (state.current_l1_block, state.l1_block_available) == (
            1_168_823_034,
            True,
        )
        assert state.payload_hash == b"\x30" * 32
        assert state.effect_rewards_manager == REWARDS_MANAGER
        assert state.effect_rewards_update_balance_timestamp == 1_790_600_000
        assert (state.expected_rewards_raw_sum, state.expected_rewards_vested_sum) == (
            15_400_000,
            15_300_000,
        )
        assert (
            state.effect_rewards_transferred_tokens,
            state.effect_rewards_last_update_balance,
        ) == (7, 900_000)

    def test_the_released_payload_is_twenty_nine_words(self):
        """Decoding a longer payload with a shorter layout passes silently
        and misreads the trailing fields, so the length is pinned."""
        inner = encode(
            [PENDING_STATE_TYPE],
            [(_pending_action(), True, False, 1, 2, True)],
        )
        assert len(inner) == 29 * 32

    @pytest.mark.parametrize(
        ("raw", "size"),
        [(PILOT_PENDING_STATE_RAW, 576), (EARLIER_PENDING_STATE_RAW, 736)],
        ids=["pilot", "earlier"],
    )
    def test_an_earlier_payload_is_refused_by_name(self, raw, size):
        ctx = _ctx()
        ctx.call.return_value = raw
        with pytest.raises(
            UnsupportedContractVersionError,
            match=f"{size} bytes, not the 928 of the released reader "
            r"\(0x43bfe673E7305CDF6cfF85f38117563A41683305\)",
        ):
            HyperCorePendingReader(VAULT, READER).pending_state().call(ctx)

    @pytest.mark.parametrize(
        ("field", "enum"),
        [
            ("action_class", "HyperCoreActionClass"),
            ("effect_kind", "HyperCoreEffectKind"),
        ],
    )
    def test_an_unknown_enum_value_keeps_the_flags(self, field, enum):
        ctx = _ctx()
        ctx.call.return_value = _pending_state_raw(
            pending=True, settled=False, **{field: 99}
        )
        state = HyperCorePendingReader(VAULT, READER).pending_state().call(ctx)
        value = getattr(state, field)
        assert type(value).__name__ == enum
        assert (value.name, value) == ("UNKNOWN_99", 99)
        assert (state.pending, state.settled, state.action_nonce) == (True, False, 32)

    def test_a_pending_margin_transfer_without_an_effect_stays_pending(self):
        ctx = _ctx()
        ctx.call.return_value = _pending_state_raw(
            pending=True, settled=False, effect_kind=0, effect_evm_asset=ZERO
        )
        state = HyperCorePendingReader(VAULT, READER).pending_state().call(ctx)
        assert state.effect_kind is HyperCoreEffectKind.NONE
        assert state.pending and not state.settled

    def test_the_predicates_and_balance_fuse_value_decode_their_payloads(self):
        ctx = _ctx()
        vault = PlasmaVault(VAULT)
        reader = HyperCorePendingReader(VAULT, READER)
        ctx.call.return_value = encode(["(bytes)"], [(encode(["bool"], [True]),)])
        assert reader.is_action_pending().call(ctx) is True
        assert ctx.call.call_args.args[1][4:] == encode(
            ["address", "bytes"], [READER, _selector("isActionPending()")]
        )
        assert reader.is_order_in_flight().call(ctx) is True
        assert ctx.call.call_args.args[1][4:] == encode(
            ["address", "bytes"], [READER, _selector("isOrderInFlight()")]
        )
        ctx.call.return_value = encode(
            ["(bytes)"], [(encode(["uint256"], [8_245_000_000_000_000]),)]
        )
        assert vault.balance_fuse_value(BALANCE_FUSE).call(ctx) == 8_245_000_000_000_000
        data = ctx.call.call_args.args[1]
        assert data[4:] == encode(
            ["address", "bytes"], [BALANCE_FUSE, _selector("balanceOf()")]
        )
        ctx.call.return_value = encode(["(bytes)"], [(b"\x01\x02",)])
        assert (
            vault.universal_read(READER, b"\xaa\xbb\xcc\xdd").call(ctx) == b"\x01\x02"
        )

    def test_an_order_state_maps_the_enums(self):
        ctx = _ctx()
        ctx.call.return_value = _pending_state_raw(
            pending=True,
            settled=False,
            action_class=2,
            effect_kind=0,
            effect_evm_asset=ZERO,
        )
        decoded = HyperCorePendingReader(VAULT, READER).pending_state().call(ctx)
        assert decoded.action_class is HyperCoreActionClass.ORDER
        assert decoded.pending and not decoded.settled


@pytest.mark.parametrize(
    ("value", "decimals", "expected"),
    [
        (0, 6, 0),
        (5, 18, 5),
        (SPOT_TOTAL * 10**8, 16, 8_245_000_000_000_000),
        (-5, 6, -5 * 10**12),
        (25, 19, 3),  # 2.5 rounds up
        (24, 19, 2),
        (-25, 19, -2),  # -2.5 rounds toward +infinity
        (-26, 19, -3),
        (-24, 19, -2),
    ],
)
def test_convert_to_wad_int_rounds_like_ipor_math(value, decimals, expected):
    assert convert_to_wad_int(value, decimals) == expected


_INT256_MAX = (1 << 255) - 1


@pytest.mark.parametrize(
    ("value", "decimals"),
    [
        (_INT256_MAX // 10**4 + 1, 14),
        (-(_INT256_MAX // 10**4 + 1), 14),
        (-(1 << 255), 6),
    ],
)
def test_convert_to_wad_int_overflow_raises_like_ipor_math(value, decimals):
    with pytest.raises(HyperCoreValuationError, match="overflow"):
        convert_to_wad_int(value, decimals)


@pytest.mark.parametrize("decimals", [19, 36])
def test_convert_to_wad_int_refuses_int256_min_scaled_down(decimals):
    # IporMath.divisionInt reverts MathOverflow on type(int256).min.
    with pytest.raises(HyperCoreValuationError, match="overflow"):
        convert_to_wad_int(-(1 << 255), decimals)


def test_convert_to_wad_int_scales_down_by_the_largest_int256_power_of_ten():
    # 10**76 is the largest power of ten int256 holds: 94 decimals.
    assert convert_to_wad_int(10**76, 94) == 1
    assert convert_to_wad_int(-(10**76), 94) == -1
    assert convert_to_wad_int(5 * 10**75, 94) == 1


@pytest.mark.parametrize("decimals", [95, 96, 200])
def test_convert_to_wad_int_refuses_a_divisor_past_int256(decimals):
    # At 95 the contract's int256(10**77) wraps negative; from 96 on 10**(d-18)
    # overflows uint256 and reverts. Neither is a value the SDK can report.
    with pytest.raises(HyperCoreValuationError, match="overflow"):
        convert_to_wad_int(1, decimals)


def test_convert_to_wad_int_accepts_the_largest_scalable_value():
    value = _INT256_MAX // 10**4
    assert convert_to_wad_int(value, 14) == value * 10**4
    assert convert_to_wad_int(-value, 14) == -value * 10**4


@pytest.mark.parametrize(("sz_decimals", "expected"), [(0, 6), (5, 1), (6, 0)])
def test_perp_px_decimals(sz_decimals, expected):
    assert perp_px_decimals(sz_decimals) == expected


@pytest.mark.parametrize("sz_decimals", [-1, 7])
def test_perp_px_decimals_rejects_out_of_range(sz_decimals):
    with pytest.raises(ValueError, match="sz_decimals"):
        perp_px_decimals(sz_decimals)


@pytest.mark.parametrize(
    ("value", "decimals", "places", "expected"),
    [
        (1_234_567, 6, 6, "1.234567"),
        (5, 7, 6, "0.000001"),  # a tie rounds away from zero
        (-5, 7, 6, "-0.000001"),
        (25, 7, 6, "0.000003"),  # half to even would give 0.000002
        (4, 7, 6, "0.000000"),
        (-4, 7, 6, "0.000000"),  # rounds to zero: no sign
        (-1_500_000, 6, 6, "-1.500000"),
        (12, 2, 6, "0.120000"),  # places above decimals
        (1_235, 3, 2, "1.24"),  # places below decimals
        (2**60 + 1, 0, 6, "1152921504606846977.000000"),  # past 2**53
        (7, 1, 0, "1"),
    ],
)
def test_format_fixed(value, decimals, places, expected):
    assert format_fixed(value, decimals, places) == expected


def test_format_fixed_keeps_digits_a_float_loses():
    value = 2**60 + 1
    assert format_fixed(value, 6) == "1152921504606.846977"
    assert f"{value / 10**6:.6f}" != "1152921504606.846977"


def _universal_read(
    data: bytes, *, pending_payload: bytes | None = None, **pending_action: object
) -> bytes:
    """`PlasmaVault.read` double: the pending reader or the balance fuse."""
    target, inner = decode(["address", "bytes"], data[4:])
    if Web3.to_checksum_address(target) == READER:
        if pending_payload is not None:
            return pending_payload
        return _pending_state_raw(pending=False, settled=True, **pending_action)
    assert Web3.to_checksum_address(target) == BALANCE_FUSE
    assert bytes(inner) == _selector("balanceOf()")
    return encode(["(bytes)"], [(encode(["uint256"], [8_245_000_000_000_000]),)])


def _vault_state_handler(
    *,
    exists: bool = True,
    substrates: list[bytes] | None = None,
    xyz_value: int = XYZ_ACCOUNT_VALUE,
    native_value: int = 0,
    spot_total: int = SPOT_TOTAL,
    price: tuple[int, int] | BaseException = USDC_PRICE,
    asset_prices: dict[str, tuple[int, int]] | None = None,
    pending_action: dict[str, object] | None = None,
    pending_payload: bytes | None = None,
):
    """eth_call double for the vault, the oracle and the precompiles;
    ``asset_prices`` overrides ``price`` per EVM asset,
    ``pending_action`` overrides fields of the reader's pending action, and
    ``pending_payload`` replaces the reader's whole answer."""
    words = SUBSTRATES if substrates is None else substrates
    vault_views = {
        _selector("getMarketSubstrates(uint256)"): lambda _d: encode(
            ["bytes32[]"], [words]
        ),
        _selector("getPriceOracleMiddleware()"): lambda _d: encode(
            ["address"], [ORACLE]
        ),
        _selector("read(address,bytes)"): lambda d: _universal_read(
            d, pending_payload=pending_payload, **(pending_action or {})
        ),
    }

    def margin(data: bytes) -> bytes:
        value = {0: native_value, 1: xyz_value}[int.from_bytes(data[:32], "big")]
        return encode(["int64", "uint64", "uint64", "int64"], [value, 0, 0, value])

    def asset_price(data: bytes) -> bytes:
        assert data[:4] == _selector("getAssetPrice(address)")
        (asset,) = decode(["address"], data[4:])
        if asset_prices and Web3.to_checksum_address(asset) in asset_prices:
            return encode(
                ["uint256", "uint256"],
                list(asset_prices[Web3.to_checksum_address(asset)]),
            )
        if isinstance(price, BaseException):
            raise price
        return encode(["uint256", "uint256"], list(price))

    def perp_asset_info(data: bytes) -> bytes:
        assert int.from_bytes(data[:32], "big") == 10_002
        return encode(
            ["(string,uint32,uint8,uint8,bool)"], [("xyz:NVDA", 20, 3, 20, False)]
        )

    responders = {
        VAULT: lambda data: vault_views[data[:4]](data),
        CORE_USER_EXISTS_PRECOMPILE: lambda _d: encode(["bool"], [exists]),
        ACCOUNT_MARGIN_SUMMARY_PRECOMPILE: margin,
        SPOT_BALANCE_PRECOMPILE: lambda _d: encode(["uint64"] * 3, [spot_total, 0, 0]),
        TOKEN_INFO_PRECOMPILE: lambda _d: encode(
            ["(string,uint64[],uint64,address,address,uint8,uint8,int8)"], [TOKEN_INFO]
        ),
        PERP_ASSET_INFO_PRECOMPILE: perp_asset_info,
        ORACLE: asset_price,
    }

    def handler(to: str, data: bytes) -> bytes:
        if to not in responders:
            raise AssertionError(f"unexpected call to {to} {data[:4].hex()}")
        return responders[to](bytes(data))

    return handler


# The SpotToken grant of SUBSTRATES with a reserved bit (data bit 224) set.
_INVALID_SPOT_TOKEN = (int.from_bytes(SUBSTRATES[0], "big") | 1 << 224).to_bytes(
    32, "big"
)
# Config key 13, one past NavZeroBaselineCapUsd6.
_UNKNOWN_CONFIG_KEY = bytes.fromhex(
    "050d000000000000000000000000000000000000000000000000000000000001"
)
# A second PerpDexIds grant beside the one in SUBSTRATES.
_DUPLICATE_PERP_DEX_IDS = HyperCoreSubstrates.config(HyperCoreConfigKey.PERP_DEX_IDS, 2)
# A second spot token, at another index and with its own oracle key.
OTHER_ASSET = Web3.to_checksum_address("0x" + "0a" * 20)
_OTHER_SPOT_TOKEN = HyperCoreSubstrates.spot_token(HyperCoreTokenIndex(7), OTHER_ASSET)


class TestNavIdentity:
    def test_matches_the_valuation_library_leg_by_leg(self):
        ctx = _ctx()
        ctx.call.side_effect = multicall_aware(_vault_state_handler())

        nav = read_hypercore_nav(ctx, VAULT, MARKET)

        assert isinstance(nav, HyperCoreNav)
        assert nav.core_user_exists and nav.perp_dex_bitmap == 0b10
        (usdc,) = nav.spot
        assert (usdc.token_index, usdc.evm_asset, usdc.total) == (0, USDC, SPOT_TOTAL)
        assert (
            usdc.value_wad == 8_245_000_000_000_000
        )  # = the balance fuse's 0.008245 USD
        assert nav.native_perp is not None and nav.native_perp.value_wad == 0
        (xyz,) = nav.hip3
        assert (xyz.dex, xyz.account_value) == (1, XYZ_ACCOUNT_VALUE)
        # USDC at exactly 1.0: the perp equity's wad value is its USDC amount.
        assert nav.perp_price == Price(USDC, Amount(10**8), Decimals(8))
        assert xyz.value_wad == XYZ_ACCOUNT_VALUE * 10**12
        assert nav.value_wad == 8_245_000_000_000_000 + XYZ_ACCOUNT_VALUE * 10**12
        assert nav.balance_wad == nav.value_wad

    def test_perp_equity_is_priced_through_the_usdc_oracle(self):
        ctx = _ctx()
        ctx.call.side_effect = multicall_aware(
            _vault_state_handler(price=(99_980_000, 8))
        )
        nav = read_hypercore_nav(ctx, VAULT, MARKET)
        (usdc,) = nav.spot
        (xyz,) = nav.hip3
        # Spot: 8 wei + 8 price decimals -> wad; perp: 6 + 8 -> wad.
        spot_wad = SPOT_TOTAL * 99_980_000 * 10**2
        xyz_wad = XYZ_ACCOUNT_VALUE * 99_980_000 * 10**4
        assert usdc.value_wad == spot_wad
        assert xyz.value_wad == xyz_wad
        assert nav.value_wad == spot_wad + xyz_wad

    def test_offsetting_perp_legs_count_as_zero_without_a_usdc_price(self):
        ctx = _ctx()
        ctx.call.side_effect = multicall_aware(
            _vault_state_handler(
                native_value=XYZ_ACCOUNT_VALUE,
                xyz_value=-XYZ_ACCOUNT_VALUE,
                spot_total=0,
                price=ContractLogicError("no source"),
            )
        )
        nav = read_hypercore_nav(ctx, VAULT, MARKET)
        assert nav.value_wad == 0
        assert nav.perp_price is None
        assert nav.native_perp is not None and nav.native_perp.value_wad == 0

    def test_cancelling_perp_legs_value_at_zero_whatever_their_display_size(self):
        # The library prices only the summed equity, which is 0 here: it
        # returns before the price. Each leg alone would overflow at wad.
        price = _INT256_MAX // 10**4 + 1
        ctx = _ctx()
        ctx.call.side_effect = multicall_aware(
            _vault_state_handler(
                native_value=1, xyz_value=-1, spot_total=0, price=(price, 8)
            )
        )
        nav = read_hypercore_nav(ctx, VAULT, MARKET)
        assert nav.value_wad == 0
        assert nav.native_perp is not None
        assert nav.native_perp.value_wad == price * 10**4
        (xyz,) = nav.hip3
        assert xyz.value_wad == -price * 10**4

    def test_partly_cancelling_perp_legs_value_only_their_sum(self):
        # 2 - 1 = 1 USD6 of equity fits int256 at wad; the 2 USD6 leg does not.
        price = _INT256_MAX // (2 * 10**4) + 1
        assert price * 10**4 <= _INT256_MAX < 2 * price * 10**4
        ctx = _ctx()
        ctx.call.side_effect = multicall_aware(
            _vault_state_handler(
                native_value=2, xyz_value=-1, spot_total=0, price=(price, 8)
            )
        )
        nav = read_hypercore_nav(ctx, VAULT, MARKET)
        assert nav.value_wad == price * 10**4
        assert nav.native_perp is not None
        assert nav.native_perp.value_wad == 2 * price * 10**4

    def test_offsetting_perp_legs_show_their_priced_values(self):
        ctx = _ctx()
        ctx.call.side_effect = multicall_aware(
            _vault_state_handler(
                native_value=XYZ_ACCOUNT_VALUE,
                xyz_value=-XYZ_ACCOUNT_VALUE,
                spot_total=0,
                price=(99_980_000, 8),
            )
        )
        nav = read_hypercore_nav(ctx, VAULT, MARKET)
        assert nav.value_wad == 0
        assert nav.native_perp is not None
        xyz_wad = XYZ_ACCOUNT_VALUE * 99_980_000 * 10**4
        assert nav.native_perp.value_wad == xyz_wad
        assert [leg.value_wad for leg in nav.hip3] == [-xyz_wad]

    def test_perp_equity_is_priced_once_on_the_sum(self):
        ctx = _ctx()
        ctx.call.side_effect = multicall_aware(
            _vault_state_handler(
                native_value=1, xyz_value=1, spot_total=0, price=(500_000, 18)
            )
        )
        nav = read_hypercore_nav(ctx, VAULT, MARKET)
        # 6 + 18 decimals -> wad divides by 10**6: each leg's 0.5 rounds up
        # to 1, while the sum, 1.0, stays 1.
        assert nav.native_perp is not None
        legs = [nav.native_perp, *nav.hip3]
        assert [leg.value_wad for leg in legs] == [1, 1]
        assert nav.value_wad == 1

    def test_perp_equity_without_a_usdc_grant_counts_as_zero(self):
        ctx = _ctx()
        ctx.call.side_effect = multicall_aware(
            _vault_state_handler(substrates=SUBSTRATES[1:])
        )
        nav = read_hypercore_nav(ctx, VAULT, MARKET)
        assert (nav.spot, nav.perp_price, nav.value_wad) == ((), None, 0)
        (xyz,) = nav.hip3
        assert (xyz.account_value, xyz.value_wad) == (XYZ_ACCOUNT_VALUE, 0)

    def test_perp_equity_is_priced_at_token_0_whatever_the_grant_order(self):
        ctx = _ctx()
        ctx.call.side_effect = multicall_aware(
            _vault_state_handler(
                substrates=[_OTHER_SPOT_TOKEN, *SUBSTRATES],
                spot_total=0,
                asset_prices={OTHER_ASSET: (3 * 10**8, 8)},
            )
        )
        nav = read_hypercore_nav(ctx, VAULT, MARKET)
        assert nav.perp_price == Price(USDC, Amount(10**8), Decimals(8))
        assert nav.value_wad == XYZ_ACCOUNT_VALUE * 10**12

    def test_perp_equity_beside_only_another_spot_token_counts_as_zero(self):
        ctx = _ctx()
        ctx.call.side_effect = multicall_aware(
            _vault_state_handler(
                substrates=[_OTHER_SPOT_TOKEN, *SUBSTRATES[1:]],
                spot_total=0,
                asset_prices={OTHER_ASSET: (3 * 10**8, 8)},
            )
        )
        nav = read_hypercore_nav(ctx, VAULT, MARKET)
        assert (nav.perp_price, nav.value_wad) == (None, 0)
        assert [leg.token_index for leg in nav.spot] == [7]

    @pytest.mark.parametrize(
        ("price", "match"),
        [
            (ContractLogicError("no source"), f"prices no {USDC} \\(token 0\\) for"),
            ((0, 8), f"prices no {USDC} \\(token 0\\) for"),
            (
                (((1 << 255) - 1) // XYZ_ACCOUNT_VALUE + 1, 8),
                "price overflow for token 0",
            ),
        ],
    )
    def test_unpriceable_perp_equity_raises_like_the_library(self, price, match):
        ctx = _ctx()
        ctx.call.side_effect = multicall_aware(
            _vault_state_handler(spot_total=0, price=price)
        )
        with pytest.raises(HyperCoreValuationError, match=match):
            read_hypercore_nav(ctx, VAULT, MARKET)

    def test_a_price_just_below_the_overflow_bound_is_accepted(self):
        bound = ((1 << 255) - 1) // XYZ_ACCOUNT_VALUE
        ctx = _ctx()
        ctx.call.side_effect = multicall_aware(
            _vault_state_handler(spot_total=0, price=(bound, 18))
        )
        nav = read_hypercore_nav(ctx, VAULT, MARKET)
        # 6 + 18 decimals down to wad, rounding half up as IporMath does.
        quotient, remainder = divmod(XYZ_ACCOUNT_VALUE * bound, 10**6)
        assert nav.value_wad == quotient + (2 * remainder >= 10**6)

    def test_perp_equity_that_overflows_on_the_wad_scaling_raises(self):
        # 6 + 8 decimals scale up by 1e4 to wad: the product fits int256, its
        # wad value does not, where IporMath.convertToWadInt reverts MathOverflow.
        price = ((1 << 255) - 1) // (XYZ_ACCOUNT_VALUE * 10**4) + 1
        assert price * XYZ_ACCOUNT_VALUE <= (1 << 255) - 1
        ctx = _ctx()
        ctx.call.side_effect = multicall_aware(
            _vault_state_handler(spot_total=0, price=(price, 8))
        )
        with pytest.raises(HyperCoreValuationError, match="overflow"):
            read_hypercore_nav(ctx, VAULT, MARKET)

    def test_a_nav_sum_that_leaves_int256_raises(self):
        # Each leg fits int256, their sum does not: the library's checked
        # `value +=` reverts there.
        spot_scale, perp_scale = SPOT_TOTAL * 10**2, XYZ_ACCOUNT_VALUE * 10**4
        price = _INT256_MAX // (spot_scale + perp_scale) + 1
        assert max(spot_scale, perp_scale) * price <= _INT256_MAX
        ctx = _ctx()
        ctx.call.side_effect = multicall_aware(_vault_state_handler(price=(price, 8)))
        with pytest.raises(HyperCoreValuationError, match="overflow"):
            read_hypercore_nav(ctx, VAULT, MARKET)

    def test_a_vault_without_a_core_account_values_at_zero(self):
        handler = _vault_state_handler(exists=False)
        targets: list[str] = []

        def recording(to: str, data: bytes) -> bytes:
            targets.append(to)
            return handler(to, data)

        ctx = _ctx()
        ctx.call.side_effect = multicall_aware(recording)
        nav = read_hypercore_nav(ctx, VAULT, MARKET)
        assert (nav.core_user_exists, nav.spot, nav.hip3, nav.value_wad) == (
            False,
            (),
            (),
            0,
        )
        assert nav.native_perp is None and nav.perp_price is None
        assert ACCOUNT_MARGIN_SUMMARY_PRECOMPILE not in targets

    def test_an_invalid_spot_token_grant_raises(self):
        ctx = _ctx()
        ctx.call.side_effect = multicall_aware(
            _vault_state_handler(substrates=[_INVALID_SPOT_TOKEN, *SUBSTRATES[1:]])
        )
        with pytest.raises(HyperCoreValuationError, match="invalid SpotToken"):
            read_hypercore_nav(ctx, VAULT, MARKET)

    def test_an_invalid_spot_token_grant_without_a_core_account_values_at_zero(self):
        ctx = _ctx()
        ctx.call.side_effect = multicall_aware(
            _vault_state_handler(
                exists=False, substrates=[_INVALID_SPOT_TOKEN, *SUBSTRATES[1:]]
            )
        )
        assert read_hypercore_nav(ctx, VAULT, MARKET).value_wad == 0

    @pytest.mark.parametrize("exists", [True, False])
    @pytest.mark.parametrize(
        ("word", "match"),
        [
            (_UNKNOWN_CONFIG_KEY, "invalid Config"),
            (_DUPLICATE_PERP_DEX_IDS, "duplicate PerpDexIds"),
        ],
    )
    def test_an_invalid_config_grant_raises_before_the_account_check(
        self, exists, word, match
    ):
        ctx = _ctx()
        ctx.call.side_effect = multicall_aware(
            _vault_state_handler(exists=exists, substrates=[*SUBSTRATES, word])
        )
        with pytest.raises(HyperCoreValuationError, match=match):
            read_hypercore_nav(ctx, VAULT, MARKET)

    def test_a_failed_native_perp_read_raises(self):
        handler = _vault_state_handler()

        def failing_native_margin(to: str, data: bytes) -> bytes:
            dex = int.from_bytes(data[:32], "big")
            if to == ACCOUNT_MARGIN_SUMMARY_PRECOMPILE and dex == NATIVE_PERP_DEX:
                raise ContractLogicError("precompile failed")
            return handler(to, data)

        ctx = _ctx()
        ctx.call.side_effect = multicall_aware(failing_native_margin)
        with pytest.raises(HyperCoreValuationError, match="dex 0"):
            read_hypercore_nav(ctx, VAULT, MARKET)

    def test_negative_equity_is_the_contracts_revert(self):
        ctx = _ctx()
        ctx.call.side_effect = multicall_aware(_vault_state_handler(xyz_value=-10_000))
        nav = read_hypercore_nav(ctx, VAULT, MARKET)
        assert nav.value_wad < 0
        with pytest.raises(HyperCoreValuationError, match="negative"):
            _ = nav.balance_wad

    def test_an_unpriced_held_token_raises_like_the_library(self):
        ctx = _ctx()
        ctx.call.side_effect = multicall_aware(
            _vault_state_handler(price=ContractLogicError("no source"))
        )
        with pytest.raises(HyperCoreValuationError, match="prices no"):
            read_hypercore_nav(ctx, VAULT, MARKET)

    def test_an_unsupported_dex_bitmap_is_rejected_before_any_read(self):
        bitmap_word = (5 << 248) | (4 << 240) | (1 << 2)  # dex 2 is not HIP-3-supported
        ctx = _ctx()
        ctx.call.side_effect = multicall_aware(
            _vault_state_handler(
                substrates=[SUBSTRATES[0], bitmap_word.to_bytes(32, "big")]
            )
        )
        with pytest.raises(HyperCoreValuationError, match="unsupported HIP-3"):
            read_hypercore_nav(ctx, VAULT, MARKET)

    def test_a_failed_precompile_read_raises(self):
        handler = _vault_state_handler()

        def failing_spot_balance(to: str, data: bytes) -> bytes:
            if to == SPOT_BALANCE_PRECOMPILE:
                raise ContractLogicError("precompile failed")
            return handler(to, data)

        ctx = _ctx()
        ctx.call.side_effect = multicall_aware(failing_spot_balance)
        with pytest.raises(HyperCoreValuationError, match="spotBalance precompile"):
            read_hypercore_nav(ctx, VAULT, MARKET)


class TestVaultState:
    def test_reads_nav_fuse_value_pending_and_perp_markets(self):
        ctx = _ctx()
        ctx.chain_id = 999
        ctx.call.side_effect = multicall_aware(_vault_state_handler(xyz_value=0))

        state = read_hypercore_vault_state(
            ctx, VAULT, BALANCE_FUSE, MARKET, pending_reader=READER
        )

        assert isinstance(state, HyperCoreVaultState)
        assert (state.market_id, state.balance_fuse) == (MARKET, BALANCE_FUSE)
        assert state.nav.value_wad == 8_245_000_000_000_000
        assert state.balance_fuse_value_wad == 8_245_000_000_000_000
        assert state.nav_matches_balance_fuse is True
        assert state.pending is not None and state.pending.action_nonce == 32
        (market,) = state.perp_markets
        assert (market.asset, market.dex, market.read_index) == (110_002, 1, 10_002)
        assert (market.coin, market.max_notional_usd6) == ("xyz:NVDA", 15_000_000)
        assert market.reduce_only_required is False

    def test_a_perp_grant_outside_both_families_leaves_the_rest_readable(self):
        """The contracts value such a vault: only trading the asset reverts."""
        strays = (10_000, 109_999, 100_000_000)
        # PerpMarket layout: type byte 2, asset at bit 216, cap at bit 128.
        words = [
            (2 << 248 | asset << 216 | 1 << 128).to_bytes(32, "big") for asset in strays
        ]
        ctx = _ctx()
        ctx.chain_id = 999
        ctx.call.side_effect = multicall_aware(
            _vault_state_handler(xyz_value=0, substrates=[*words, *SUBSTRATES])
        )
        state = read_hypercore_vault_state(
            ctx, VAULT, BALANCE_FUSE, MARKET, pending_reader=READER
        )
        assert state.unsupported_perp_assets == strays
        assert [market.asset for market in state.perp_markets] == [110_002]
        assert state.nav_matches_balance_fuse is True

    def test_without_a_known_reader_the_pending_state_is_none(self):
        ctx = _ctx()
        ctx.chain_id = 1
        ctx.call.side_effect = multicall_aware(_vault_state_handler(xyz_value=0))
        state = read_hypercore_vault_state(ctx, VAULT, BALANCE_FUSE, MARKET)
        assert state.pending is None and state.nav_matches_balance_fuse is True

    def test_an_undecodable_pending_state_leaves_only_it_none(self):
        ctx = _ctx()
        ctx.chain_id = 999
        ctx.call.side_effect = multicall_aware(
            _vault_state_handler(xyz_value=0, pending_payload=PILOT_PENDING_STATE_RAW)
        )
        state = read_hypercore_vault_state(
            ctx, VAULT, BALANCE_FUSE, MARKET, pending_reader=READER
        )
        assert state.pending is None
        assert state.balance_fuse_value_wad == 8_245_000_000_000_000
        assert state.nav_matches_balance_fuse is True
        assert len(state.perp_markets) == 1

    @pytest.mark.parametrize("field", ["action_class", "effect_kind"])
    def test_an_unknown_enum_value_keeps_the_pending_state(self, field):
        ctx = _ctx()
        ctx.chain_id = 999
        ctx.call.side_effect = multicall_aware(
            _vault_state_handler(xyz_value=0, pending_action={field: 99})
        )
        state = read_hypercore_vault_state(
            ctx, VAULT, BALANCE_FUSE, MARKET, pending_reader=READER
        )
        assert state.pending is not None
        assert getattr(state.pending, field).name == "UNKNOWN_99"
        assert (state.pending.pending, state.pending.settled) == (False, True)


class TestOpenEnums:
    @pytest.mark.parametrize("enum", [HyperCoreActionClass, HyperCoreEffectKind])
    def test_an_undeclared_int_is_a_pseudo_member(self, enum):
        unknown = enum(7)
        assert isinstance(unknown, enum)
        assert (unknown.name, unknown) == ("UNKNOWN_7", 7)
        assert unknown not in list(enum)
        assert len(enum) == 3

    def test_declared_values_stay_singletons(self):
        assert HyperCoreActionClass(1) is HyperCoreActionClass.TRANSFER
        assert HyperCoreEffectKind(2) is HyperCoreEffectKind.EVM_BALANCE

    def test_a_non_int_raises(self):
        with pytest.raises(ValueError, match="not a valid"):
            HyperCoreActionClass("TRANSFER")

    def test_a_pseudo_member_survives_pickle_and_deepcopy(self):
        unknown = HyperCoreEffectKind(7)
        pickled = pickle.loads(pickle.dumps(unknown))  # noqa: S301 -- our own bytes
        for copied in (pickled, copy.deepcopy(unknown)):
            assert type(copied) is HyperCoreEffectKind
            assert (copied.name, copied) == ("UNKNOWN_7", 7)
