"""Property-based tests of the batch calldata decoder, the substrate codecs and
the Morpho share math. Substrate decoders return lowercase addresses
(``HexAddress``), so they are compared lowercased."""

import math
from fractions import Fraction

import pytest
from eth_abi import decode, encode
from eth_abi.tools import get_abi_strategy
from eth_utils import (
    function_signature_to_4byte_selector,
    is_checksum_address,
    to_checksum_address,
)
from hypothesis import example, given, settings
from hypothesis import strategies as st

from ipor_fusion import (
    EulerV2Substrate,
    EulerV2SwapPoolSubstrate,
    FuseAction,
    IporFusionMarkets,
    UniswapV3SwapFuse,
    decode_euler_v2_substrate,
    decode_execute_calldata,
    decode_fuse_action,
    decode_substrate,
    euler_substrate,
    euler_swap_pool_substrate,
    fuse_classes_for,
)
from ipor_fusion.abi_signature import split_param_types
from ipor_fusion.core.fuse_decoding import _loaded_fuse_classes
from ipor_fusion.crosschain import (
    CrosschainSubstrate,
    CrosschainSubstrateLib,
    CrosschainSubstrateType,
)
from ipor_fusion.readers.morpho import (
    to_assets_down,
    to_assets_up,
)
from ipor_fusion.types import ChainId, EulerSubAccountId, FuseAddress, MarketId

BATCH_SIGNATURES = ("execute((address,bytes)[])", "claimRewards((address,bytes)[])")
UINT88_MAX = (1 << 88) - 1  # CrosschainSubstrateLib: chainId in bits 247..160
UINT128_MAX = (1 << 128) - 1
UINT256_MAX = (1 << 256) - 1

addresses = st.binary(min_size=20, max_size=20).map(to_checksum_address)
nonzero_addresses = addresses.filter(lambda a: int(a, 16) != 0)
fuse_actions = st.builds(
    FuseAction, fuse=addresses.map(FuseAddress), data=st.binary(max_size=200)
)
MARKETS = sorted(
    {
        getattr(IporFusionMarkets, name)
        for name in dir(IporFusionMarkets)
        if not name.startswith("_")
        and isinstance(getattr(IporFusionMarkets, name), int)
    }
)


# ── execute / claimRewards calldata ──────────────────────────────────────────


@given(
    actions=st.lists(fuse_actions, max_size=8),
    signature=st.sampled_from(BATCH_SIGNATURES),
)
@example(
    actions=[FuseAction(FuseAddress(to_checksum_address("0x" + "12" * 20)), b"x")] * 2,
    signature=BATCH_SIGNATURES[0],
)
def test_batch_calldata_round_trips(actions, signature):
    calldata = FuseAction.encode_execute_payload(actions, signature)
    assert decode_execute_calldata(calldata) == actions


@st.composite
def corrupted_batches(draw):
    """A valid batch with one ABI word overwritten, a truncation or junk
    appended, so most cases reach the decoder past the outer structure."""
    signature = draw(st.sampled_from(BATCH_SIGNATURES))
    actions = draw(st.lists(fuse_actions, min_size=1, max_size=4))
    calldata = bytearray(FuseAction.encode_execute_payload(actions, signature))
    words = (len(calldata) - 4) // 32
    corruption = draw(st.sampled_from(["word", "truncate", "append"]))
    if corruption == "word":
        start = 4 + 32 * draw(st.integers(min_value=0, max_value=words - 1))
        value = draw(
            st.one_of(
                st.sampled_from([0, 1, 31, 32, 33, 2**32, UINT256_MAX]),
                st.integers(min_value=0, max_value=UINT256_MAX),
            )
        )
        calldata[start : start + 32] = value.to_bytes(32, "big")
    elif corruption == "truncate":
        del calldata[draw(st.integers(min_value=4, max_value=len(calldata) - 1)) :]
    else:
        calldata += draw(st.binary(min_size=1, max_size=64))
    return bytes(calldata)


@given(calldata=st.one_of(corrupted_batches(), st.binary(max_size=100)))
def test_untrusted_calldata_decodes_or_raises_value_error(calldata):
    try:
        actions = decode_execute_calldata(calldata)
    except ValueError:
        return
    assert all(isinstance(action, FuseAction) for action in actions)


# ── Uniswap V3 swap path ─────────────────────────────────────────────────────


@given(
    first=nonzero_addresses,
    hops=st.lists(
        st.tuples(st.integers(min_value=0, max_value=(1 << 24) - 1), nonzero_addresses),
        min_size=1,
        max_size=6,
    ),
)
def test_swap_path_reads_back_as_the_fuse_reads_it(first, hops):
    """`UniswapV3SwapFuse.sol` counts ``(length - 20) / 23 + 1`` tokens and
    steps 23 bytes (a token and its fee) from one to the next."""
    tokens = [first, *(token for _, token in hops)]
    fees = [fee for fee, _ in hops]
    action = UniswapV3SwapFuse(FuseAddress(first)).swap_path(
        tokens=tokens, fees=fees, amount_in=1, min_amount_out=0
    )
    ((_, _, path),) = decode(["(uint256,uint256,bytes)"], action.data[4:])
    assert (len(path) - 20) % 23 == 0
    starts = range(0, ((len(path) - 20) // 23 + 1) * 23, 23)
    assert [path[i : i + 20].hex() for i in starts] == [
        token.removeprefix("0x").lower() for token in tokens
    ]
    assert [int.from_bytes(path[i + 20 : i + 23]) for i in starts[:-1]] == fees


# ── decoder dispatch over every declared fuse signature ──────────────────────

FUSE_SIGNATURES = sorted(
    {
        (cls, signature)
        for cls in _loaded_fuse_classes()
        for signature in cls.signatures()
    },
    key=lambda pair: (pair[0].__module__, pair[0].__qualname__, pair[1]),
)


def abi_args(types: list[str]) -> st.SearchStrategy:
    if not types:
        return st.just(())
    return get_abi_strategy(f"({','.join(types)})")


@pytest.mark.parametrize(
    ("fuse_class", "signature"),
    FUSE_SIGNATURES,
    ids=[f"{cls.__name__}.{sig[: sig.index('(')]}" for cls, sig in FUSE_SIGNATURES],
)
@settings(max_examples=5)
@given(data=st.data(), fuse=addresses.map(FuseAddress))
def test_decoder_dispatches_every_declared_signature(fuse_class, signature, data, fuse):
    """Dispatch only: the selector picks the declared signature and class, and
    the signature parser yields types that decode its arguments. Whether an
    encoder builds the right arguments is test_fuse_encoding.py's job."""
    types = split_param_types(signature)
    args = data.draw(abi_args(types))
    calldata = function_signature_to_4byte_selector(signature) + encode(types, args)
    action = FuseAction(fuse=fuse, data=calldata)

    decoded = decode_fuse_action(action, fuse_class)

    assert decoded.signature == signature
    assert decoded.fuse == fuse
    assert encode(types, decoded.args) == calldata[4:]
    assert fuse_class in fuse_classes_for(action)


# ── substrate words ──────────────────────────────────────────────────────────

CROSSCHAIN = IporFusionMarkets.CROSSCHAIN
chain_slots = st.one_of(
    st.sampled_from([0, 1, UINT88_MAX]), st.integers(min_value=0, max_value=UINT88_MAX)
)


@st.composite
def crosschain_substrates(draw):
    kind = draw(
        st.sampled_from(
            [CrosschainSubstrateType.EXECUTOR, CrosschainSubstrateType.REMOTE_VAULT]
        )
    )
    chain_id = (
        0
        if kind is CrosschainSubstrateType.EXECUTOR
        else draw(st.one_of(st.sampled_from([1, UINT88_MAX]), chain_slots))
    )
    if kind is CrosschainSubstrateType.REMOTE_VAULT and chain_id == 0:
        chain_id = 1
    return CrosschainSubstrate(kind, ChainId(chain_id), draw(nonzero_addresses))


@given(substrate=crosschain_substrates())
def test_crosschain_substrate_matches_solidity_layout_and_decodes_back(substrate):
    # CrosschainSubstrateLib: type<<248 | chainId<<160 | address.
    expected = (
        bytes([substrate.substrate_type])
        + substrate.chain_id.to_bytes(11, "big")
        + bytes.fromhex(substrate.substrate_address[2:])
    )

    raw = CrosschainSubstrateLib.substrate_to_bytes32(substrate)

    assert raw == expected
    assert CrosschainSubstrateLib.bytes32_to_substrate(raw) == substrate
    info = decode_substrate(raw, CROSSCHAIN)
    assert not info.is_error
    assert info.address == substrate.substrate_address.lower()
    assert info.type_label == substrate.substrate_type.name
    if substrate.substrate_type is CrosschainSubstrateType.REMOTE_VAULT:
        assert info.extra == {"chain_id": str(substrate.chain_id)}


@given(type_byte=st.sampled_from([1, 2]), chain_id=chain_slots, address=addresses)
def test_crosschain_decoder_flags_exactly_the_grants_no_fuse_can_match(
    type_byte, chain_id, address
):
    raw = bytes([type_byte]) + chain_id.to_bytes(11, "big") + bytes.fromhex(address[2:])
    canonical = (chain_id == 0) if type_byte == 1 else (chain_id != 0)

    info = decode_substrate(raw, CROSSCHAIN)

    assert info.is_error is not canonical
    if canonical:
        assert info.address == address.lower()
    else:
        assert info.address is None
        assert info.raw_hex == "0x" + raw.hex()
        assert info.extra == {"chain_id": str(chain_id)}


def _euler_word(vault, collateral_byte, borrow_byte, sub_account) -> bytes:
    """`EulerFuseLib.substrateToBytes32` built by hand: vault<<96 |
    isCollateral<<88 | canBorrow<<80 | subAccounts<<72, i.e. these bytes from
    the top. The SDK's codec would round-trip a layout bug it shares."""
    return _euler_pool_word(
        vault, collateral_byte, borrow_byte, sub_account, 0, bytes(8)
    )


def _euler_pool_word(
    pool, collateral_byte, borrow_byte, sub_account, kind_byte, padding
) -> bytes:
    """`EulerFuseLib.swapPoolSubstrateToBytes32` built by hand, with the bytes
    the contracts ignore drawn too: pool<<96, the flag bytes (bits 95-80),
    subAccount<<72, the kind byte (bits 71-64, bit 64 the pool flag), then
    8 bytes of padding."""
    return (
        bytes.fromhex(pool[2:])
        + bytes([collateral_byte, borrow_byte, sub_account, kind_byte])
        + padding
    )


@given(
    vault=addresses,
    is_collateral=st.booleans(),
    can_borrow=st.booleans(),
    sub_account=st.integers(min_value=0, max_value=0xFF),
)
@example(
    vault=to_checksum_address("0x" + "12" * 20),
    is_collateral=True,
    can_borrow=False,
    sub_account=0,
)
def test_euler_substrate_matches_solidity_layout_and_decodes_back(
    vault, is_collateral, can_borrow, sub_account
):
    expected = _euler_word(vault, is_collateral, can_borrow, sub_account)

    raw = euler_substrate(
        euler_vault=vault,
        is_collateral=is_collateral,
        can_borrow=can_borrow,
        sub_account=sub_account,
    )

    assert raw == expected
    info = decode_substrate(raw, IporFusionMarkets.EULER_V2)
    assert info.address == vault.lower()
    assert info.extra["is_collateral"] == str(is_collateral)
    assert info.extra["can_borrow"] == str(can_borrow)
    assert info.extra["sub_account"] == f"0x{sub_account:02x}"


@given(
    euler_vault=addresses,
    collateral_byte=st.integers(min_value=0, max_value=0xFF),
    borrow_byte=st.integers(min_value=0, max_value=0xFF),
    sub_account_id=st.integers(min_value=0, max_value=0xFF),
    plasma_vault=addresses,
)
def test_euler_v2_substrate_decodes_the_solidity_layout(
    euler_vault, collateral_byte, borrow_byte, sub_account_id, plasma_vault
):
    raw = _euler_word(euler_vault, collateral_byte, borrow_byte, sub_account_id)

    substrate = EulerV2Substrate.from_bytes(raw)

    # EulerFuseLib.bytes32ToSubstrate reads each flag as `byte & 0x01 == 1`.
    assert substrate == EulerV2Substrate(
        euler_vault=euler_vault,
        is_collateral=collateral_byte & 1 == 1,
        can_borrow=borrow_byte & 1 == 1,
        sub_account_id=EulerSubAccountId(sub_account_id),
    )
    # EulerFuseLib.generateSubAccountAddress: the id XORed into the last byte.
    account = substrate.sub_account(plasma_vault)
    vault_bytes = bytes.fromhex(plasma_vault[2:])
    assert is_checksum_address(account)
    assert bytes.fromhex(account[2:]) == vault_bytes[:19] + bytes(
        [vault_bytes[19] ^ sub_account_id]
    )


@given(
    euler_vault=addresses,
    is_collateral=st.booleans(),
    can_borrow=st.booleans(),
    sub_account_id=st.integers(min_value=0, max_value=0xFF),
)
def test_euler_v2_substrate_round_trips_through_its_bytes(
    euler_vault, is_collateral, can_borrow, sub_account_id
):
    substrate = EulerV2Substrate(
        euler_vault=euler_vault,
        is_collateral=is_collateral,
        can_borrow=can_borrow,
        sub_account_id=EulerSubAccountId(sub_account_id),
    )

    assert substrate.to_bytes() == _euler_word(
        euler_vault, is_collateral, can_borrow, sub_account_id
    )
    assert EulerV2Substrate.from_bytes(substrate.to_bytes()) == substrate


@given(
    address=addresses,
    collateral_byte=st.integers(min_value=0, max_value=0xFF),
    borrow_byte=st.integers(min_value=0, max_value=0xFF),
    sub_account_id=st.integers(min_value=0, max_value=0xFF),
    kind_byte=st.integers(min_value=0, max_value=0xFF),
    padding=st.binary(min_size=8, max_size=8),
)
@example(
    address=to_checksum_address("0x" + "12" * 20),
    collateral_byte=0,
    borrow_byte=0,
    sub_account_id=0,
    kind_byte=0xFE,
    padding=bytes(8),
)
def test_euler_v2_substrate_kind_is_bit_64_alone(
    address, collateral_byte, borrow_byte, sub_account_id, kind_byte, padding
):
    raw = _euler_pool_word(
        address, collateral_byte, borrow_byte, sub_account_id, kind_byte, padding
    )

    substrate = decode_euler_v2_substrate(raw)

    # EulerFuseLib.isSwapPoolSubstrate: `uint8(word >> 64) & 0x01 == 1`.
    if kind_byte & 1:
        assert substrate == EulerV2SwapPoolSubstrate(
            pool=address, sub_account_id=EulerSubAccountId(sub_account_id)
        )
        with pytest.raises(ValueError, match="not an Euler vault entry"):
            EulerV2Substrate.from_bytes(raw)
    else:
        assert substrate == EulerV2Substrate(
            euler_vault=address,
            is_collateral=collateral_byte & 1 == 1,
            can_borrow=borrow_byte & 1 == 1,
            sub_account_id=EulerSubAccountId(sub_account_id),
        )
        with pytest.raises(ValueError, match="not a pool entry"):
            EulerV2SwapPoolSubstrate.from_bytes(raw)


@given(
    pool=addresses,
    sub_account_id=st.integers(min_value=0, max_value=0xFF),
    plasma_vault=addresses,
)
def test_euler_v2_swap_pool_substrate_round_trips_through_its_bytes(
    pool, sub_account_id, plasma_vault
):
    substrate = EulerV2SwapPoolSubstrate(
        pool=pool, sub_account_id=EulerSubAccountId(sub_account_id)
    )

    assert substrate.to_bytes() == _euler_pool_word(
        pool, 0, 0, sub_account_id, 1, bytes(8)
    )
    assert EulerV2SwapPoolSubstrate.from_bytes(substrate.to_bytes()) == substrate
    account = substrate.sub_account(plasma_vault)
    vault_bytes = bytes.fromhex(plasma_vault[2:])
    assert bytes.fromhex(account[2:]) == vault_bytes[:19] + bytes(
        [vault_bytes[19] ^ sub_account_id]
    )


@given(pool=nonzero_addresses, sub_account=st.integers(min_value=0, max_value=0xFF))
def test_euler_swap_pool_substrate_matches_solidity_layout_and_decodes_back(
    pool, sub_account
):
    raw = euler_swap_pool_substrate(pool=pool, sub_account=sub_account)

    assert raw == _euler_pool_word(pool, 0, 0, sub_account, 1, bytes(8))
    assert decode_euler_v2_substrate(raw) == EulerV2SwapPoolSubstrate(
        pool=pool, sub_account_id=EulerSubAccountId(sub_account)
    )
    info = decode_substrate(raw, IporFusionMarkets.EULER_V2)
    assert info.type_label == "EULER_SWAP_POOL"
    assert info.address == pool.lower()
    assert info.extra == {"sub_account": f"0x{sub_account:02x}"}


@pytest.mark.parametrize(
    "decode",
    [
        EulerV2Substrate.from_bytes,
        EulerV2SwapPoolSubstrate.from_bytes,
        decode_euler_v2_substrate,
    ],
)
@given(raw=st.binary(max_size=64).filter(lambda raw: len(raw) != 32))
def test_euler_v2_substrate_rejects_any_length_but_32(decode, raw):
    with pytest.raises(ValueError, match="32 bytes"):
        decode(raw)


@pytest.mark.parametrize("market_id", MARKETS)
@given(word=st.binary(min_size=32, max_size=32))
def test_decode_substrate_never_raises_on_any_word(market_id, word):
    decode_substrate(word, market_id)


@given(
    raw=st.binary(max_size=40),
    market_id=st.one_of(
        st.none(),
        st.sampled_from(MARKETS),
        st.integers(min_value=0, max_value=UINT256_MAX).map(MarketId),
    ),
)
def test_decode_substrate_reads_hex_text_like_bytes(raw, market_id):
    info = decode_substrate(raw, market_id)

    assert info.is_error or len(raw) == 32
    for text in (raw.hex(), "0x" + raw.hex(), "0x" + raw.hex().upper()):
        assert decode_substrate(text, market_id) == info


@given(text=st.text(max_size=80))
def test_decode_substrate_flags_text_that_is_not_a_word(text):
    try:
        is_word = len(bytes.fromhex(text.removeprefix("0x"))) == 32
    except ValueError:
        is_word = False
    if not is_word:
        assert decode_substrate(text, IporFusionMarkets.AAVE_V3).is_error


# ── Morpho Blue share math ───────────────────────────────────────────────────

uint128 = st.integers(min_value=0, max_value=UINT128_MAX)


@given(shares=uint128, total_assets=uint128, total_shares=uint128)
@example(shares=1_000_000, total_assets=0, total_shares=0)  # exact: 1
@example(shares=3_000_000, total_assets=1, total_shares=0)  # exact: 6
@example(shares=1, total_assets=0, total_shares=0)  # nonintegral
@example(shares=UINT128_MAX, total_assets=UINT128_MAX, total_shares=0)
@example(shares=UINT128_MAX, total_assets=UINT128_MAX, total_shares=UINT128_MAX)
@example(shares=0, total_assets=UINT128_MAX, total_shares=0)
def test_morpho_to_assets_rounds_like_exact_division(
    shares, total_assets, total_shares
):
    # morpho-org/morpho-blue 55d2d99304fb3fb930c688462ae2ccabb1d533ad:
    # src/libraries/SharesMathLib.sol, toAssetsDown / toAssetsUp.
    exact = Fraction(shares * (total_assets + 1), total_shares + 1_000_000)

    assert to_assets_down(shares, total_assets, total_shares) == math.floor(exact)
    assert to_assets_up(shares, total_assets, total_shares) == math.ceil(exact)


@pytest.mark.parametrize(
    "shares,assets,supply,down,up",
    [
        (1_000_000, 0, 0, 1, 1),
        (1, 0, 0, 0, 1),
        (1_000_001, 2, 1, 3, 3),
        (1_000_000, 2, 1, 2, 3),
    ],
)
def test_morpho_offsets_match_pinned_contract(
    shares: int, assets: int, supply: int, down: int, up: int
) -> None:
    assert to_assets_down(shares, assets, supply) == down
    assert to_assets_up(shares, assets, supply) == up
