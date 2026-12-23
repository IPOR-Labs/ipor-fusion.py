"""`fetch_vault_balance_diff` over a fake JSON-RPC chain whose answers depend
on the block each read names."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import pytest
from _fake_rpc import FakeRpc
from _wire import URL
from eth_abi import decode, encode
from eth_utils import function_signature_to_4byte_selector, to_checksum_address

from ipor_fusion import (
    BalanceChange,
    ContractNotFoundError,
    IporFusionMarkets,
    NotPlasmaVaultError,
    NullCache,
    UnsupportedChainError,
    VaultBalanceDiff,
    Web3Context,
    fetch_vault_balance_diff,
)
from ipor_fusion.core.rpc import RpcClient
from ipor_fusion.errors import ContractRevertError
from ipor_fusion.types import (
    Amount,
    ChainId,
    Decimals,
    parse_plasma_vault_address,
)


def _addr(suffix: str) -> str:
    return to_checksum_address("0x" + suffix.rjust(40, "0"))


VAULT = parse_plasma_vault_address(_addr("7a017"))
ASSET = _addr("05dc")
ACCESS = _addr("acce55")
MANAGER = _addr("3e3a")
NO_MANAGER = _addr("0")
FROM, TO = 1_000, 1_005
AAVE = IporFusionMarkets.AAVE_V3
MORPHO = IporFusionMarkets.MORPHO
ERC4626 = IporFusionMarkets.ERC4626_0001


@dataclass(frozen=True)
class _State:
    """The vault at one block; ``markets`` are the stored balances, ``active``
    the markets with a balance fuse."""

    markets: Mapping[int, int]
    active: list[int]
    idle: int = 0
    total_assets: int = 0
    manager: str = NO_MANAGER
    manager_getter: str = "getRewardsClaimManagerAddress()"
    rewards: int | None = None
    deployed: bool = True
    access_getter: str = "getAccessManagerAddress()"

    def answer(self, to: str, data: bytes) -> bytes:
        answers = {
            (VAULT, self.access_getter): ("address", ACCESS),
            (VAULT, "asset()"): ("address", ASSET),
            (VAULT, "totalAssets()"): ("uint256", self.total_assets),
            (VAULT, "getActiveMarketsInBalanceFuses()"): ("uint256[]", self.active),
            (VAULT, self.manager_getter): ("address", self.manager),
            (ASSET, "decimals()"): ("uint256", 6),
        }
        if self.rewards is not None:
            answers[MANAGER, "balanceOf()"] = ("uint256", self.rewards)
        if to == VAULT and data[:4] == _selector("totalAssetsInMarket(uint256)"):
            (market,) = decode(["uint256"], data[4:])
            return encode(["uint256"], [self.markets.get(market, 0)])
        if to == ASSET and data[:4] == _selector("balanceOf(address)"):
            (holder,) = decode(["address"], data[4:])
            held = self.idle if to_checksum_address(holder) == VAULT else 0
            return encode(["uint256"], [held])
        for (target, signature), (abi_type, value) in answers.items():
            if to == target and data[:4] == _selector(signature):
                return encode([abi_type], [value])
        raise ContractRevertError("no such function")


def _selector(signature: str) -> bytes:
    return function_signature_to_4byte_selector(signature)


@dataclass
class _Chain(RpcClient):
    """Answers each request from the state of the block it names; a read of
    any other block, ``latest`` included, is a KeyError."""

    states: Mapping[int, _State]
    node_chain_id: int = 1
    requests: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        super().__init__(URL)
        self._nodes = {
            block: FakeRpc(
                chain_id=self.node_chain_id,
                block=block,
                timestamp=0,
                handler=state.answer,
            )
            for block, state in self.states.items()
        }

    def request(self, method: str, params: Sequence[object]) -> object:
        self.requests.append(method)
        if method == "eth_chainId":
            return hex(self.node_chain_id)
        block = int(str(params[2 if method == "eth_getStorageAt" else 1]), 16)
        if method == "eth_getCode" and not self.states[block].deployed:
            return "0x"
        return self._nodes[block].request(method, params)


def _ctx(chain: _Chain) -> Web3Context:
    return Web3Context(chain, ChainId(chain.node_chain_id), cache=NullCache())


def _diff(before: _State, after: _State) -> VaultBalanceDiff:
    chain = _Chain({FROM: before, TO: after})
    return fetch_vault_balance_diff(_ctx(chain), VAULT, from_block=FROM, to_block=TO)


def _change(before: int, after: int) -> BalanceChange:
    return BalanceChange(Amount(before), Amount(after))


def test_a_move_between_markets():
    diff = _diff(
        _State({AAVE: 700, MORPHO: 200}, [AAVE, MORPHO], idle=100, total_assets=1_000),
        _State({AAVE: 100, MORPHO: 805}, [AAVE, MORPHO], idle=100, total_assets=1_005),
    )
    assert diff == VaultBalanceDiff(
        vault=VAULT,
        chain_id=ChainId(1),
        from_block=FROM,
        to_block=TO,
        asset=to_checksum_address(ASSET),
        asset_decimals=Decimals(6),
        markets={AAVE: _change(700, 100), MORPHO: _change(200, 805)},
        underlying_balance_on_vault=_change(100, 100),
        rewards_manager_balance=_change(0, 0),
        total_assets=_change(1_000, 1_005),
    )
    assert [change.delta for change in diff.markets.values()] == [-600, 605]


def test_idle_underlying_supplied_to_a_market_is_not_a_gain():
    diff = _diff(
        _State({}, [AAVE], idle=500, total_assets=500),
        _State({AAVE: 500}, [AAVE], idle=0, total_assets=500),
    )
    assert diff.markets[AAVE].delta == 500
    assert diff.underlying_balance_on_vault.delta == -500
    assert diff.total_assets.delta == 0


def test_total_assets_are_the_vaults_answer_and_not_a_sum():
    # A vault that subtracts the unrealized management fee answers less than
    # its parts add up to.
    diff = _diff(
        _State({AAVE: 500}, [AAVE], idle=100, total_assets=590),
        _State({AAVE: 520}, [AAVE], idle=100, total_assets=607),
    )
    assert diff.total_assets == _change(590, 607)


def test_markets_added_and_removed_in_the_range_are_read_at_both_blocks():
    diff = _diff(
        _State({AAVE: 5, MORPHO: 7}, [AAVE, MORPHO]),
        _State({AAVE: 5, MORPHO: 1, ERC4626: 9}, [AAVE, ERC4626]),
    )
    assert diff.markets == {
        AAVE: _change(5, 5),
        MORPHO: _change(7, 1),
        ERC4626: _change(0, 9),
    }


@pytest.mark.parametrize(
    "getter", ["getRewardsClaimManagerAddress()", "getRewardsManagerAddress()"]
)
def test_rewards_of_a_manager_set_in_the_range(getter: str):
    diff = _diff(
        _State({}, [], manager_getter=getter),
        _State({}, [], manager=MANAGER, manager_getter=getter, rewards=40),
    )
    assert diff.rewards_manager_balance == _change(0, 40)


def test_rewards_of_a_manager_at_both_blocks():
    diff = _diff(
        _State({}, [], manager=MANAGER, rewards=40),
        _State({}, [], manager=MANAGER, rewards=25),
    )
    assert diff.rewards_manager_balance == _change(40, 25)


@pytest.mark.parametrize(
    "unreadable",
    [
        _State({}, [], manager=MANAGER, rewards=None),
        _State({}, [], manager_getter="neitherGetter()"),
    ],
    ids=["balance", "manager"],
)
def test_rewards_unreadable_at_one_block_are_none(unreadable: _State):
    readable = _State({}, [], manager=MANAGER, rewards=40)
    assert _diff(unreadable, readable).rewards_manager_balance is None
    assert _diff(readable, unreadable).rewards_manager_balance is None


def test_a_vault_not_deployed_at_from_block_is_an_error():
    with pytest.raises(ContractNotFoundError, match=f"at block {FROM}"):
        _diff(_State({}, [], deployed=False), _State({AAVE: 5}, [AAVE]))


def test_another_contract_at_the_address_is_an_error():
    other = _State({}, [], access_getter="noSuchGetter()")
    with pytest.raises(NotPlasmaVaultError):
        _diff(other, other)


@pytest.mark.parametrize(("start", "end"), [(0, 1), (FROM, FROM + 1)])
def test_genesis_and_adjacent_blocks_are_a_range(start: int, end: int):
    chain = _Chain({start: _State({AAVE: 5}, [AAVE]), end: _State({AAVE: 8}, [AAVE])})
    diff = fetch_vault_balance_diff(_ctx(chain), VAULT, from_block=start, to_block=end)
    assert (diff.from_block, diff.to_block) == (start, end)
    assert diff.markets == {AAVE: _change(5, 8)}


@pytest.mark.parametrize(("start", "end"), [(5, 5), (6, 5), (-1, 5)])
def test_a_range_that_is_not_one_is_refused_before_any_request(start: int, end: int):
    chain = _Chain({})
    with pytest.raises(ValueError, match=f"from_block {start}, to_block {end}"):
        fetch_vault_balance_diff(_ctx(chain), VAULT, from_block=start, to_block=end)
    assert chain.requests == []


def test_an_unsupported_chain_is_refused():
    chain = _Chain({}, node_chain_id=424_242)
    with pytest.raises(UnsupportedChainError):
        fetch_vault_balance_diff(_ctx(chain), VAULT, from_block=FROM, to_block=TO)
