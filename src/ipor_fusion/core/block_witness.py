"""Which block a node read a pinned batch from.

A node, or one backend behind a load balancer, can answer an ``eth_call`` for a
block from the state of another one without an error. Multicall3 knows the block
it runs in, so one more sub-call in each batch shows it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from eth_utils import function_signature_to_4byte_selector

from ipor_fusion.types import ChainId

# ``block.number`` is the number of the block the call runs in.
BLOCK_NUMBER_CHAINS = frozenset(
    ChainId(chain)
    for chain in (1, 56, 130, 137, 143, 999, 8453, 9745, 43114, 57073, 747474)
)
# Arbitrum Orbit: ``block.number`` is the parent chain's, so the time is compared.
# Blocks of the same second look alike.
BLOCK_TIME_CHAINS = frozenset(ChainId(chain) for chain in (4663, 42161))

_NUMBER_CALL = function_signature_to_4byte_selector("getBlockNumber()")
_TIME_CALL = function_signature_to_4byte_selector("getCurrentBlockTimestamp()")


@dataclass(frozen=True)
class BlockWitness:
    """What the batches of a read of ``block`` said about the block they ran in.

    ``requested``, ``lowest`` and ``highest`` are block numbers, or timestamps
    where ``measure`` is ``"timestamp"`` (Arbitrum Orbit). ``lowest`` and
    ``highest`` are None when no batch answered; ``unanswered`` says some batch
    did not. Reads outside Multicall3 batches are not covered."""

    measure: Literal["number", "timestamp"]
    block: int
    requested: int
    lowest: int | None = None
    highest: int | None = None
    unanswered: bool = False

    @property
    def status(self) -> Literal["agrees", "differs", "not_checked"]:
        """``"differs"`` once any batch answered from another block, else
        ``"not_checked"`` unless every batch said which block it ran in."""
        if self.lowest is None:
            return "not_checked"
        if (self.lowest, self.highest) != (self.requested, self.requested):
            return "differs"
        return "not_checked" if self.unanswered else "agrees"

    def merge(self, other: BlockWitness) -> BlockWitness:
        """Both sets of batches of the same read."""
        lows = [w.lowest for w in (self, other) if w.lowest is not None]
        highs = [w.highest for w in (self, other) if w.highest is not None]
        return BlockWitness(
            self.measure,
            self.block,
            self.requested,
            min(lows, default=None),
            max(highs, default=None),
            self.unanswered or other.unanswered,
        )


def inconsistent_block_message(witness: BlockWitness) -> str:
    """The finding for a witness whose status is ``"differs"``."""
    asked = f"block {witness.block}"
    answered = "from other blocks"
    if witness.measure == "timestamp":
        asked += f" (timestamp {witness.requested})"
        answered = "at other timestamps"
    return (
        f"WARNING — inconsistent block: reads of {asked} were answered {answered}"
        f" (lowest {witness.lowest}, highest {witness.highest}), so the figures may"
        " mix the state of several blocks; a consistent read of a recent block can"
        " need a node with historical state"
    )


class WitnessLog:
    """Collects the answers of the batches of one pinned read. Batches run on
    several threads; appending to a list is safe there."""

    def __init__(
        self, measure: Literal["number", "timestamp"], block: int, requested: int
    ) -> None:
        self.block = block
        self._measure: Literal["number", "timestamp"] = measure
        self._requested = requested
        self._answers: list[int | None] = []
        # The log of the wider read these batches belong to, if any.
        self.parent: WitnessLog | None = None

    @property
    def calldata(self) -> bytes:
        return _NUMBER_CALL if self._measure == "number" else _TIME_CALL

    def record(self, success: bool, data: bytes) -> None:
        """The sub-call's result; anything but one word says nothing."""
        word = success and len(data) == 32
        self._answers.append(int.from_bytes(data) if word else None)
        if self.parent:
            self.parent.record(success, data)

    def unanswered(self) -> None:
        self._answers.append(None)
        if self.parent:
            self.parent.unanswered()

    def report(self) -> BlockWitness:
        answered = [answer for answer in self._answers if answer is not None]
        return BlockWitness(
            self._measure,
            self.block,
            self._requested,
            min(answered, default=None),
            max(answered, default=None),
            len(answered) < len(self._answers),
        )


def witness_log(chain_id: ChainId, block: int, timestamp: int) -> WitnessLog | None:
    """A log for reads of ``block``, whose header says ``timestamp``; None on a
    chain whose way of numbering blocks is not known."""
    if chain_id in BLOCK_NUMBER_CHAINS:
        return WitnessLog("number", block, block)
    if chain_id in BLOCK_TIME_CHAINS:
        return WitnessLog("timestamp", block, timestamp)
    return None
