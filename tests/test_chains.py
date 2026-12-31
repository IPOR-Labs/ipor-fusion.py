"""Unit tests for the public chain registry — pure functions, no blockchain needed."""

import pytest

from ipor_fusion.chains import (
    CHAIN_NAME_TO_ID,
    CHAIN_NAMES,
    GET_LOGS_RANGE_HINTS,
    SUPPORTED_CHAIN_IDS,
    ensure_supported_chain,
)
from ipor_fusion.errors import IporFusionError, UnsupportedChainError
from ipor_fusion.registry import REGISTRY_CHAIN_IDS


def test_supported_chains_pass():
    for chain_id in SUPPORTED_CHAIN_IDS:
        ensure_supported_chain(chain_id)


def test_unsupported_known_chain_includes_name():
    with pytest.raises(UnsupportedChainError, match=r"chain 14 \(flare\)"):
        ensure_supported_chain(14)


def test_unsupported_unknown_chain_plain_id():
    with pytest.raises(UnsupportedChainError, match=r"chain 999999 is not supported"):
        ensure_supported_chain(999999)


def test_message_lists_supported_chains():
    with pytest.raises(
        UnsupportedChainError,
        match=r"ethereum \(1\), bsc \(56\), unichain \(130\), polygon \(137\), monad \(143\), "
        r"hyperevm \(999\), "
        r"robinhood \(4663\), base \(8453\), plasma \(9745\), arbitrum \(42161\), "
        r"avalanche \(43114\), ink \(57073\), katana \(747474\)$",
    ):
        ensure_supported_chain(14)


def test_error_hierarchy():
    # ValueError so MCP adapters can let it propagate unmapped.
    assert issubclass(UnsupportedChainError, IporFusionError)
    assert issubclass(UnsupportedChainError, ValueError)


def test_supported_ids_all_have_names():
    assert SUPPORTED_CHAIN_IDS <= CHAIN_NAMES.keys()


def test_supported_chains():
    names = {CHAIN_NAMES[cid] for cid in SUPPORTED_CHAIN_IDS}
    assert names == {
        "ethereum",
        "unichain",
        "monad",
        "hyperevm",
        "base",
        "plasma",
        "arbitrum",
        "avalanche",
        "katana",
        "ink",
        "robinhood",
        "polygon",
        "bsc",
    }


@pytest.mark.parametrize(("chain_id", "name"), [(239, "tac"), (3637, "botanix")])
def test_dead_chains_are_unknown(chain_id, name):
    assert chain_id not in CHAIN_NAMES
    assert name not in CHAIN_NAME_TO_ID
    assert chain_id not in REGISTRY_CHAIN_IDS
    with pytest.raises(UnsupportedChainError, match=rf"chain {chain_id} is not"):
        ensure_supported_chain(chain_id)


def test_log_range_hints_name_known_chains():
    assert GET_LOGS_RANGE_HINTS.keys() <= CHAIN_NAMES.keys()
    assert all(size > 0 for size in GET_LOGS_RANGE_HINTS.values())


def test_cli_reexport_is_same_object():
    from ipor_fusion.cli.vault_cmd import (
        CHAIN_NAMES as cli_chain_names,
    )

    assert cli_chain_names is CHAIN_NAMES


def test_every_factory_chain_in_the_guide_has_its_name():
    import re

    from ipor_fusion.guide import guide_text

    rows = re.findall(
        r"^\| (\w+) \| (\d+) \| `0x", guide_text("quickstart"), flags=re.MULTILINE
    )
    assert rows
    assert {int(cid): name.lower() for name, cid in rows}.items() <= CHAIN_NAMES.items()
