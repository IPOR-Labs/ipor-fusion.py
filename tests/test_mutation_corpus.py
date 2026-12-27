"""Every named production defect must fail its precise assertion witness."""

from pathlib import Path

import pytest
from _mutation import Mutation, apply_mutation, load_corpus, run_witness, snapshot

ROOT = Path(__file__).resolve().parents[1]
CORPUS = load_corpus(ROOT / "tests/fixtures/mutation_corpus.json")


def test_corpus_has_all_named_mutations() -> None:
    assert [mutation.id for mutation in CORPUS] == [
        f"M{n:02}" for n in (*range(1, 19), 22)
    ]


@pytest.mark.parametrize("mutation", CORPUS, ids=lambda mutation: mutation.id)
def test_named_mutant_is_killed(mutation: Mutation, tmp_path: Path) -> None:
    root = tmp_path / "snapshot"
    snapshot(ROOT, root)
    run_witness(root, mutation, killed=False)
    apply_mutation(root, mutation)
    run_witness(root, mutation, killed=True)
