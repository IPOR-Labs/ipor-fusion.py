"""`read_pending_requests_info` against a deployed WithdrawManager on Arbitrum.

The SDK reads mined state, so a first simulation files the requests and its
`requestInfo` answers are replayed to the SDK; a second one sends the release
with exactly what the SDK returned.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from _multicall import multicall_aware
from _simulate import assert_all_success
from addresses import ARBITRUM_USDC
from eth_abi import encode
from web3 import Web3
from web3.exceptions import ContractLogicError

from ipor_fusion import (
    ERC20,
    AccessManager,
    PlasmaVault,
    Roles,
    VaultSimulator,
    Web3Context,
    WithdrawManager,
)
from ipor_fusion.core import WithdrawRequestInfo
from ipor_fusion.types import ChainId, Period

VAULT = Web3.to_checksum_address("0x272Cb09e2d6237304E4D2BcB9DEf40032aA0ebB1")
ALPHA = Web3.to_checksum_address("0xB2Fc9e5c92577bE694E7EBbE76Eeb5977bec4D9A")
EARLIER = Web3.to_checksum_address("0x1714400FF23dB4aF24F9fd64e7039e6597f18C2b")
LAST_SECOND = Web3.to_checksum_address("0x" + "5e" * 20)
PINNED_BLOCK = 315570373
DEPOSIT = 400_000000


def test_simulate_release_with_pending_requests_info(web3_arb):
    ctx = Web3Context(web3=web3_arb, chain_id=ChainId(42161)).at_block(PINNED_BLOCK)
    vault = PlasmaVault(VAULT)
    access = AccessManager(vault.get_access_manager_address().call(ctx))
    manager = WithdrawManager(vault.read_withdraw_manager_address(ctx))
    usdc = ERC20(ARBITRUM_USDC)
    owner = access.read_owner(ctx)
    shares = vault.convert_to_shares(DEPOSIT).call(ctx)

    def filed() -> VaultSimulator:
        """One request an hour old and one of the latest block."""
        sim = VaultSimulator(
            web3=web3_arb, vault=VAULT, alpha=ALPHA, block=hex(PINNED_BLOCK)
        )
        for call, sender in (
            (access.grant_role(Roles.ALPHA_ROLE, ALPHA, 0), owner),
            (access.grant_role(Roles.WHITELIST_ROLE, EARLIER, 0), owner),
            (usdc.approve(VAULT, 2 * DEPOSIT), EARLIER),
            (vault.deposit(DEPOSIT, EARLIER), EARLIER),
            (vault.deposit(DEPOSIT, LAST_SECOND), EARLIER),
            (manager.request_shares(shares), EARLIER),
        ):
            sim.add_call(call=call, from_=sender)
        sim.next_block(time_shift_seconds=Period.HOUR)
        sim.add_call(call=manager.request_shares(shares), from_=LAST_SECOND)
        return sim

    first = filed()
    observed = {
        account: first.observe(manager.request_info(account))
        for account in (EARLIER, LAST_SECOND)
    }
    assert_all_success(first.run())
    infos = {account: seen.value for account, seen in observed.items()}
    fresh = infos[LAST_SECOND]
    head = fresh.end_withdraw_window_timestamp - fresh.withdraw_window_in_seconds

    pending = manager.read_pending_requests_info(_replay(head, infos))

    second = filed()
    second.next_block(time_shift_seconds=1)
    second.add_call(
        call=manager.release_funds(timestamp=pending.timestamp, shares=pending.shares),
        from_=ALPHA,
    )
    after = {
        account: second.observe(manager.request_info(account))
        for account in (EARLIER, LAST_SECOND)
    }
    reserved = second.observe(manager.get_shares_to_release())
    assert_all_success(second.run())

    releasable = [seen.value for seen in after.values() if seen.value.can_withdraw]
    assert after[EARLIER].value.can_withdraw
    assert not after[LAST_SECOND].value.can_withdraw
    assert reserved.value == sum(info.shares for info in releasable)


def _replay(head: int, infos: dict[str, WithdrawRequestInfo]) -> MagicMock:
    """A context that serves the simulated requests at block timestamp ``head``."""

    def answer(_to: str, data: bytes) -> bytes:
        if len(data) == 4:  # vaultKeepsRequestCaps(): this manager predates it
            raise ContractLogicError("execution reverted")
        info = infos[Web3.to_checksum_address(data[-20:])]
        return encode(
            ["uint256", "uint256", "bool", "uint256"],
            [
                info.shares,
                info.end_withdraw_window_timestamp,
                info.can_withdraw,
                info.withdraw_window_in_seconds,
            ],
        )

    ctx = MagicMock()
    ctx.get_block.return_value = {"timestamp": head, "number": PINNED_BLOCK}
    ctx.at_block.return_value = ctx
    ctx.get_logs.return_value = [
        {
            "data": encode(
                ["address", "uint256", "uint32"],
                [account, info.shares, info.end_withdraw_window_timestamp],
            )
        }
        for account, info in infos.items()
    ]
    ctx.call.side_effect = multicall_aware(answer)
    return ctx
