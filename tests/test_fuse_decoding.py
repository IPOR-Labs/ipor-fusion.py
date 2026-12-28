"""Decoding execute calldata and fuse actions back into calls."""

import subprocess
import sys
import tracemalloc

import pytest
from eth_abi import encode
from eth_utils import function_signature_to_4byte_selector
from web3 import Web3

from ipor_fusion import (
    AaveV3BorrowFuse,
    AaveV3SupplyFuse,
    CompoundV3SupplyFuse,
    DecodedFuseAction,
    ERC4626SupplyFuse,
    ERC4626SupplyFuseAbi,
    Fuse,
    FuseAction,
    MorphoSupplyFuse,
    PlasmaVault,
    RamsesClaimFuse,
    RewardsManager,
    StakeFuse,
    UniswapV3SwapFuse,
    decode_execute_calldata,
    decode_fuse_action,
    fuse_classes_for,
)
from ipor_fusion.fuses.fluid_instadapp import FluidInstadappStakingFuse
from ipor_fusion.hyperlend import (
    HyperlendBorrowFuse,
    HyperlendCollateralFuse,
    HyperlendRepayWithATokensFuse,
    HyperlendSupplyFuse,
)
from ipor_fusion.types import (
    Amount,
    FuseAddress,
    PlasmaVaultAddress,
    parse_morpho_market_id,
)

ASSET = Web3.to_checksum_address("0x" + "aa" * 20)
VAULT = PlasmaVault(PlasmaVaultAddress(Web3.to_checksum_address("0x" + "11" * 20)))
AAVE = AaveV3SupplyFuse(FuseAddress(Web3.to_checksum_address("0x" + "22" * 20)))
MORPHO = MorphoSupplyFuse(FuseAddress(Web3.to_checksum_address("0x" + "33" * 20)))
MARKET = parse_morpho_market_id("ab" * 32)


def test_execute_calldata_round_trips_its_actions():
    actions = [
        AAVE.supply(asset=ASSET, amount=Amount(5)),
        MORPHO.supply(market_id=MARKET, amount=Amount(7)),
    ]
    assert decode_execute_calldata(VAULT.execute(actions).calldata) == actions
    claims = RewardsManager(ASSET).claim_rewards(actions).calldata
    assert decode_execute_calldata(claims) == actions


def test_other_calldata_is_rejected():
    with pytest.raises(ValueError, match="not execute or claimRewards"):
        decode_execute_calldata(VAULT.total_assets().calldata)
    with pytest.raises(ValueError, match="does not decode"):
        decode_execute_calldata(VAULT.execute([]).calldata[:4] + b"\x01")


def test_claim_rewards_batch_is_supported() -> None:
    actions = [AAVE.supply(asset=ASSET, amount=Amount(5))]
    try:
        decoded = decode_execute_calldata(
            RewardsManager(ASSET).claim_rewards(actions).calldata
        )
    except ValueError as exc:
        decoded = str(exc)
    assert decoded == actions


HUGE_LENGTH = (0x7FFFFFFFFFFFFFE1).to_bytes(32, "big")


def test_an_overflowing_length_is_a_value_error():
    # A bytes length past the index range made eth_abi raise OverflowError,
    # which escaped the documented ValueError.
    calldata = VAULT.execute([FuseAction(AAVE.address, b"")]).calldata
    corrupted = calldata[: 4 + 5 * 32] + HUGE_LENGTH + calldata[4 + 6 * 32 :]
    with pytest.raises(ValueError, match="does not decode"):
        decode_execute_calldata(corrupted)

    signature = "enter((uint256,uint256,bytes))"
    args = encode(["(uint256,uint256,bytes)"], [(1, 1, b"")])
    action = FuseAction(
        AAVE.address,
        function_signature_to_4byte_selector(signature)
        + args[: 4 * 32]
        + HUGE_LENGTH
        + args[5 * 32 :],
    )
    with pytest.raises(ValueError, match="arguments do not decode"):
        decode_fuse_action(action, UniswapV3SwapFuse)


def test_an_action_decodes_as_its_class():
    decoded = decode_fuse_action(
        AAVE.supply(asset=ASSET, amount=Amount(5), e_mode=1), AaveV3SupplyFuse
    )
    assert decoded == DecodedFuseAction(
        fuse=AAVE.address,
        fuse_class=AaveV3SupplyFuse,
        signature="enter((address,uint256,uint256))",
        args=((ASSET.lower(), 5, 1),),
    )
    assert decoded.function == "enter"
    assert decoded.label == "AaveV3SupplyFuse.enter"


def test_inherited_signatures_decode_on_the_subclass():
    assert FluidInstadappStakingFuse.signatures() == StakeFuse.signatures()
    stake = FluidInstadappStakingFuse(
        FuseAddress(Web3.to_checksum_address("0x" + "44" * 20)), ASSET
    ).stake()
    assert decode_fuse_action(stake, FluidInstadappStakingFuse).function == "enter"


def test_a_selector_the_class_does_not_encode_is_rejected():
    with pytest.raises(ValueError, match="MorphoSupplyFuse encodes no function"):
        decode_fuse_action(AAVE.supply(asset=ASSET, amount=Amount(5)), MorphoSupplyFuse)
    truncated = FuseAction(
        AAVE.address, AAVE.withdraw(asset=ASSET, amount=Amount(1)).data[:8]
    )
    with pytest.raises(ValueError, match="arguments do not decode"):
        decode_fuse_action(truncated, AaveV3SupplyFuse)


def test_a_shared_shape_names_every_candidate():
    action = ERC4626SupplyFuse(
        FuseAddress(ASSET), abi=ERC4626SupplyFuseAbi.LEGACY
    ).supply(vault_address=ASSET, amount=Amount(1))
    candidates = fuse_classes_for(action)
    assert {AaveV3BorrowFuse, CompoundV3SupplyFuse, ERC4626SupplyFuse} <= set(
        candidates
    )
    assert AaveV3SupplyFuse not in candidates


_HYPERLEND = FuseAddress(Web3.to_checksum_address("0x" + "55" * 20))


@pytest.mark.parametrize(
    ("fuse_class", "build", "signature", "args"),
    [
        (
            HyperlendSupplyFuse,
            lambda f: f.supply(asset=ASSET, amount=Amount(5)),
            "enter((address,uint256))",
            ((ASSET.lower(), 5),),
        ),
        (
            HyperlendSupplyFuse,
            lambda f: f.withdraw(asset=ASSET, amount=Amount(6)),
            "exit((address,uint256))",
            ((ASSET.lower(), 6),),
        ),
        (
            HyperlendBorrowFuse,
            lambda f: f.borrow(asset=ASSET, amount=Amount(7)),
            "enter((address,uint256))",
            ((ASSET.lower(), 7),),
        ),
        (
            HyperlendBorrowFuse,
            lambda f: f.repay(asset=ASSET, amount=Amount(8)),
            "exit((address,uint256))",
            ((ASSET.lower(), 8),),
        ),
        (
            HyperlendCollateralFuse,
            lambda f: f.enable_collateral(asset=ASSET),
            "enter(address)",
            (ASSET.lower(),),
        ),
        (
            HyperlendCollateralFuse,
            lambda f: f.disable_collateral(asset=ASSET),
            "exit(address)",
            (ASSET.lower(),),
        ),
        (
            HyperlendRepayWithATokensFuse,
            lambda f: f.repay_with_atokens(
                asset=ASSET, amount=Amount(9), min_amount=Amount(3)
            ),
            "enter((address,uint256,uint256))",
            ((ASSET.lower(), 9, 3),),
        ),
    ],
    ids=[
        "supply",
        "withdraw",
        "borrow",
        "repay",
        "enable_collateral",
        "disable_collateral",
        "repay_with_atokens",
    ],
)
def test_every_hyperlend_action_decodes_as_its_class(
    fuse_class, build, signature, args
):
    """Supply/Borrow share both signatures, so each action is decoded with its
    own class; all seven encoder actions are covered."""
    action = build(fuse_class(_HYPERLEND))
    assert decode_fuse_action(action, fuse_class) == DecodedFuseAction(
        fuse=_HYPERLEND,
        fuse_class=fuse_class,
        signature=signature,
        args=args,
    )


def test_hyperlend_shared_shapes_name_every_candidate():
    supply = HyperlendSupplyFuse(_HYPERLEND).supply(asset=ASSET, amount=Amount(1))
    withdraw = HyperlendSupplyFuse(_HYPERLEND).withdraw(asset=ASSET, amount=Amount(1))
    borrow_enter = HyperlendBorrowFuse(_HYPERLEND).borrow(asset=ASSET, amount=Amount(1))
    repay = HyperlendBorrowFuse(_HYPERLEND).repay(asset=ASSET, amount=Amount(1))
    # enter((address,uint256)): supply and borrow cannot be told apart by shape.
    assert {HyperlendSupplyFuse, HyperlendBorrowFuse} <= set(fuse_classes_for(supply))
    assert fuse_classes_for(supply) == fuse_classes_for(borrow_enter)
    # exit((address,uint256)): withdraw and repay likewise.
    assert {HyperlendSupplyFuse, HyperlendBorrowFuse} <= set(fuse_classes_for(withdraw))
    assert fuse_classes_for(withdraw) == fuse_classes_for(repay)
    # enter((address,uint256,uint256)) is also Aave V3 supply(asset, amount,
    # e_mode): a Hyperlend repay-with-aTokens action must name both.
    atokens = HyperlendRepayWithATokensFuse(_HYPERLEND).repay_with_atokens(
        asset=ASSET, amount=Amount(1), min_amount=Amount(1)
    )
    assert fuse_classes_for(atokens) == fuse_classes_for(
        AAVE.supply(asset=ASSET, amount=Amount(1), e_mode=1)
    )
    assert {AaveV3SupplyFuse, HyperlendRepayWithATokensFuse} <= set(
        fuse_classes_for(atokens)
    )


def test_hyperlend_classes_are_loaded_by_importing_the_sdk():
    """`import ipor_fusion` alone registers them, so candidates never omit them."""
    probe = (
        "import ipor_fusion, sys\n"
        "assert 'ipor_fusion.hyperlend' not in sys.modules\n"
        "a = ipor_fusion.AaveV3SupplyFuse('0x' + '22' * 20)\n"
        "act = a.supply(asset='0x' + 'aa' * 20, amount=1, e_mode=1)\n"
        "names = {c.__name__ for c in ipor_fusion.fuse_classes_for(act)}\n"
        "assert 'HyperlendRepayWithATokensFuse' in names, names\n"
    )
    # A fresh interpreter: this process has already imported the package.
    # S603: the command is the running interpreter and a constant script.
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", probe], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr


def test_an_undeclared_signature_trips_the_suite_check():
    class Undeclared(Fuse):
        def go(self) -> FuseAction:
            return self._action_raw("go(uint256)", [1])

    with pytest.raises(AssertionError, match="missing from its SIGNATURES"):
        Undeclared(FuseAddress(ASSET)).go()


# ── Offsets that share one payload ────────────────────────────────────


def _words(*values: int) -> bytes:
    return b"".join(value.to_bytes(32, "big") for value in values)


def _shared(items: int, tail: bytes) -> bytes:
    """An array of ``items`` offsets that all point at one ``tail``."""
    return _words(items) + _words(32 * items) * items + tail


def _batch_sharing_one_action(actions: int, payload: int) -> bytes:
    action = _words(0x22, 64, payload) + bytes(payload)
    selector = function_signature_to_4byte_selector("execute((address,bytes)[])")
    return selector + _words(32) + _shared(actions, action)


def test_a_batch_sharing_one_payload_is_refused_before_it_fills_memory():
    calldata = _batch_sharing_one_action(actions=2048, payload=1 << 16)
    assert len(calldata) < 1 << 18

    tracemalloc.start()
    try:
        with pytest.raises(ValueError, match="share payloads"):
            decode_execute_calldata(calldata)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 1 << 25


def test_a_few_actions_may_share_one_payload():
    calldata = _batch_sharing_one_action(actions=8, payload=1 << 10)

    [first, *others] = decode_execute_calldata(calldata)

    assert first.data == bytes(1 << 10)
    assert others == [first] * 7


def test_an_action_sharing_one_list_is_refused():
    signature = "claim(uint256[],address[][])"
    lists = _shared(1024, _words(1024) + _words(1) * 1024)
    empty = _words(0)
    calldata = (
        function_signature_to_4byte_selector(signature)
        + _words(64, 64 + len(empty))
        + empty
        + lists
    )
    action = FuseAction(AAVE.address, calldata)
    assert len(calldata) < 1 << 17

    with pytest.raises(ValueError, match="share payloads"):
        decode_fuse_action(action, RamsesClaimFuse)


@pytest.mark.parametrize(
    ("actions", "payload"),
    [(1, 3 << 20), (1, 17 << 20), (30_000, 0), (30_000, 100), (300, 10_000)],
)
def test_a_large_batch_without_shared_payloads_decodes(actions: int, payload: int):
    batch = [
        FuseAction(AAVE.address, index.to_bytes(4, "big") + bytes(payload))
        for index in range(actions)
    ]
    calldata = VAULT.execute(batch).calldata
    assert len(calldata) > 1 << 20

    assert decode_execute_calldata(calldata) == batch
