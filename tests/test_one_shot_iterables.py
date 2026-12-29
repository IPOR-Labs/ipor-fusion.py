"""An encoder reads each list argument once: a generator is spent after the first
pass, so a second one would encode a shorter list, or none, without an error."""

from collections.abc import Callable, Iterable

import pytest

from ipor_fusion import ContextManager, PlasmaVault
from ipor_fusion.core.contract import Call
from ipor_fusion.core.fuse_action import FuseAction
from ipor_fusion.crosschain import (
    CcipCrosschainCommandFuse,
    CcipSendParams,
    StargateCrosschainCommandFuse,
)

TARGET = "0x1111111111111111111111111111111111111111"
FIRST = "0x2222222222222222222222222222222222222222"
SECOND = "0x3333333333333333333333333333333333333333"
WORDS = [b"\x01" * 32, b"\x02" * 32]
CALLS = [(FIRST, b"\x01"), (SECOND, b"\x02")]

VAULT = PlasmaVault(TARGET)
CCIP = CcipCrosschainCommandFuse(TARGET)
STARGATE = StargateCrosschainCommandFuse(TARGET)
LANE = {"executor": TARGET, "chain_id": 8453}
SEND = CcipSendParams(max_fee=1, gas_limit=1)

ENCODERS: dict[str, tuple[Callable[..., Call | FuseAction], list]] = {
    "market-limits": (VAULT.setup_markets_limits, [(1, 10**17), (2, 10**18)]),
    "role-delays": (VAULT.set_minimal_execution_delays_for_roles, [(1, 60), (2, 90)]),
    "pre-hook-substrates": (
        lambda words: VAULT.set_pre_hook_implementations(
            [b"\x01" * 4], [FIRST], [words]
        ),
        WORDS,
    ),
    "context-calls": (ContextManager(TARGET).run_with_context, CALLS),
    "CCIP-dispatcher-vaults": (
        lambda vaults: CCIP.create_dispatcher(**LANE, plasma_vaults=vaults, send=SEND),
        [FIRST, SECOND],
    ),
    "CCIP-allowed-vaults": (
        lambda vaults: CCIP.update_vaults(**LANE, plasma_vaults=vaults, send=SEND),
        [FIRST, SECOND],
    ),
    "Stargate-dispatcher-vaults": (
        lambda vaults: STARGATE.create_dispatcher(**LANE, plasma_vaults=vaults),
        [FIRST, SECOND],
    ),
    "Stargate-allowed-vaults": (
        lambda vaults: STARGATE.update_vaults(**LANE, plasma_vaults=vaults),
        [FIRST, SECOND],
    ),
}


@pytest.mark.parametrize("name", ENCODERS)
def test_a_generator_encodes_every_item(name):
    encode, items = ENCODERS[name]

    def one_shot() -> Iterable[object]:
        yield from items

    assert encode(one_shot()).data == encode(items).data
    assert encode(items).data != encode([]).data
