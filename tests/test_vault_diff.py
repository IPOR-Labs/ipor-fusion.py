"""`fetch_vault_balance_diff` and `fetch_transaction_balance_diff` over a fake
JSON-RPC chain whose answers depend on the block each read names."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import pytest
from _fake_rpc import BLOCK_HASH, FakeRpc
from _wire import URL
from eth_abi import decode, encode
from eth_typing import HexStr
from eth_utils import function_signature_to_4byte_selector, to_checksum_address

from ipor_fusion import (
    BalanceChange,
    BlockNotCanonicalError,
    ContractNotFoundError,
    IporFusionMarkets,
    LogScanError,
    NotPlasmaVaultError,
    NullCache,
    UnsupportedChainError,
    VaultBalanceDiff,
    Web3Context,
    fetch_transaction_balance_diff,
    fetch_vault_balance_diff,
)
from ipor_fusion.core.rpc import RpcClient
from ipor_fusion.errors import (
    BlockNotFoundError,
    ContractRevertError,
    RpcResponseError,
    TransactionNotFoundError,
)
from ipor_fusion.types import (
    Amount,
    ChainId,
    Decimals,
    Timestamp,
    TxHash,
    parse_plasma_vault_address,
    parse_tx_hash,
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
    symbol_getter: str = "symbol()"

    def answer(self, to: str, data: bytes) -> bytes:
        answers = {
            (VAULT, self.access_getter): ("address", ACCESS),
            (VAULT, "asset()"): ("address", ASSET),
            (VAULT, "totalAssets()"): ("uint256", self.total_assets),
            (VAULT, "getActiveMarketsInBalanceFuses()"): ("uint256[]", self.active),
            (VAULT, self.manager_getter): ("address", self.manager),
            (ASSET, "decimals()"): ("uint256", 6),
            (ASSET, self.symbol_getter): ("string", "USDC"),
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
    any other block, ``latest`` included, is a KeyError.

    ``mined`` holds the block of each transaction with a receipt, and
    ``vault_logs`` the transaction of each log the vault emitted in a block.
    ``log_answer`` replaces the logs ``eth_getLogs`` answers, or is raised
    instead, ``block_missing`` makes every block query after ``eth_getLogs``
    answer that there is none, and ``unknown_block`` makes every query of that
    block do so. A block's timestamp is twice its number."""

    states: Mapping[int, _State]
    node_chain_id: int = 1
    requests: list[str] = field(default_factory=list)
    mined: Mapping[TxHash, int] = field(default_factory=dict)
    vault_logs: Mapping[int, list[TxHash]] = field(default_factory=dict)
    receipt_block_hash: str = BLOCK_HASH
    block_missing: bool = False
    unknown_block: int | None = None
    log_answer: list[dict[str, object]] | RpcResponseError | None = None

    def __post_init__(self) -> None:
        super().__init__(URL)
        self._nodes = {
            block: FakeRpc(
                chain_id=self.node_chain_id,
                block=block,
                timestamp=2 * block,
                handler=state.answer,
            )
            for block, state in self.states.items()
        }

    def request(self, method: str, params: Sequence[object]) -> object:
        self.requests.append(method)
        if method == "eth_chainId":
            return hex(self.node_chain_id)
        if method == "eth_getTransactionReceipt":
            return self._receipt(str(params[0]))
        if method == "eth_getLogs":
            return self._logs(params[0])
        if method == "eth_getBlockByNumber":
            block = int(str(params[0]), 16)
            missing = self.block_missing and "eth_getLogs" in self.requests
            if missing or block == self.unknown_block:
                return None
            return self._nodes[block].request(method, params)
        block = int(str(params[2 if method == "eth_getStorageAt" else 1]), 16)
        if method == "eth_getCode" and not self.states[block].deployed:
            return "0x"
        return self._nodes[block].request(method, params)

    def _receipt(self, tx_hash: str) -> dict[str, object] | None:
        own_hash = parse_tx_hash(tx_hash)
        block = self.mined.get(own_hash)
        if block is None:
            return None
        emitters = [ASSET, *(VAULT for tx in self.vault_logs[block] if tx == own_hash)]
        return {
            "transactionHash": own_hash,
            "blockNumber": hex(block),
            "blockHash": self.receipt_block_hash,
            "status": "0x1",
            "logs": [
                {"address": emitter, "topics": [], "data": "0x"} for emitter in emitters
            ],
        }

    def _logs(self, query: object) -> list[dict[str, object]]:
        assert isinstance(query, dict)
        assert query["address"] == [VAULT]
        assert query["topics"] == []
        assert query["fromBlock"] == query["toBlock"]
        if isinstance(self.log_answer, RpcResponseError):
            raise self.log_answer
        if self.log_answer is not None:
            return self.log_answer
        block = int(str(query["toBlock"]), 16)
        return [
            {
                "address": VAULT,
                "topics": [],
                "data": "0x",
                "blockNumber": hex(block),
                "transactionHash": tx_hash,
                "logIndex": hex(index),
            }
            for index, tx_hash in enumerate(self.vault_logs[block])
        ]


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
        from_block_timestamp=Timestamp(2 * FROM),
        to_block_timestamp=Timestamp(2 * TO),
        asset=to_checksum_address(ASSET),
        asset_symbol="USDC",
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


def test_an_unreadable_asset_symbol_is_a_question_mark():
    state = _State({AAVE: 5}, [AAVE], symbol_getter="noSuchGetter()")
    assert _diff(state, state).asset_symbol == "?"


def test_a_vault_not_deployed_at_from_block_is_an_error():
    with pytest.raises(ContractNotFoundError, match=f"at block {FROM}"):
        _diff(_State({}, [], deployed=False), _State({AAVE: 5}, [AAVE]))


@pytest.mark.parametrize("unknown", [FROM, TO])
def test_a_block_the_node_does_not_have_is_an_error(unknown: int):
    state = _State({AAVE: 5}, [AAVE])
    chain = _Chain({FROM: state, TO: state}, unknown_block=unknown)
    with pytest.raises(BlockNotFoundError, match=hex(unknown)):
        fetch_vault_balance_diff(_ctx(chain), VAULT, from_block=FROM, to_block=TO)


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


TX, EARLIER, LATER = (parse_tx_hash(bytes([n]) * 32) for n in (0xAA, 0xEE, 0x11))


def _tx_chain(logs: list[TxHash]) -> _Chain:
    return _Chain(
        {
            TO - 1: _State({AAVE: 5}, [AAVE], idle=3, total_assets=8),
            TO: _State({AAVE: 8}, [AAVE], idle=0, total_assets=8),
        },
        mined={TX: TO},
        vault_logs={TO: logs},
    )


def test_a_transaction_is_diffed_over_its_block():
    ctx = _ctx(_tx_chain([TX, TX]))
    result = fetch_transaction_balance_diff(ctx, VAULT, TX)
    assert result.tx_hash == TX
    assert result.diff == fetch_vault_balance_diff(
        ctx, VAULT, from_block=TO - 1, to_block=TO
    )
    assert result.diff.markets == {AAVE: _change(5, 8)}
    assert result.other_transactions == ()


def test_other_transactions_are_named_once_in_block_order():
    chain = _tx_chain([EARLIER, EARLIER, TX, LATER, LATER])
    result = fetch_transaction_balance_diff(_ctx(chain), VAULT, TX)
    assert result.other_transactions == (EARLIER, LATER)


def test_a_transaction_without_a_vault_event_still_names_the_others():
    result = fetch_transaction_balance_diff(_ctx(_tx_chain([LATER])), VAULT, TX)
    assert result.other_transactions == (LATER,)


def test_an_uppercase_hash_is_still_the_own_transaction():
    shouted = TxHash(HexStr("0x" + TX[2:].upper()))
    result = fetch_transaction_balance_diff(_ctx(_tx_chain([TX])), VAULT, shouted)
    assert result.tx_hash == TX
    assert result.other_transactions == ()


def test_refused_logs_are_an_error():
    chain = _tx_chain([TX])
    chain.log_answer = RpcResponseError("refused", -32000)
    with pytest.raises(LogScanError, match=f"provider rejected block {TO}"):
        fetch_transaction_balance_diff(_ctx(chain), VAULT, TX)


def test_logs_without_the_transactions_own_are_an_error():
    chain = _tx_chain([TX])
    chain.log_answer = []
    with pytest.raises(LogScanError, match=f"block {TO} lack .* {TX}") as error:
        fetch_transaction_balance_diff(_ctx(chain), VAULT, TX)
    assert error.value.address == VAULT
    assert (error.value.from_block, error.value.to_block) == (TO, TO)


def test_a_transaction_reorganized_out_of_its_block_is_an_error():
    chain = _tx_chain([TX])
    chain.receipt_block_hash = "0x" + "cd" * 32
    chain.log_answer = []
    with pytest.raises(BlockNotCanonicalError, match=f"canonical block {TO}"):
        fetch_transaction_balance_diff(_ctx(chain), VAULT, TX)
    # The check covers only the reads made before it.
    assert chain.requests[-1] == "eth_getBlockByNumber"


def test_a_block_missing_after_the_reads_is_an_error():
    chain = _tx_chain([TX])
    chain.block_missing = True
    with pytest.raises(BlockNotCanonicalError, match=f"canonical block {TO}"):
        fetch_transaction_balance_diff(_ctx(chain), VAULT, TX)


def test_a_transaction_in_the_deployment_block_is_an_error():
    chain = _tx_chain([TX])
    chain.states = {**chain.states, TO - 1: _State({}, [], deployed=False)}
    with pytest.raises(ContractNotFoundError, match=f"at block {TO - 1}"):
        fetch_transaction_balance_diff(_ctx(chain), VAULT, TX)


def test_a_transaction_that_is_not_mined_is_an_error():
    chain = _tx_chain([])
    with pytest.raises(TransactionNotFoundError, match=f"no receipt .* {LATER}"):
        fetch_transaction_balance_diff(_ctx(chain), VAULT, LATER)
    assert chain.requests == ["eth_getTransactionReceipt"]
