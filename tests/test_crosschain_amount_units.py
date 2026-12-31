"""Units of the asset amounts in a command, per transport.

Property: for any decimals, the quantity of tokens the dispatcher moves for the
command ``CcipLane`` encodes is the quantity the caller stated, or the SDK
refuses. Nothing is rounded: the contract takes exact multiples only.

The contract side is computed here from the Solidity formulas
(``CcipCrosschainExecutor``: ``rate = 10 ** (local - shared)``,
``CcipDecimalsLib.toSDExact``; ``CcipCrosschainDispatcher``: ``_toLD`` with its
own rate), not from the SDK.
"""

from fractions import Fraction
from unittest.mock import MagicMock

import pytest
from eth_abi import decode
from eth_utils import to_checksum_address
from hypothesis import example, given, settings
from hypothesis import strategies as st

from ipor_fusion.crosschain import CcipLane, Command, LaneFuses
from ipor_fusion.crosschain.ccip import (
    CcipCrosschainDispatcher,
    CcipCrosschainExecutor,
    CcipRouteConfig,
)
from ipor_fusion.crosschain.fuses import (
    StargateCrosschainCommandFuse,
)

EXECUTOR = to_checksum_address("0x1d5c9d44f8d556ec7f557ae992401cc770937e6e")
VAULT = to_checksum_address("0x7411cb6ca68dfedf5a8d09146ee277b11ddfb578")
OTHER = to_checksum_address("0x0Aa75BfD30Ae2d4061FF8261453b933Ab5959991")
FUSES = LaneFuses(supply=EXECUTOR, command=VAULT, claim=OTHER)
ENTER_TYPE = (
    "(uint8,address,uint256,(uint64,address,address,uint96,uint96,uint256,bool),"
    "address[],bool,bool,(bytes32,uint64,uint64,uint8,uint64,bytes),"
    "uint256,address,uint256)"
)
ACTIONS = {
    "deposit": (["address", "uint256", "uint256"], 1),
    "redeem": (["address", "uint256", "uint256"], 2),
    "redeem_from_request": (
        ["address", "address", "uint256", "uint256", "address"],
        3,
    ),
}


def _lane(rate: int) -> CcipLane:
    ctx = MagicMock()
    ctx.chain_id = 8453
    return CcipLane(
        hub_ctx=ctx,
        spoke_ctx=ctx,
        executor=CcipCrosschainExecutor(EXECUTOR),
        dispatcher=CcipCrosschainDispatcher(EXECUTOR),
        fuses=FUSES,
        route=CcipRouteConfig(
            chain_selector=1,
            peer=EXECUTOR,
            fee_token=OTHER,
            message_gas_limit=1,
            token_gas_limit=1,
            max_fee=1,
            enabled=True,
        ),
        decimal_conversion_rate=rate,
    )


def _build(action: str, amount: int, local: bool) -> Command:
    name = f"{action}_ld" if local else action
    args = {
        "deposit": (VAULT, amount),
        "redeem": (VAULT, 5, amount),
        "redeem_from_request": (OTHER, VAULT, 5, amount, OTHER),
    }[action]
    return getattr(Command, name)(*args)


def _encoded_amount(lane: CcipLane, action: str, command: Command) -> int:
    data = lane.send_command(command).data
    (enter,) = decode([ENTER_TYPE], data[4:])
    types, index = ACTIONS[action]
    return decode(types, enter[7][5])[index]


def _moved_on_spoke(amount: int, hub: int, spoke: int, shared: int) -> Fraction | None:
    """Tokens the dispatcher moves for ``amount`` as the fuse received it;
    ``None`` where the executor reverts ``AmountHasDust``."""
    hub_rate = 10 ** (hub - shared)
    if amount % hub_rate:
        return None
    spoke_amount = (amount // hub_rate) * 10 ** (spoke - shared)
    return Fraction(spoke_amount, 10**spoke)


@st.composite
def _lanes(draw):
    """Decimals a deployment accepts: ``shared <= local`` and a gap of at most
    18 on each chain."""
    hub = draw(st.integers(0, 36))
    spoke = draw(st.integers(max(0, hub - 18), min(36, hub + 18)))
    shared = draw(st.integers(max(0, hub - 18, spoke - 18), min(hub, spoke)))
    return hub, spoke, shared


@st.composite
def _cases(draw):
    hub, spoke, shared = draw(_lanes())
    rate = 10 ** (hub - shared)
    units = draw(st.sampled_from((0, 1, 10**6)) | st.integers(0, 2**128))
    amount = draw(st.sampled_from((units, units * rate, units * rate + 1)))
    return hub, spoke, shared, amount


@settings(max_examples=500, derandomize=True)
@given(_cases(), st.sampled_from(sorted(ACTIONS)), st.booleans())
@example((6, 6, 6, 10**6), "deposit", False)
@example((8, 6, 6, 10**8), "deposit", False)
@example((8, 6, 6, 10**8), "deposit", True)
@example((6, 18, 6, 10**6), "redeem", True)
@example((18, 6, 6, 10**18), "redeem_from_request", True)
@example((18, 6, 6, 10**18 + 1), "deposit", True)
def test_ccip_moves_the_stated_quantity_or_the_sdk_refuses(case, action, local):
    hub, spoke, shared, amount = case
    lane = _lane(10 ** (hub - shared))
    # What the caller may have meant: ``_ld`` states local units; without it
    # the number can be read as shared (the Stargate unit) or as local.
    readings = {Fraction(amount, 10**hub)}
    if not local:
        readings.add(Fraction(amount, 10**shared))
    command = _build(action, amount, local)
    expressible = (
        len(readings) == 1 and _moved_on_spoke(amount, hub, spoke, shared) is not None
    )

    if not expressible:
        with pytest.raises(ValueError, match="rate"):
            lane.send_command(command)
        return
    sent = _encoded_amount(lane, action, command)
    assert sent == amount  # never rescaled
    assert {_moved_on_spoke(sent, hub, spoke, shared)} == readings


@pytest.mark.parametrize("action", sorted(ACTIONS))
def test_stargate_refuses_a_local_amount(action):
    fuse = StargateCrosschainCommandFuse(EXECUTOR)
    with pytest.raises(ValueError, match="shared decimals"):
        fuse.send_command(
            executor=EXECUTOR, chain_id=8453, command=_build(action, 5, True)
        )


def test_a_zero_floor_has_no_unit():
    fuse = StargateCrosschainCommandFuse(EXECUTOR)
    fuse.send_command(
        executor=EXECUTOR, chain_id=8453, command=Command.redeem_ld(VAULT, 5, 0)
    )
    _lane(100).send_command(Command.redeem(VAULT, 5))
    _lane(100).send_command(Command.request_shares(OTHER, VAULT, 5, 7))


def test_asset_amount_reads_the_asset_word_only():
    assert Command.deposit(VAULT, 7, 3).asset_amount == 7
    assert Command.redeem(VAULT, 3, 7).asset_amount == 7
    assert Command.redeem_from_request(OTHER, VAULT, 3, 7, OTHER).asset_amount == 7
    assert Command.request_shares(OTHER, VAULT, 3, 7).asset_amount is None
