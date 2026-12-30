# Tests and gates

Read before changing tests or gates. The rules are in [AGENTS.md](../../AGENTS.md).

## Gates on the gates

- `pytest.ini`: `--strict-markers`, `xfail_strict`. Ruff `RUF100`/`PGH003`/`PGH004`
  and pyright `reportUnnecessaryTypeIgnoreComment` fail a suppression that names no
  rule or suppresses nothing.
- `tests/test_tool_config.py` pins the ruff, pyright, coverage and pytest settings,
  file-level pyright directives and the absence of config files that would shadow
  `pyproject.toml`.
- `tests/fixtures/collection_floor.json` names the gate suites with a minimum item
  count and the test functions each must keep (`tests/_collection_floor.py`). The
  check refuses a partial run (`-k`, `-m`, paths, `--lf`, xdist): a focused run
  just omits the option.
- `tests/test_mcp_stdio.py` runs the real `fusion-mcp` over stdio.
- CI (`python-build.yml`) also runs `uv build` and the collection floor.

## Golden output

Pinned in `tests/fixtures/*_golden/` (`tests/_golden.py`, `*_golden.py` tests), no
network: `fusion vault info` and `fusion vault diff` (text and `--json`), `fusion
market morpho-blue|meta-morpho --json`, `fusion vault oracle-mapping --json` and the
MCP tools `vault_info`, `vault_diff`, `market_morpho_blue`, `market_meta_morpho`,
`vault_oracle_mapping` (called through the server). Most scenarios render synthetic
snapshots (hand-built `VaultData` or fixed reader answers over a fake chain) to
cover every rendering branch; `test_vault_info_fetched_golden.py` runs
`fetch_vault_data` unpatched over a fake JSON-RPC node (`tests/_fake_rpc.py`),
pinning fetch-to-output. The `vault diff` goldens render two hand-built balance
diffs, of a block range and of a transaction; `test_cli_vault_diff_view.py` covers
the remaining branches of the text. The Morpho vault reader's golden tests replay
chain reads recorded at one block (`tests/_chain_recording.py`,
`tests/fixtures/market_golden/chain/`). Without `UPDATE_GOLDEN=1` tests only compare.

## Offline and live

- `test_cli_*`, `test_mcp_*` need no network. `conftest.py` tags them `cli` / `mcp`,
  `test_examples_*` `examples`, everything else `sdk`; most `sdk` tests are offline,
  and with no provider set the suite still clears the coverage gate.
- Integration tests (`test_simulate_*`, `test_vault_info_onchain_*`) use live RPCs
  through `eth_simulateV1`, no Docker or Anvil (`ANVIL_WALLET` is only an address
  constant). Each skips unless its provider (`ETHEREUM_PROVIDER_URL`,
  `BASE_PROVIDER_URL`, `ARBITRUM_PROVIDER_URL`; `.env` loaded by python-dotenv) is
  set and supports `eth_simulateV1`.
- Every such gate goes through `tests/_live.py` (`provider_url`, `archive_context`,
  `unavailable`): skips locally, fails when the source is named in
  `IPOR_FUSION_REQUIRE_LIVE` (comma-separated env var names, `GITHUB` for the
  Solidity mirrors).
- CI (`ci.yml`): an offline job without secrets on Python 3.11-3.14 (still reads
  public Solidity sources from GitHub), and for PRs from this repository a live job
  requiring the three providers and GitHub. There a skip for an unavailable source
  fails; state-dependent skips (e.g. a pilot vault's preconditions) stay skips.
- RPC cache: the `rpc_*` fixtures and `_live.archive_context` contexts cache reads
  at finalized blocks in `$XDG_CACHE_HOME/ipor-fusion/tests/rpc/<format>/`
  (`tests/_rpc_cache.py`), so reruns refetch only what can still change. A bare
  `Web3Context.from_url` client is not cached. `IPOR_FUSION_TEST_RPC_CACHE=0` turns
  it off; `pytest --rpc-cache-clear` empties `$XDG_CACHE_HOME/ipor-fusion/tests/`.

## Crosschain and contracts checkouts

Checkout-based tests skip when their prerequisites are missing.

- `HYPEREVM_PROVIDER_URL`: the Arbitrum to HyperEVM rehearsal and HyperCore tests
  (`test_hypercore_live.py`, `test_hypercore_deployment.py`); general PR CI does not
  supply it.
- `test_simulate_crosschain_hyperevm.py`: rehearses Arbitrum to HyperEVM on pinned
  blocks with a CCIP factory pair compiled from `FUSE_SOURCE_REVISION` (the release
  the official deployment was built from) and built inside the simulation. The SDK
  supports only that release, so there is no live-pair generation. Needs
  `IPOR_FUSION_CONTRACTS_DIR` at that revision; without `node_modules` there also
  `IPOR_FUSION_FOUNDRY_REMAPPINGS` for OpenZeppelin.
- `test_crosschain_ccip_events.py`: mirrors the CCIP event registry from a checkout
  at its own `CONTRACTS_REVISION`.
- `test_simulate_examples_crosschain.py`: the crosschain example against the
  deployed (unconfigured) release factory and fuses. Builds executor and dispatcher
  creation codes from the same checkout, linked against the example's
  `RELEASE_LIBRARIES`, proves deployed runtimes are that build. Needs
  `ARBITRUM_PROVIDER_URL`, `HYPEREVM_PROVIDER_URL`, `IPOR_FUSION_CONTRACTS_DIR` (a
  missing one is an `_live` skip).
- `test_solidity_compiler.py`: offline unit test of that compiler helper
  (`tests/_foundry.py`), `forge` and `git` mocked.

## HyperCore (market 55)

It cannot be simulated directly: the HyperEVM RPC ignores code overrides at the
precompile addresses `0x800`-`0x813`, and the public Hyperliquid RPC has no
`eth_simulateV1`.

- `tests/_hypercore_shadow.py` compiles the HyperCore fuses and pre-hooks from
  `IPOR_FUSION_HYPERCORE_SOURCE_DIR` (a contracts checkout whose executable code
  matches the deployed set), redirecting only `HyperCoreLib`'s precompile and
  CoreWriter constants to ordinary addresses, and proves the rest identical to the
  deployed runtimes.
- `tests/_hypercore_model.py` answers those addresses through
  `VaultSimulator.with_state_override_provider`. Core never applies anything there:
  the tests prove EVM validation under supplied Core state.
- `test_hypercore_simulation.py` pins the shadow guard offline.
- `test_simulate_examples_hyperevm.py`: the HyperCore example on the official
  deployment (`fixtures/hypercore_official.json`) at its pinned block. Wiring needs
  only `HYPEREVM_PROVIDER_URL`; the Core leg (pending reader included) also needs the
  source directory at the fixture's `build.source_revision`, compiled with its
  `build.optimizer_runs` (the deployed set reproduces only with that setting, not the
  checkout's default profile).
