import importlib.util
import os
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

import _collection_floor
import pytest
from _live import provider_url, unavailable
from _multicall import SequentialMulticall
from _rpc_cache import TRANSPORT_ERRORS, clear_if_requested, with_cache
from dotenv import load_dotenv
from hypothesis import settings

from ipor_fusion import is_simulate_v1_supported
from ipor_fusion.core.rpc import RpcClient

load_dotenv()

# Property tests are reproducible by default: the same examples on every run
# for a given Hypothesis version, and no example database on disk.
# HYPOTHESIS_PROFILE=explore searches randomly with a larger budget (a test
# with its own max_examples keeps it).
settings.register_profile("default", derandomize=True, database=None, deadline=None)
settings.register_profile(
    "explore", derandomize=False, database=None, max_examples=5000, deadline=None
)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "default"))

_EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def pytest_addoption(parser):
    parser.addoption(
        "--rpc-cache-clear",
        action="store_true",
        help="empty the on-disk test caches (RPC responses included) first",
    )
    parser.addoption(
        _collection_floor.OPTION,
        action="store_true",
        help="fail unless the whole collection meets fixtures/collection_floor.json",
    )


def pytest_configure(config):
    clear_if_requested(config)


@pytest.fixture
def load_example() -> Callable[[str], ModuleType]:
    """Import an example module by filename, straight from examples/."""

    def _load(module_filename: str) -> ModuleType:
        path = _EXAMPLES / module_filename
        spec = importlib.util.spec_from_file_location(path.stem, path)
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    return _load


@pytest.fixture(autouse=True, scope="session")
def _fuse_signatures_are_declared():
    """Every call an encoder builds anywhere in the suite must be one its class
    declares in ``SIGNATURES``, so the action decoder can name it."""
    from ipor_fusion.core.fuse import Fuse

    encode = Fuse._action_raw

    def checked(self, signature, values):
        assert signature in type(self).signatures(), (
            f"{type(self).__name__} encodes {signature}, missing from its SIGNATURES"
        )
        return encode(self, signature, values)

    with patch.object(Fuse, "_action_raw", checked):
        yield


@pytest.fixture
def sequential_multicall():
    """Run the vault fetch's batched reads one `Call` at a time, for tests that
    mock contract wrappers (`.call.return_value`) instead of raw eth_call data."""
    with (
        patch("ipor_fusion.vault_managers.Multicall3", SequentialMulticall),
        patch("ipor_fusion.vault_positions.Multicall3", SequentialMulticall),
        patch("ipor_fusion.vault_data.Multicall3", SequentialMulticall),
        patch("ipor_fusion.vault_erc20.Multicall3", SequentialMulticall),
    ):
        yield


def pytest_collection_finish(session):
    if session.config.getoption(_collection_floor.OPTION):
        _collection_floor.check(session)


def pytest_collection_modifyitems(config, items):
    for item in items:
        path = str(item.fspath)
        if "test_cli_" in path:
            item.add_marker(pytest.mark.cli)
        elif "test_mcp_" in path:
            item.add_marker(pytest.mark.mcp)
        elif "test_examples_" in path:
            item.add_marker(pytest.mark.examples)
        else:
            item.add_marker(pytest.mark.sdk)


def _simulating_rpc(env_var: str) -> RpcClient:
    """A client of the node in `env_var`; skips the test when the node is
    missing, unreachable or without `eth_simulateV1` (fails when the run
    requires it, see `_live`)."""
    url = provider_url(env_var)
    rpc = with_cache(RpcClient(url), url)
    # Reported outside the except block: a chained traceback would print the
    # request URL, which embeds the API key.
    failure: str | None = None
    try:
        if not is_simulate_v1_supported(rpc):
            failure = "does not support eth_simulateV1"
    except TRANSPORT_ERRORS as exc:
        failure = f"cannot be reached: {type(exc).__name__}"
    if failure is not None:
        unavailable(env_var, f"{env_var} {failure}")
    return rpc


@pytest.fixture(scope="session")
def rpc_eth() -> RpcClient:
    return _simulating_rpc("ETHEREUM_PROVIDER_URL")


@pytest.fixture(scope="session")
def rpc_base() -> RpcClient:
    return _simulating_rpc("BASE_PROVIDER_URL")


@pytest.fixture(scope="session")
def rpc_arb() -> RpcClient:
    return _simulating_rpc("ARBITRUM_PROVIDER_URL")


@pytest.fixture(scope="session")
def rpc_hyperevm() -> RpcClient:
    """HyperEVM simulation fixture; general PR CI does not supply its RPC secret."""
    return _simulating_rpc("HYPEREVM_PROVIDER_URL")


@pytest.fixture
def mocked_context_chain(monkeypatch):
    """For tests that replace `Web3Context` with a mock, which serves no chain:
    the provider's chain is not compared (``test_provider_chain.py`` does)."""
    for module in ("ipor_fusion.cli.options", "ipor_fusion.mcp.server"):
        monkeypatch.setattr(f"{module}.require_provider_chain", lambda *_: None)
