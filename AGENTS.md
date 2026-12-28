# AGENTS.md

`ipor-fusion` is the Python SDK for IPOR Fusion Plasma Vaults: typed fuse
encoders, on-chain readers, and a `fusion` CLI plus `fusion-mcp` MCP server
built on the same SDK. Published to PyPI. It is a library and inspection
tooling, not an automation service.

Related repositories (siblings, referenced by name; clone paths vary):
- [ipor-fusion](https://github.com/IPOR-Labs/ipor-fusion) — Solidity contracts, the source of truth for market ids, roles and substrates.
- [ipor-abi](https://github.com/IPOR-Labs/ipor-abi) — deployed addresses and ABIs per chain (`mainnet/mainnet-<chain>-fusion/addresses.json`); the place to look up fuse, factory and manager addresses.
- [ipor-fusion-alpha-example](https://github.com/IPOR-Labs/ipor-fusion-alpha-example) — end-to-end SDK usage patterns.

The canonical machine-readable overview of IPOR Fusion for AI agents is
https://ipor.io/llms.txt (with https://ipor.io/llms-full.txt inlining the
docs). Fetch it once when a working session first needs protocol context and
reuse that copy for the rest of the session. Fetch it again only when the user
asks for current information, there is evidence it changed, or a discrepancy
must be re-verified. Do not fetch it merely because a new turn starts or for
repository-local work that does not require protocol context.

## Commands

```bash
uv sync --all-extras --locked                                 # install, same as CI
uv run ruff format ./                                         # format (CI runs --check)
uv run ruff check ./                                          # lint: bandit S, C901 max-complexity 10, PLR limits
uv run pyright                                                # types, basic mode, src + tests + examples + scripts
uv run pytest                                                 # all tests + coverage gate (fail_under = 98, mcp/ included)
uv run pytest -m "cli or mcp" --no-cov                        # CLI/MCP subset (the full suite is mostly offline too)
uv run pytest tests/test_fuse_encoding.py -k aave --no-cov    # single file / test
UPDATE_GOLDEN=1 uv run pytest -k golden --no-cov              # rewrite pinned CLI/MCP output (tests/fixtures/*_golden/)
uv lock --check                                               # uv.lock in sync with pyproject.toml
uv run pytest --collect-only -q --no-cov --collection-floor   # gate suites still collect their reviewed floor (CI runs it)
```

**Gates on the gates.** `pytest.ini` runs with `--strict-markers` and
`xfail_strict`; ruff `RUF100`/`PGH003`/`PGH004` and pyright
`reportUnnecessaryTypeIgnoreComment` fail a suppression that names no rule or
suppresses nothing. `tests/test_tool_config.py` pins the ruff, pyright, coverage
and pytest settings, the file-level pyright directives and the absence of
config files that would shadow `pyproject.toml`: loosening or tightening one is
a reviewed snapshot change in the same PR. `tests/fixtures/collection_floor.json`
names the gate suites with their minimum item count and the test functions each
must keep (`tests/_collection_floor.py`); raise or lower it by hand in review,
never with a script. The preflight refuses a partial run (`-k`, `-m`, paths,
`--lf`, xdist), so a focused run just omits the option. `tests/test_mcp_stdio.py`
starts the real `fusion-mcp` over stdio: anything a tool writes to stdout
breaks the protocol for every client, so logs and diagnostics go to stderr.

**Golden output.** The exact text of `fusion vault info` (text and `--json`),
`fusion market morpho-blue|meta-morpho --json`, `fusion vault oracle-mapping
--json` and the matching MCP tools (`vault_info`, `market_morpho_blue`,
`market_meta_morpho`, `vault_oracle_mapping`, called through the server) is pinned
in `tests/fixtures/*_golden/` (`tests/_golden.py`, the `*_golden.py` tests), with
no network. Most scenarios render synthetic snapshots (a hand-built `VaultData` or
fixed reader answers over a fake chain) to cover every rendering branch;
`test_vault_info_fetched_golden.py` runs `fetch_vault_data` unpatched over a fake
JSON-RPC node (`tests/_fake_rpc.py`) to pin the whole fetch-to-output path. A
change to any of them fails those tests;
regenerate with `UPDATE_GOLDEN=1` only when the change is intended and review the
fixture diff. Without it the tests only compare.

Run format, check, pyright and pytest after every code change; that is exactly
the sequence in `.github/workflows/python-build.yml`. When ruff `C901` trips,
extract helpers, never suppress.

**Offline vs network.** `test_cli_*` and `test_mcp_*` need no network
(auto-tagged `cli` / `mcp` in `conftest.py`, `test_examples_*` `examples`;
everything else is `sdk`). Most `sdk` tests are offline too: the suite with no
provider set still clears the coverage gate.
Integration tests (`test_simulate_*`, `test_vault_info_onchain_*`) run against
live RPCs via `eth_simulateV1`, no Docker or Anvil (`ANVIL_WALLET` is just a
named address constant). Each skips unless the provider it needs
(`ETHEREUM_PROVIDER_URL`, `BASE_PROVIDER_URL` or `ARBITRUM_PROVIDER_URL`; `.env` is
loaded via python-dotenv) is set and supports `eth_simulateV1`. Every such gate goes
through `tests/_live.py` (`provider_url`, `archive_context`, `unavailable`): it
skips locally and fails when the source is named in `IPOR_FUSION_REQUIRE_LIVE`
(comma-separated env var names, `GITHUB` for the Solidity mirrors). CI
(`ci.yml`) runs an offline job without secrets on Python 3.11, 3.12, 3.13 and 3.14
and, for pull requests from this repository, a live job with the three
provider secrets that requires all of them and GitHub: a skip for one of those
sources being unavailable is a failure there (state-dependent skips such as a
pilot vault's preconditions remain skips, and the offline job still reads the
public Solidity sources from GitHub). Skip only for an unavailable source; an
exception from the
SDK is a test failure, never a skip. Never print `.env` or a provider URL: they
embed API keys, so skip and fail messages carry the exception type only.
The `rpc_*` fixtures and the contexts `_live.archive_context` builds cache
responses to reads at finalized blocks in
`$XDG_CACHE_HOME/ipor-fusion/tests/rpc/<format>/` (`tests/_rpc_cache.py`), so a
rerun of the tests on them refetches only reads that can still change; a bare
`Web3Context.from_url` client is not cached.
`IPOR_FUSION_TEST_RPC_CACHE=0` turns it off; `pytest --rpc-cache-clear` empties
`$XDG_CACHE_HOME/ipor-fusion/tests/` before the run.
`HYPEREVM_PROVIDER_URL` is used by the Arbitrum → HyperEVM rehearsal and the
HyperCore tests; general PR CI does not supply it.
`test_simulate_crosschain_hyperevm.py` rehearses Arbitrum → HyperEVM on pinned blocks
with a CCIP factory pair compiled from `FUSE_SOURCE_REVISION` (the contracts release
the official deployment was built from) and built inside the simulation; the SDK
supports only that release, so there is no live-pair generation. It needs
`IPOR_FUSION_CONTRACTS_DIR` at that revision; a checkout without `node_modules` also
needs `IPOR_FUSION_FOUNDRY_REMAPPINGS` for OpenZeppelin. `test_crosschain_ccip_events.py`
mirrors the CCIP event registry from a checkout at its own `CONTRACTS_REVISION`.
`test_simulate_examples_crosschain.py` runs the crosschain example against the deployed
(unconfigured) release factory and fuses: it builds the executor and dispatcher creation
codes from the same checkout, linked against the example's `RELEASE_LIBRARIES`, proves the
deployed runtimes are that build, and needs `ARBITRUM_PROVIDER_URL`,
`HYPEREVM_PROVIDER_URL` and `IPOR_FUSION_CONTRACTS_DIR` (a missing one is an `_live` skip).
`test_solidity_compiler.py` unit-tests that compiler helper (`tests/_foundry.py`)
offline, with `forge` and `git` mocked. The checkout-based tests above skip when their
external prerequisites are unavailable. `test_hypercore_live.py`,
and `test_hypercore_deployment.py` need `HYPEREVM_PROVIDER_URL` as well.
HyperCore (market 55) cannot be simulated directly: the HyperEVM RPC ignores code
overrides at the precompile addresses `0x800`–`0x813`, and the public Hyperliquid RPC
has no `eth_simulateV1`. `tests/_hypercore_shadow.py` therefore compiles the HyperCore
fuses and pre-hooks from `IPOR_FUSION_HYPERCORE_SOURCE_DIR` (a contracts checkout whose
executable code matches the deployed set) with only `HyperCoreLib`'s precompile and
CoreWriter constants redirected to ordinary addresses, proves the rest is identical to
the deployed runtimes, and `tests/_hypercore_model.py` answers those addresses through
`VaultSimulator.with_state_override_provider`. Core never applies anything there: the
tests prove EVM validation under supplied Core state. `test_hypercore_simulation.py`
pins the shadow guard offline. `test_simulate_examples_hyperevm.py` runs the HyperCore
example on the official deployment (`fixtures/hypercore_official.json`) at its pinned
block: the wiring needs only `HYPEREVM_PROVIDER_URL`; the Core leg also needs the source
directory at the fixture's `build.source_revision` and compiles with its
`build.optimizer_runs` (the deployed set reproduces only with that setting, not the
checkout's default profile), the pending reader included.

## Conventions

- Commits: conventional (angular) subjects with a scope, as in `git log` —
  `feat(sdk):`, `fix(sdk):`, `refactor(sdk):`, `feat(cli):`, `feat(mcp):`,
  `test(sdk):`, `ci:`, `build:`, `chore:`, `docs:`. Mandatory for every
  commit that reaches `main`: `python-semantic-release` derives the version,
  the release notes and the dev builds from them. A change that ships
  behavior under `chore:` or `refactor:` gets no dev build and no release; a
  breaking change with neither `!` nor a `BREAKING CHANGE:` footer gets a
  minor or patch bump. A revert takes the type of what it undoes
  (`fix(sdk): revert ...`); git's default `Revert "..."` subject is rejected
  and invisible to versioning. With a squash merge
  the PR title becomes the commit subject, so it follows the same format.
  `commit-lint.yml` fails a PR whose commit subjects or title break it. Never
  hand-bump `project.version`; the release workflow stamps it and re-locks
  `uv.lock`.
- Preview features (`ipor_fusion.crosschain` with its subpackages,
  `ipor_fusion.hypercore` and `ipor_fusion.hyperlend`) keep no backward compatibility: they follow the
  current official contracts only, and support for retired deployments (the
  pilot executors and factories, canaries) is removed rather than kept beside
  them. From 4.1 on, a breaking change confined to them ships as `feat`/`fix`
  without `!` or a `BREAKING CHANGE:` footer, so it never forces a major
  release; anything it changes outside those packages (the top level, the
  `vault info` document, the CLI and MCP) is still breaking by the usual rules.
  4.0 itself keeps its MIGRATION_4.md entries for them, for 3.x users.
- This repository is public, and commit messages also ship in `CHANGELOG.md`
  inside the wheel. No issue-tracker keys (`IL-` plus a number), internal hosts,
  dashboard links or private repository names in commits, branch names, PR
  text or code. `scripts/commit-check.sh` enforces both rules: as a
  `commit-msg` hook plus a check of staged lines (`uvx pre-commit install`
  installs both; a clone that ran it before must run it again) and in
  `commit-lint.yml`. Its built-in patterns cover only issue keys; the rest are
  read from the `LEAK_PATTERNS` secret in CI and from
  `~/.config/ipor/leak-patterns` locally, one extended regex per line.
- Releases: a stable release is cut by a manual run of `release.yml`. Every
  push to `main` that carries a `fix`/`perf`/`feat`/breaking commit since the last
  tag also publishes a dev build of the next version to PyPI (`release.yml`
  on push): `<next>.dev<commits since the last tag>`, e.g. `3.17.0.dev4`,
  with no commit, tag, changelog entry or GitHub release. uv skips it unless
  it is pinned exactly (`ipor-fusion==3.17.0.dev4`); pip also takes it when
  no stable release satisfies the specifier (`>=3.17` before 3.17.0). `fusion
  changelog` has no section for a dev version.
- Release notes (CHANGELOG.md and the GitHub release) render only commit
  subjects. python-semantic-release's default template (10.5.3) shows the
  `BREAKING CHANGE:` / `NOTICE:` footers of only the first commit per section,
  so in practice they do not reach the notes. Still write them: a `!` subject
  requires a `BREAKING CHANGE: <what breaks, what to do instead>` footer (the
  `!` bumps the version), and `NOTICE: <what the reader must do>` marks changes
  that need action (a migration, a new env var or config key); the release
  author uses them to edit the GitHub release notes by hand after a release.
  Anything a consumer must do also belongs in the migration guide or README,
  which ship in the wheel.
- No AI attribution trailers or "generated with" lines in commits or PRs.
- Branch and open a PR; `main` only moves through PRs and the release workflow.
- Dependencies: `>=x,<next-major` ranges in `pyproject.toml`, resolved by
  `uv.lock`; `pyright` is pinned exactly. `certifi` is the deliberate exception: it
  is calendar-versioned, and its floor only forces a CA bundle with recent revocations.
- `RpcClient` is the JSON-RPC transport; the package never imports web3
  (`tests/test_sdk_layering.py`), which is a dev dependency the tests compare it
  with. A node method the SDK starts to need is added to `RpcClient`, with its
  answer in `tests/test_rpc_differential.py`.
- The library runs on `[project] dependencies` alone. `eth-account` is the `signer`
  extra, imported only when a context gets a private key, and
  `tests/test_runtime_dependencies.py` imports and uses the package with everything
  outside its declared dependencies blocked.
- Dependency age: `[tool.uv] exclude-newer = "14 days"` makes every uv
  resolution from a package index in the project (`uv lock`, `uv add`, the build
  requirements of `uv build`) take only artifacts uploaded at least 14 days earlier, and refuse an
  artifact without an upload time; `tests/test_dependency_cutoff.py` proves it
  against a local index. `uv.lock` records the span, not a date, so it stays
  valid as time passes. A release fixing a critical vulnerability that is younger
  than that goes in through `exclude-newer-package` for that one package, with
  the advisory in the PR, never by dropping the cutoff. It covers index packages
  resolved by uv in this project only: not direct URL, path or find-links
  dependencies, not `uvx` (which ignores `[tool.uv]`, so each workflow `uvx`
  passes `--exclude-newer` itself), not the uv binary, GitHub actions, container
  images or pre-commit hooks. Those are checked by hand when pinned; inputs a
  pinned action resolves itself (the semantic-release image's base image and
  Python packages) are not covered at all.
- English only, US spelling, in code, comments, docstrings and user-facing
  strings (`field_docs.py` ships as API documentation). Comments only for edge
  cases and non-obvious logic.
- The public API is `ipor_fusion.__all__` (README, "Public API and stability").
  Every stable public symbol is imported and listed there; a symbol of a stable
  subpackage (`core`, `config`, `fuses`, `readers`) also goes in that
  subpackage's `__all__`. Preview features (`PREVIEW_FEATURES`) export only from
  their own subpackages, never from the top level: crosschain from `crosschain`
  (`crosschain.fuses`, `crosschain.ccip`, `crosschain.stargate`), HyperCore from
  `hypercore`, Hyperlend from `hyperlend` (these re-export from `fuses/` and
  `readers/` modules; those subpackages do not list them). Their exceptions stay in `errors` and the top
  level. `ipor_fusion.guide` keeps its own namespace. The
  public modules (`about`, `cache`, `chains`, `dependency_graph`, `errors`, `explorer`,
  `field_docs`, `fuse_whitelist`, `market_ids`, `market_info`, `morpho_api`, `preflight`, `registry`, `substrates`, `types`,
  `validation`, `vault_data`, `vault_info`) stay importable for the names they
  define and the moved names README lists; `cli`, `mcp`, every other module and
  every submodule of a public subpackage (`core.contract`, `fuses.base`, ...) are
  internal. Examples, the guide, the skill and `scripts/` import from
  `ipor_fusion`, a public subpackage or a public module, never an internal
  path. Adding or removing a
  name updates the snapshots in `tests/test_public_api.py` (every `__all__`, and
  the names each public module keeps by path); moving a name out of a public
  module leaves a re-export there. A removal or rename is a breaking change,
  except inside a preview package (see Conventions).
  A project type used in a public signature or field is exported too
  (`tests/test_public_type_reachability.py`). The package is `py.typed`, so public APIs stay fully
  annotated.

## Invariants that must change together

| Value | Where it lives |
|---|---|
| ruff version | `uv.lock` dev group and `rev` in `.pre-commit-config.yaml` |
| uv version | `version` of every `astral-sh/setup-uv` step in `.github/workflows/` and `pip install uv==` in `[tool.semantic_release] build_command`; `tests/test_dependency_cutoff.py` enforces one version |
| Python 3.12 runtime, 3.11 floor | `.python-version` + CI `python-version` default; `requires-python`, ruff `target-version`, pyright `pythonVersion` |
| `IporFusionMarkets`, `Roles` | `market_ids.py`, `config/roles.py` mirror `IporFusionMarkets.sol`, `Roles.sol` in `ipor-fusion/contracts/libraries/`; drift-gated by `tests/test_solidity_mirrors.py` — bump its pinned ref in the same change that syncs the mirrors An id sourced from a contracts feature branch ahead of the pinned ref goes in the test's `_AHEAD_OF_UPSTREAM` allowlist and is removed when the ref catches up |
| substrate decoders | `substrates.py` registry mirrors each market's `contracts/fuses/<protocol>/*SubstrateLib.sol` or `*FuseLib.sol` |
| `vault_info` / `fusion market` JSON shapes | the builders and their TypedDicts (`VaultInfoJson`, `MorphoBlueMarketJson`, `MetaMorphoV1Json` / `MetaMorphoV2Json`) in `vault_info.py` / `market_info.py`, models in `mcp/models.py` (`extra="forbid"`, the published schema), the `VaultInfoJson`-typed `_full_vault_info_dict` fixture in `test_mcp_models.py` |
| CLI command set | every CLI command has a matching tool in `mcp/server.py` with the same arguments (`changelog` maps to `server_info`; `--json` and display filters are CLI-only); `tests/test_cli_mcp_parity.py` enforces it, and the RPC-backed commands resolve chain and provider through `cli/config_store.resolve_chain_id` (`fusion address` reads no RPC: an omitted chain means every registry chain) |

## Layout (`src/ipor_fusion/`)

- `redaction.py` — `redact_provider_urls`, the one redactor for text carrying
  exception messages (the CLI group and `main`, every MCP tool through
  `_RedactingFastMCP.call_tool`, `LogScanError` through `core/logs.py`), and
  `mask_provider_url`; a new entry point goes through it
- `abi_signature.py` — `split_param_types`, the one splitter of a signature's
  parameter types (tuples stay whole); a leaf, so that the modules `core`
  imports, `errors` among them, can use it too
- `abi_encoding.py` — `encode` and `encode_packed`, `eth_abi` with an address
  encoder that refuses a wrong EIP-55 checksum. The package never imports them from
  `eth_abi` (`tests/test_abi_encoding.py` enforces it); an address packed by hand
  goes through its `address_bytes`. A leaf
- `chains.py` chain registry; `market_ids.py` `IporFusionMarkets`; `types.py`; `errors.py`
  defines every SDK exception class (`tests/test_error_hierarchy.py` pins it)
- `fusion_errors.py` — `FUSION_ERROR_SIGNATURES`, every custom error of the
  ipor-fusion contracts and their imports, registered by `errors.py` so reverts
  decode by name. `RETIRED_FUSION_ERROR_SIGNATURES` holds the errors that earlier
  ipor-fusion sources declare and the current one lacks, for older deployments;
  `errors.py` registers it too, and `tests/test_fusion_errors.py` fails on a
  selector the two tuples share. Generated, never edited by hand: `uv run python
  scripts/fusion_error_signatures.py ../ipor-fusion --source <commit>` (needs the
  checkout's `npm ci`). Regenerate only from a release commit: the retired tuple
  is built from the previous output and never shrinks, so an error that only a
  feature branch declares would stay in it for good
- `about.py` — package version, repository URL, CHANGELOG parsing (`fusion changelog`,
  `server_info`); `field_docs.py` — `DOCS`, the JSON field descriptions shared by CLI
  output and MCP models
- `substrates.py` — public per-market bytes32 substrate decoding (`decode_substrate`,
  `SubstrateInfo`, `format_market_label`, `market_name`; re-exported from `ipor_fusion`),
  used by the CLI, MCP and `readers/lending_health`
- `validation.py` — public vault validation (`validate_vault` fetches and validates;
  `validate_vault_state` is a pure function of a snapshot typed by the `VaultState`
  protocol):
  `VaultValidation` with ordered `Finding`s, an ok/warning/critical verdict, the
  `Reconciliation`, `Erc20Holdings` and lending health; `dependency_graph.py` holds the
  balance-graph checks
- `vault_data.py` — public vault read: `fetch_vault_data` → `VaultData` (with `FeeData`,
  `WithdrawManagerData`), `fetch_deployment_info`, cached `resolve_token_symbol` /
  `resolve_token_decimals`; it composes `vault_reads.py` (the degrade-to-``None``
  helpers), `vault_managers.py` (fee and WithdrawManager
  snapshots), `vault_positions.py` (Morpho/Aave position breakdowns and their token
  prices) and `vault_erc20.py` (the ERC20_VAULT_BALANCE holdings);
  `vault_info.py` — `build_vault_info_json(data)`, the `fusion vault info --json`
  document rendered from the snapshot, plus three inputs that are not chain state at
  its block: contract names through the injected `resolve_name` (Etherscan I/O on a
  pool), the deployment fields the caller writes into the snapshot from
  `fetch_deployment_info`, and `age_days` from the wall clock; typed block by block (`VaultInfoJson` and its nested
  TypedDicts), and `health_check_lists`; `explorer.py` Etherscan V2 (single endpoint, needs API key);
  `cache.py` the `ContractCache` protocol (`get`/`put` of immutable facts keyed
  `CacheKey(chain_id, address, field)`), `FileContractCache` (one JSON file, atomic
  replace, corrupt/unwritable degrades to memory) and `NullCache`; every SDK use goes
  through `cache_get`/`cache_put` (a failing cache is a miss, never an error) on
  `ctx.cache` (`Web3Context(cache=...)`, default `default_contract_cache()` under
  `$XDG_CACHE_HOME/ipor-fusion/`) or `get_contract_name(cache=...)`. Never cache an
  absence (no code, no answer): it can change at a later block.
  `preflight.py` — `preflight_execute`: an execute batch checked as its sender would
  send it (canCall, registered fuses, MARKET_ID, balance fuses, one eth_simulateV1
  run), `ExecutePreflight` and the `fusion vault preflight` document. A run without
  the simulation is a `simulation_skipped` warning. A successful run compares
  `totalAssets` before and after the batch: a drop past `max_total_assets_drop_bps`
  and a per-action rounding allowance (capped at 1 bps) is a `total_assets_dropped`
  warning, which a critical-only gate lets through. On HyperEVM a
  `HyperCorePrecompileFailed` revert is `simulation_inconclusive` only when one
  `eth_call` to a HyperCore precompile at the chain head answers; otherwise, and on
  every other chain, it is a critical `simulation_failed`;
  `registry.py` the ipor-abi address registry (`fetch_address_registry` →
  `AddressRegistry`, one raw-GitHub file per chain in `REGISTRY_CHAIN_IDS`, cached ten
  minutes in the process, for good at a commit ref) and the `fusion address` documents;
  `fuse_whitelist.py` the on-chain Fuse Whitelist (`IporFusionFuseWhitelistProxy`,
  resolved through `registry.py`): `read_market_fuses` / `read_fuse_entries` in
  Multicall3 batches, `check_fuses` + `fuse_whitelist_issues` (the warnings
  `validate_vault` and `preflight_execute` add, each naming the active
  replacement) and the `fusion fuse whitelist` document; `getFusesByMarketId`
  returns deprecated fuses too, so state is always read alongside; it reads the
  registry with a 5 s timeout and `stale_if_error`, since the check is optional;
  `readers/morpho_vault.py` (+ `morpho_vault_v2.py`, `morpho_vault_contracts.py`)
  `read_morpho_vault`: MetaMorpho V1 / Vault V2 from the chain; allocators,
  sentinels and V2 caps come from the vault's own events, read back at the
  block; `morpho_api.py` holds the snapshot dataclasses it returns, the cap
  id-data decoding and the deprecated GraphQL client (`fetch_market`,
  `fetch_vault`: Morpho retires the API on 2027-01-31; nothing else may call
  it). Its golden tests replay chain reads recorded at one block
  (`tests/_chain_recording.py`, `tests/fixtures/market_golden/chain/`);
  `market_info.py` — `build_morpho_blue_market_json`, `build_meta_morpho_json`, the
  `fusion market` JSON documents (`MorphoBlueMarketJson`, `MetaMorphoV1Json` /
  `MetaMorphoV2Json`). A JSON document is a TypedDict (`NotRequired` for a key only
  some entries carry), never `dict[str, Any]`; JSON parsed from the network or a
  caller enters as `object` / `Mapping[str, object]` and is narrowed with
  `isinstance`. These two modules skip `from __future__ import annotations`, so a
  TypedDict's `__optional_keys__` is right at run time.
  None of them imports `cli/` (`tests/test_sdk_layering.py`)
- `config/roles.py` — `Roles` IntEnum
- `core/` — `context` (`Web3Context`), `context_manager` (`ContextManager`), `contract` (`Call`, `ContractWrapper`),
  `multicall` (`Multicall3`), `logs` (`get_logs_adaptive`: every event scan pages
  `eth_getLogs` within the provider's caps from the contract's creation block, within a
  time and request budget, and raises `LogScanError` rather than return partial logs;
  `LogSource`: an optional index `Web3Context.get_logs` asks first for a topic0-only
  filter, falling back to the scan on `LogSourceUnavailable`;
  prefer a storage or view read over a scan, as `read_balance_fuses` and
  `read_withdraw_manager_address` do), `plasma_vault`, `access`, `withdraw_manager`, `rewards_manager`, `fee_manager`,
  `rpc` (`RpcClient`: the SDK's own JSON-RPC client, `Web3Context.rpc`; it
  serves only the methods the SDK calls and leaves transport failures as `requests`
  raises them), `rpc_types` (the shapes it takes and returns) and `rpc_codec` (its
  parameters and answers: any answer decodes or raises an `RpcError`;
  `tests/test_rpc_differential.py` compares both with web3 on the same bytes and lists
  every deliberate difference in `DEVIATIONS`),
  `simulation` (`VaultSimulator`, eth_simulateV1, `erc20_balance_slot` and ERC-20 balance
  overrides), `simulation_result` (the run's records, `SimulatedLog`, and the parsing
  of the node's response), `oracle`, `fusion_factory`,
  `external_state_executor` (NAV marks for market 50), `erc20`, `fuse_action`
  (`FuseAction`), `fuse` (the `Fuse` base, `StakeFuse`, the shared validators and
  substrate packers), `fuse_decoding` (`decode_execute_calldata`, `decode_fuse_action`,
  `fuse_classes_for`: an action back to the function its class encoded, from each
  class's `SIGNATURES`), `address` (`_validate_not_zero_address`). `core` imports neither
  `fuses` nor `crosschain` (`tests/test_sdk_layering.py`)
- `fuses/` — per-protocol fuse encoders (aave_v3, async_action, compound_v3,
  erc4626, euler_v2, external_state, fluid_instadapp, gearbox_v3, merkl, morpho, ramses_v2,
  uniswap_v3, universal); `events.py` (`extract_events`, `abi_value` and the raw-log
  event decoder both event families share), `external_state_event_decoding.py` and
  `hypercore_event_decoding.py` (the ExternalState and HyperCore event specs, classes
  and decoders; internal modules, the ExternalState names are exported from
  `ipor_fusion.fuses`, the HyperCore ones from `ipor_fusion.hypercore`), `hypercore.py`
  (the HyperCore fuses, market 55), `hypercore_pre_hooks.py` (the `PlasmaVault` call
  that wires their pre-hooks), `hyperlend.py` (the Hyperlend fuses and substrates,
  market 63, a preview; do not use the Aave V3 classes for them, see the README
  Hyperlend section);
  `base.py` re-exports the `core/fuse.py` base and validators,
  `FuseAction` and `ZERO_ADDRESS` (from `types`). A fuse is a value: equality and
  hash cover its class and every attribute it stores
- `crosschain/` — crosschain Plasma Vaults (executor on the hub chain, dispatcher at
  the same address on each spoke chain), split like the contracts: shared `messages`
  (`Command`, `MsgType`, envelopes), `logs` (`log_bytes` and the raw-log field
  helpers the decoders share), `contracts` (wrapper bases), `transport`
  (`CrosschainTransport` seam), `lane` (`CrosschainLane`: one executor/dispatcher pair
  driven without knowing its transport; it carries its transport's fuse classes and
  the keeper's attestation helpers), `discovery` (`discover_deployment` reads the
  market grants, `open_lane`/`open_lanes` build lanes; `LANES` is the transport →
  lane registry, the only place that knows every concrete lane), `errors` (the
  contracts' custom error signatures, registered so reverts decode by name),
  `simulation` (`CrosschainSimulator`, a relay over one `VaultSimulator` per chain
  that impersonates the endpoint/router on delivery and funds `SYNTHETIC_TOKEN_SOURCE`
  by a storage override where a chain names no token holder; test and dry-run
  tooling, not something a keeper needs), and one subpackage per transport, `stargate/` and
  `ccip/`, each with its wire codecs, executor/dispatcher/factory wrappers, transport
  and lane; `ccip/chainlink` reads Chainlink's Router, OnRamp, TokenAdminRegistry and
  token pool (`ccip_token_lane`: is there a lane, does the token travel on it);
  `ccip/quote` (`quote_ccip_native_fee`: the exact native fee of a send, from a
  simulation with the payer's balance at zero);
  `ccip/events` decodes the executor/dispatcher/factory events by topic (one
  registry, mirrored from the released contracts; earlier deployments' events
  are not decoded where their signatures differ);
  `ccip/chainlink` also wraps the 2.0 OffRamp, verifier resolver and committee verifier
  (`CcipOffRamp.execute` is the permissionless delivery) and `ccip/indexer` fetches a
  message's verifier result from Chainlink's public indexers and builds that
  `manual_execution` call.
  The market fuse encoders live in `crosschain/fuses/` (`base`, `stargate`, `ccip`),
  mirroring `contracts/fuses/crosschain/`; they build on `core/fuse.py`, so the
  dependency direction is `core` <- `crosschain` and `fuses/` holds no crosschain code
  (neither package imports the other). Names mirror the Solidity contracts and
  libraries. Adding a transport: a new subpackage, its encoders in `crosschain/fuses/`,
  one `LANES` entry and its probe in `discovery.detect_transport` (CCIP answers
  `transportKind()`, Stargate a non-zero `STARGATE_POOL()`). Layering: the encoders import the wire codecs and wrappers;
  lanes, discovery, transports and the simulator import the encoders.
  `ipor_fusion.crosschain` exports the whole surface (encoders, lanes, discovery,
  transports, simulator). A package `__init__` runs before its modules and the
  encoders import `ccip.contracts` / `stargate.layerzero`, so `.ccip` and `.stargate`
  export only what sits below the encoders: their codecs and wrappers, and for
  `.ccip` also the Chainlink readers (`ccip_token_lane`), the fee quote
  (`quote_ccip_native_fee`) and the indexer client (`fetch_verifier_result`,
  `manual_execution`). `tests/test_crosschain_layering.py` pins this:
  the SDK's module-level import graph, with the implicit package-`__init__` edges, is
  acyclic, and the crosschain package has no function-level or `TYPE_CHECKING`
  imports; never work around a cycle with a lazy import, move the module instead.
- `readers/` — read side: lending_health, oracle_mapping (with oracle_mapping_nodes
  and oracle_mapping_reader), position_manager, aave_v3, aave_v4, compound_v3, morpho,
  ramses_v2, uniswap_v3, unpriceable (middleware-priced tokens of granted substrates
  the oracle cannot price), hypercore and hypercore_outcome (HyperCore reads and
  transfer outcomes)
- `hypercore/` — the preview HyperCore names re-exported from `fuses/hypercore*.py`
  and `readers/hypercore*.py`; no code of its own
- `hyperlend/` — the preview Hyperlend names re-exported from `fuses/hyperlend.py`;
  no code of its own
- `cli/` — `main.py` root group; `changelog_cmd.py`, `config_cmd.py`, `market_cmd.py`,
  `vault_cmd.py` command orchestration over `vault_data` / `vault_info`; `options.py`
  the shared `--chain-id` / address param types and chain/provider resolution;
  text output in `vault_info_view.py` (`fusion vault info`), `vault_markets_view.py`
  (fuses, balance fuses, substrates, lending health) and `oracle_mapping_view.py`;
  `vault_health.py` renders the validation; `vault_rendering.py` pure formatting;
  `config_store.py` (XDG `~/.config/ipor-fusion/`)
- `mcp/` — `server.py` tools call the SDK directly (no subprocess); `models.py` pydantic output
- Entry points: `entry_cli.py`, `entry_mcp.py` via `[project.scripts]`

## SDK usage model

Two patterns explain most of the code; know both before writing SDK code
or examples.

- `Call[T]` (`core/contract.py`): every `ContractWrapper` method (one per
  Solidity function) returns a `Call` instead of executing. Construction and
  Call building are offline: a wrapper is its address (plus genuine contract
  parameters such as a legacy oracle's decimals) and holds no `Web3Context`;
  a `Call` holds `to`, `data`, output types and decoder, never a context.
  Execution takes the context as a required argument: `.call(ctx)` runs
  `eth_call` (at the context's, possibly pinned, block; `block=` overrides)
  and decodes to `T`; `.send(ctx)` signs and submits, returning a `TxReceipt`;
  `.build_transaction(ctx)` / `.estimate_gas(ctx)` preview without signing
  (default `"latest"`). `.calldata`, `.decode(raw)` and `.map(f)` stay
  offline. A `Call` without `output_types` (a write) raises on `.call(ctx)`.
  The same `Call` feeds `VaultSimulator.observe`, so reads, sends and
  simulations share one definition.
- A wrapper method that must execute to answer (storage, a log scan, a read
  that depends on another read) is named `read_*` and takes `ctx` first:
  `PlasmaVault.read_balance_fuses(ctx)`, `AccessManager.read_all_role_accounts(ctx)`,
  `MorphoReader.read_rates(ctx, id)`. Decide by the I/O a method performs, not
  by the class name; the prefix is reserved for that, so a method that builds
  a `Call` offline (`PlasmaVault.universal_read`) or a pure helper
  (`precompile_index_of`) never takes it. Resolvers that probe the chain to pick a wrapper
  (`price_oracle_middleware(ctx, a)`, `resolve_access_manager`,
  `ExternalStateExecutor.for_vault`) return context-free wrappers. Executors
  and orchestrators own their contexts: `Multicall3(ctx)`, `VaultSimulator`,
  `CrosschainSimulator`, `OracleMappingReader(ctx, oracle)` and
  `CrosschainLane` (`hub_ctx` for the executor, `spoke_ctx` for the
  dispatcher at the same address; its eager `read_hub_state()` and
  `read_observation()` run on the right one, and its Calls on whichever the
  caller picks). A context is pinned by copy, `ctx.at_block(n)`;
  `default_block` is read-only.
  A chain-dependent decode takes the chain explicitly
  (`ExternalStateExecutor.pending_proposals(account, chain_id=)`); a decoder
  never consults the executing context.
- Batch independent reads: `Multicall3(ctx).aggregate(calls)` (raises as
  `.call(ctx)` would) or `.try_aggregate(calls)` (``None`` per failed read) runs
  many `Call`s of one type in one `eth_call` at one block. Reads of different
  types go through `batch = Multicall3(ctx).batch()`: `batch.add(call)` returns a
  `BatchValue[T]` (raises from `batch.run()` as `.call(ctx)` would),
  `batch.try_add(call)` a `BatchValue[T | None]`, and after one `batch.run()`
  each `.value` keeps its type; never collect mixed reads in a `list[Call[Any]]`
  or unpack an `aggregate` of them. Every batch, re-run and no-Multicall fallback
  runs on its `ctx`. A loop of `.call(ctx)`s, or a thread pool of them, costs one
  round trip each; RPC latency, not decoding, is what makes the vault tooling slow.
- Fuses (`fuses/`) are stateless encoders: a method returns an immutable
  `FuseAction(fuse_address, calldata)` and touches no chain. `Fuse` builds it
  via `self._action_raw(solidity_signature, values)`; the shared `_validate_*`
  helpers raise before encoding (the HyperCore encoders add their own integer-width
  checks, `_validate_uint` / `_validate_positive_uint` in `fuses/hypercore.py`). `PlasmaVault.execute([actions])` runs the
  batch atomically.
- Pin reads, never mutate a shared context: `ctx.at_block(n)` is a copy whose
  reads (and `get_logs` upper bound) default to block ``n``; `Call.call(ctx, block=n)`
  pins one read.
- Simulate before sending: `VaultSimulator(rpc, vault=, alpha=)` batches
  `execute` and `observe` calls into one `eth_simulateV1` round trip, across
  blocks via `next_block`. `observe(call, label=)` returns a
  `SimulationObservation[T]`; after `run()` its `.value` is the typed read (it
  raises when the read reverted), from the latest run, so a crosschain relay
  round re-resolves it. Labels only name calls in `result.calls` and failures.
  Integration tests and examples use it instead of a local node.
- Amounts are raw on-chain integers; `types.py` `NewType`s (`Amount`, `Shares`,
  `MarketId`, ...) name the unit, and nothing scales by decimals except the exact
  boundary converters `parse_amount` / `format_amount` (and the `*_shares` pair):
  decimal text in, raw integer out, no float ever.
- Three address roles are nominal: `PlasmaVaultAddress`, `FuseAddress` and
  `AccessManagerAddress` (NewTypes of `ChecksumAddress`). Their wrappers, getters and
  records return them, so a vault, a fuse and an access manager cannot be passed for
  each other; `parse_*_address` brands raw input. Generic plumbing (`ContractWrapper`,
  `Call`, `Multicall3`, logs, storage, simulation overrides, ERC20 and account
  inputs, event emitters) and recognition boundaries (`resolve_access_manager`'s
  input) stay `ChecksumAddress`; external vaults (ERC4626, Euler, MetaMorpho) are not
  `PlasmaVaultAddress`.
- Ids and addresses are nominal in every signature: `ChainId`, `MarketId` (each
  `IporFusionMarkets` member is one), `RoleId | Roles`, `ChecksumAddress`;
  `HexAddress` only for the lowercase addresses decoded from substrates;
  `MorphoBlueMarketId` is always `0x` + 64 lowercase hex, built by
  `parse_morpho_market_id`. Raw input
  is parsed once at the boundary (click param types, MCP tools, the user config).
  `src/`, `examples/`, `scripts/` and `tests/typed_client/` are checked with
  `reportArgumentType` on, so a bare `int`/`str` passed for one fails pyright; the
  other tests keep it off and pass literals. The same roots turn on
  `reportMissingTypeArgument` and `reportUnknownParameterType`: spell every type
  argument (`tuple[int, str]` for a decoded ABI tuple, `Call[object]` where the
  result is ignored, `RawLog` for a raw log), never a bare generic.
- Addresses: fuse, factory and manager addresses per chain come from
  `ipor-abi` `addresses.json`; a fuse must be registered on the vault
  (`PlasmaVault.get_fuses()`) and its market granted substrates before an
  action can succeed.
- Adding a protocol: new module in `fuses/` whose classes list every Solidity
  function they encode in `SIGNATURES` (`tests/conftest.py` fails any call an
  encoder builds under test that its class does not declare; it cannot catch an
  extra or never-exercised entry), re-export from `fuses/__init__.py`
  and the top-level `__all__` (and both snapshots in `test_public_api.py`),
  encoding test in `test_fuse_encoding.py`, and a row in the README protocol
  table.
- Keeping `examples/` current: a change to public API, SDK behavior or
  defaults includes reading the examples for what it supersedes — hand-rolled
  code a new helper replaces, workarounds for a gap it closes, prose describing
  the old behavior, checks the SDK performs itself, hardcoded values it can
  discover — and updating them in the same PR. The example tests catch an
  example that breaks, not one that still works the old way. Authoring rules
  live in `examples/CONTRIBUTING.md`.

## Substrate decoders: source of truth

Sync `market_ids.py`, `config/roles.py` and the `substrates.py` registry from
the Solidity libraries above; add missing entries and carry over the substrate
type comments. Every new market id gets a decoder registration in the same
change, sourced from its Solidity substrate lib, never assumed. Every typed
decoder sets a `type_label` (enum name or a protocol tag like `EULER_VAULT`);
a label-less decode renders as a generic placeholder in every consumer.
Plain-address decoding only when the fuses check `isSubstrateAsAssetGranted`;
typed layouts get their own decoder with the enum labels carried over. A
market with no substrate semantics, or whose layout cannot be verified, stays
unregistered ON PURPOSE with its reason in `_UNREGISTERED_ON_PURPOSE` and
renders as a loud `no_decoder(NAME)` (e.g. LITE_PSM=48);
`test_every_market_has_a_decoder_or_a_reason` fails for a member that has
neither. Never default to
plain-address or guess a layout: a wrong decoder renders plausible-looking
garbage addresses that consumers act on, so it is worse than none (Aave V4,
id 49, is the documented case in `substrates.py`). `decode_substrate` handles
plain addresses (12 zero bytes) and typed substrates (11 zero bytes + type
byte, e.g. Ebisu ZAPPER/REGISTRY).

## CLI and MCP

`fusion address` (lookup, names, list; the ipor-abi registry through `registry.py`),
`fusion config` (set-provider, set-etherscan-key, show), `fusion fuse`
(whitelist; the on-chain Fuse Whitelist through `fuse_whitelist.py`), `fusion market`
(morpho-blue, meta-morpho), `fusion vault` (add, remove, list, info, validate,
role-accounts, oracle-mapping, preflight). `vault info` runs independent fetch pipelines
(vault/asset, fees, WithdrawManager, markets, roles) concurrently on a
`ThreadPoolExecutor`, each a short chain of `Multicall3` batches; keep new
reads inside a batch rather than adding per-call round trips. A `from_url` context
bounds requests in flight (`max_concurrent_requests`, default 8; an
`InFlightLimit` shares one bound across contexts) whatever the pool nesting, so a
new fan-out does not need its own limit. Contract names,
token symbols and decimals and deployment blocks are cached per chain in
`$XDG_CACHE_HOME/ipor-fusion/contract_cache.json` (`<chain>:<address>:<field>`
keys); tests redirect it with `monkeypatch.setenv("XDG_CACHE_HOME", ...)` or
inject a cache.

Every CLI command has an MCP tool (`fusion changelog` maps to `server_info`;
the rest share names). Read-only: `vault_info`, `vault_validate`, `vault_preflight`,
`vault_list`, `vault_role_accounts`, `vault_oracle_mapping`, `market_morpho_blue`,
`market_meta_morpho`, `address_lookup`, `address_names`, `address_list`,
`fuse_whitelist`, `config_show`, `server_info`. Mutating: `vault_add`,
`vault_remove`, `config_set_provider`, `config_set_etherscan_key`. Every new
CLI command gets a matching MCP tool with the same argument names; an optional
chain or block is `None` when omitted (`ChainArg`, `BlockArg`); a chain of
`0` is refused, a block of `0` reads as latest (clients fill optional integers
with `0`; genesis never holds a vault). Put every fact in its structured home:
the return shape is the Pydantic return type (it becomes `outputSchema`),
per-argument semantics go in `Annotated[..., Field(description=...)]`, closed
value sets are `Literal` enums. The docstring keeps only what has no
structured home: a one-line summary, behavioral notes, cost warnings. Do not
repeat schema content as prose; it drifts.

Fee wording in CLI output, JSON notes and MCP descriptions follows the labels
of the IPOR app's "Fees And Limits" table (a vault's page on app.ipor.io), one
name per concept and no synonyms, so a question phrased in the app's words
meets the same words here: Management Fee (`getManagementFeeData`), Performance
Fee (`getPerformanceFeeData`), Onboarding Contribution (FeeManager
`getDepositFee`), Offboarding Contribution for Scheduled Withdrawals
(WithdrawManager `getRequestFee`), Offboarding Contribution for Instant
Withdrawals (`getWithdrawFee`). JSON keys mirror the contracts, so a description
names the getter beside the label.

`mcp/models.py` forbids extra keys and stays the source of the published JSON
schema. A command whose CLI `--json` and MCP tool return the same data publish one
document: an SDK builder returns its TypedDict (`build_vault_info_json`,
`build_vault_validation_json`, the `fusion market` builders) and the tool
validates it into the mirroring model, never a second hand-built shape. Adding a
field to a document means adding it to its TypedDict, to the matching model (with
a default for back-compat) and to the `_full_vault_info_dict` fixture for vault
info;
`TestTypedDocumentsMirrorModels` in `test_mcp_models.py` holds every TypedDict to
its model block by block, a union block (`deployment`, `position_breakdown`,
`source_detail`) shape by shape. Every block is a model; a block whose optional keys
the producer omits is a `_Sparse` model, which dumps only the fields it was given,
so the key stays absent rather than null. `TestNestedBlocksDumpVerbatim` pins that
the typed blocks dump exactly what the producer wrote. The substrate entries stay
open-ended on both sides (`SubstrateEntryJson`, `dict[str, str | bool]`): each
decoder adds its own fields.

## Domain rules (verified against the contracts)

- `fetch_vault_data(ctx, vault, *, block=, lending=, metadata=)` is the snapshot:
  it resolves one block (``block``, else `ctx.default_block` with a tag or hash resolved to its
  number, else latest),
  runs every read on `ctx.at_block(block)` (log scans end there too) and returns
  everything validation and the ``vault info`` document need, so neither reads the
  chain. The chain is `ctx.chain_id`; ``lending=False`` skips lending health, the
  position breakdowns, their prices and the unpriceable check; ``metadata=False``
  (`validate_vault`'s default) skips the display metadata (`token_symbols`,
  `token_decimals`, the ERC20 holdings' symbols) but not the asset's symbol and
  decimals or the decimals valuation needs; ``metadata=True`` reads it in one cached
  Multicall3 batch that also names the ERC20 holdings. Add a new chain-state input to the snapshot, never a
  read inside a renderer or validator.
- PlasmaVault serves governance/view functions via `fallback()` delegatecall to
  PlasmaVaultBase, so Etherscan's ABI for the vault address omits callable
  view functions such as `getDependencyBalanceGraph`. An empty dependency graph
  means "unconfigured on-chain", not "missing function".
- Vaults deployed before the August 2024 audit (no `PLASMA_VAULT_BASE`, e.g.
  early Arbitrum USDC vaults) answer `getMarketSubstrates`, `getTotalSupplyCap`
  and `getPriceOracleMiddleware` with empty data and name the oracle getter
  `getPriceOracle()`. `fetch_vault_data` records them in
  `unimplemented_getters` (a health-check warning each) instead of failing; a
  required getter answering empty raises `UnsupportedVaultVersionError`.
- WithdrawManager: `request_fee` (scheduled exit) and `withdraw_fee` (instant
  exit) are mutually exclusive paths, never summed. `redeemFromRequest` charges
  no fee; the request already paid `request_fee`.
- The `ERC20_VAULT_BALANCE` dependency edge is required only for markets that
  touch non-underlying idle tokens (ERC20_VAULT_BALANCE substrates minus
  underlying). Single-asset optimizers legitimately omit it; idle underlying is
  already in `totalAssets` via ERC4626 base accounting.
- `ZeroBalanceFuse` markets are capabilities (swap, flash-loan,
  instant-withdrawal, admin) with structurally zero balance, not venues. They
  go in `zero_balance_fuses` and are not counted as liquidity markets.
- A validation input that cannot be read is never a silent `ok`: a lending
  position whose reads fail is an `UnreadableLendingMarket` (a `lending_health`
  warning), a failed lending-health or unpriceable-token read is named in
  `VaultData.failed_reads` (an `incomplete_read` warning). So is optional data the
  node did not answer (`_reported_call`): its `None` must not read as "the vault has
  none". Catch the chain and transport errors only.
- A node's refusal (a rate limit, an outage behind a gateway) is never a
  `ContractRevertError`: `rpc_codec` calls an error a revert only for revert data,
  code 3 or a text that says "revert", whatever else `data` holds. Anything else
  raises `RpcResponseError`.
- Reconciliation: `totalAssets = balance_fuses_sum + underlying_on_vault +
  rewards_manager_balance` (`PlasmaVault._getGrossTotalAssets` adds
  `IRewardsClaimManager.balanceOf()`, the vested rewards, when a manager is set;
  0 without one; a manager or balance that cannot be read is a
  `rewards_manager_balance` warning, and pre-rename vaults answer
  `getRewardsManagerAddress()`). Vaults built from contracts before ipor-fusion
  #475 (Feb 2026), the August 2024 audit generation included, return gross minus
  the unrealized management fee; later ones return gross. The deployed version
  is not readable, so the reconciliation decides by behavior: it nets the fee
  (`management_fee_netted`) when `totalAssets` equals `max(0, gross - fee)` and not
  `gross`, with gross built from the stored global market total
  (`PlasmaVault.read_stored_markets_total`, an ERC-7201 slot), never from the
  per-market caches.
  Never key it on the legacy-getter or pre-audit detection.
  Balance fuses already price non-underlying ERC20s (e.g. ERC20BalanceFuse
  values BOLD + BOLDUSDC-gauge in WETH terms). Never add all ERC20 values on
  top of balance fuse totals; that double-counts. `erc20_direct_total` in JSON
  output is informational only.
