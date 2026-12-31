# AGENTS.md

`ipor-fusion` is the Python SDK for IPOR Fusion Plasma Vaults: typed fuse
encoders, on-chain readers, a `fusion` CLI and a `fusion-mcp` MCP server on the
same SDK. Published to PyPI. A library and inspection tooling, not an automation
service.

Sibling repositories (referenced by name; clone paths vary):
- [ipor-fusion](https://github.com/IPOR-Labs/ipor-fusion): Solidity contracts, the source of truth for market ids, roles and substrates.
- [ipor-abi](https://github.com/IPOR-Labs/ipor-abi): deployed addresses and ABIs per chain (`mainnet/mainnet-<chain>-fusion/addresses.json`); look up fuse, factory and manager addresses there.
- [ipor-fusion-alpha-example](https://github.com/IPOR-Labs/ipor-fusion-alpha-example): end-to-end SDK usage patterns.

Protocol overview for agents: https://ipor.io/llms.txt (llms-full.txt inlines
the docs). Fetch it once when a session first needs protocol context and reuse
that copy; fetch again only when the user asks for current information, there is
evidence it changed, or a discrepancy must be re-verified. Not on every new turn,
nor for repository-local work.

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

Run format, check, pyright and pytest after every code change, as
`.github/workflows/python-build.yml` does. When ruff `C901` trips, extract
helpers, never suppress.

Read [docs/agents/testing.md](docs/agents/testing.md) before changing tests,
gates, golden output or live/simulation tests.

- Tool settings are pinned by `tests/test_tool_config.py`: loosening or
  tightening one is a reviewed snapshot change in the same PR. A suppression must
  name its rule and still suppress something.
- `tests/fixtures/collection_floor.json`: raise or lower it by hand in review,
  never with a script.
- Anything an MCP tool writes to stdout breaks the protocol for every client:
  logs and diagnostics go to stderr.
- Golden output: regenerate with `UPDATE_GOLDEN=1` only when the change is
  intended, and review the fixture diff.
- Live tests: skip only for an unavailable source; an exception from the SDK is a
  test failure, never a skip. Never print `.env` or a provider URL (they embed
  API keys): skip and fail messages carry the exception type only.

## Conventions

- Commits: conventional (angular) subjects with a scope (`feat(sdk):`,
  `fix(sdk):`, `refactor(sdk):`, `feat(cli):`, `feat(mcp):`, `test(sdk):`,
  `ci:`, `build:`, `chore:`, `docs:`), mandatory for every commit reaching
  `main`: `python-semantic-release` derives version, release notes and dev builds
  from them. Behavior shipped as `chore:`/`refactor:` gets no dev build and no
  release; a breaking change with neither `!` nor a `BREAKING CHANGE:` footer
  gets only a minor or patch bump. A revert takes the type of what it undoes
  (`fix(sdk): revert ...`); git's `Revert "..."` subject is rejected and invisible
  to versioning. A squash merge makes the PR title the subject, so same format
  (`commit-lint.yml` checks subjects and title).
- Never hand-bump `project.version`; the release workflow stamps it and re-locks
  `uv.lock`.
- A `!` subject requires a `BREAKING CHANGE: <what breaks, what to do instead>`
  footer; `NOTICE: <what the reader must do>` marks changes needing action.
  Neither reliably reaches the release notes, so anything a consumer must do also
  goes in the migration guide or README.
- Releases: stable by manual run of `release.yml`; a push to `main` with
  releasable commits publishes a dev build to PyPI. Read
  [docs/agents/releases.md](docs/agents/releases.md) before cutting a release,
  writing a breaking change or debugging version numbers.
- Preview features (`ipor_fusion.crosschain` with subpackages, `.hypercore`,
  `.hyperlend`) keep no backward compatibility: they follow the current official
  contracts only, and support for retired deployments (pilot executors and
  factories, canaries) is removed, not kept beside them. From 4.1, a breaking
  change confined to them ships as `feat`/`fix` without `!` or
  `BREAKING CHANGE:`, so it never forces a major release; anything it changes
  outside those packages (top level, `vault info` document, CLI, MCP) is breaking
  by the usual rules. 4.0 keeps its MIGRATION_4.md entries for them.
- This repository is public, and commit messages ship in `CHANGELOG.md` inside
  the wheel. No issue-tracker keys (`IL-` plus a number), internal hosts,
  dashboard links or private repository names in commits, branch names, PR text
  or code. `scripts/commit-check.sh` enforces this and the subject format: as git
  hooks (`uvx pre-commit install` installs `commit-msg` and staged-line checks; a
  clone that ran it before must run it again) and in `commit-lint.yml`. Built-in
  patterns cover only issue keys; the rest come from the `LEAK_PATTERNS` secret
  in CI and `~/.config/ipor/leak-patterns` locally, one extended regex per line.
- No AI attribution trailers or "generated with" lines in commits or PRs.
- Branch and open a PR; `main` only moves through PRs and the release workflow.
- Dependencies: `>=x,<next-major` ranges in `pyproject.toml`, resolved by
  `uv.lock`; `pyright` and `hypothesis` are pinned exactly. `certifi` is the
  deliberate exception (calendar-versioned; its floor only forces a CA bundle
  with recent revocations).
- `[tool.uv] exclude-newer = "14 days"` is the dependency age cutoff. A release
  fixing a critical vulnerability younger than that goes in through
  `exclude-newer-package` for that one package, with the advisory in the PR,
  never by dropping the cutoff. It does not cover everything (actions, images,
  `uvx`, ...): read [docs/agents/dependencies.md](docs/agents/dependencies.md)
  before adding or pinning a dependency, action or image.
- `RpcClient` is the JSON-RPC transport; the package never imports web3
  (`tests/test_sdk_layering.py`; a dev dependency the tests compare it with). A node method the SDK starts to need is
  added to `RpcClient`, with its answer in `tests/test_rpc_differential.py`.
- The library runs on `[project] dependencies` alone. `eth-account` is the
  `signer` extra, imported only when a context gets a private key
  (`tests/test_runtime_dependencies.py` blocks everything undeclared).
- English only, US spelling, in code, comments, docstrings and user-facing
  strings (`field_docs.py` ships as API documentation). Comments only for edge
  cases and non-obvious logic.
- The public API is `ipor_fusion.__all__`. Read
  [docs/agents/public-api.md](docs/agents/public-api.md) before adding, moving,
  renaming or removing a public name. Preview features export only from their
  own subpackages, never from the top level. Examples, the guide, the skill and
  `scripts/` import from `ipor_fusion`, a public subpackage or a public module,
  never an internal path. A removal or rename is a breaking change, except inside
  a preview package. The package is `py.typed`: public APIs stay fully annotated.

## Invariants that must change together

| Value | Where it lives |
|---|---|
| ruff version | `uv.lock` dev group and `rev` in `.pre-commit-config.yaml` |
| uv version | `version` of every `astral-sh/setup-uv` step in `.github/workflows/` and `pip install uv==` in `[tool.semantic_release] build_command`; `tests/test_dependency_cutoff.py` enforces one version |
| Python 3.12 runtime, 3.11 floor | `.python-version` + CI `python-version` default; `requires-python`, ruff `target-version`, pyright `pythonVersion` |
| `IporFusionMarkets`, `Roles` | `market_ids.py`, `config/roles.py` mirror `IporFusionMarkets.sol`, `Roles.sol` in `ipor-fusion/contracts/libraries/`; drift-gated by `tests/test_solidity_mirrors.py`: bump its pinned ref in the change that syncs the mirrors. An id from a contracts feature branch ahead of the ref goes in the test's `_AHEAD_OF_UPSTREAM` allowlist until the ref catches up |
| substrate decoders | `substrates.py` registry mirrors each market's `contracts/fuses/<protocol>/*SubstrateLib.sol` or `*FuseLib.sol` |
| `vault_info` / `fusion market` JSON shapes | builders and TypedDicts (`VaultInfoJson`, `MorphoBlueMarketJson`, `MetaMorphoV1Json` / `V2Json`) in `vault_info.py` / `market_info.py`, models in `mcp/models.py` (`extra="forbid"`, the published schema), the `_full_vault_info_dict` fixture in `test_mcp_models.py` |
| CLI command set | each CLI command has a tool in `mcp/server.py` with the same arguments (`changelog` maps to `server_info`; `--json` and display filters are CLI-only), enforced by `tests/test_cli_mcp_parity.py`; RPC-backed commands resolve chain and provider through `cli/config_store.resolve_chain_id` (`fusion address` reads no RPC: omitted chain means every registry chain) |

## Layout (`src/ipor_fusion/`)

Read [docs/agents/layout.md](docs/agents/layout.md) before adding, moving or
searching for a module.

- Top level: vault snapshot (`vault_data.py`, `vault_info.py`), `validation.py`,
  `preflight.py`, `substrates.py`, `market_ids.py`, `registry.py`,
  `fuse_whitelist.py`, `errors.py`.
- `core/` (context, calls, RPC, simulation), `config/` (roles), `fuses/`
  (encoders), `readers/`, `crosschain/`, `hypercore/` and `hyperlend/` (preview),
  `cli/`, `mcp/`; entry points `entry_cli.py`, `entry_mcp.py`.

Module rules:

- `errors.py` defines every SDK exception class. `fusion_errors.py` is generated,
  never edited by hand: `uv run python scripts/fusion_error_signatures.py
  ../ipor-fusion --source <commit>` (needs the checkout's `npm ci`), only from a
  release commit (the retired tuple never shrinks, so a feature-branch-only error
  would stay for good).
- Text carrying exception messages goes through `redaction.py`
  (`redact_provider_urls`); a new entry point must too.
- The package never imports `encode` / `encode_packed` from `eth_abi`: use
  `abi_encoding.py` (refuses a wrong EIP-55 checksum); an address packed by hand
  goes through its `address_bytes`.
- Layering: the SDK modules behind the CLI and MCP never import `cli/`;
  `core` imports neither `fuses` nor `crosschain`; `fuses` and `crosschain` do not
  import each other (`tests/test_sdk_layering.py`).
- `crosschain` has no function-level or `TYPE_CHECKING` imports; never work
  around a cycle with a lazy import, move the module.
- Event scans raise `LogScanError` rather than return partial logs; prefer a
  storage or view read over a scan.
- Never cache an absence (no code, no answer): it can change at a later block. A
  failing cache is a miss, never an error.
- The GraphQL client in `morpho_api.py` (`fetch_market`, `fetch_vault`) is
  deprecated, Morpho retires the API on 2027-01-31: nothing else may call it.
- A JSON document is a TypedDict (`NotRequired` for a key only some entries
  carry), never `dict[str, Any]`; JSON from the network or a caller enters as
  `object` / `Mapping[str, object]` and is narrowed with `isinstance`.
- Do not use the Aave V3 classes for Hyperlend (market 63).

## SDK usage model

Read [docs/agents/sdk-usage.md](docs/agents/sdk-usage.md) before writing SDK code
or examples (`Call[T]`, batching, simulation, nominal types).

- A `ContractWrapper` method returns a `Call` and does no I/O; wrappers and Calls
  hold no context, execution takes it as a required argument. A method that must
  execute to answer is named `read_*` and takes `ctx` first; the prefix is
  reserved for that.
- Pin reads, never mutate a shared context: `ctx.at_block(n)` is a copy. A
  chain-dependent decode takes the chain explicitly; a decoder never consults the
  executing context.
- Batch independent reads with `Multicall3` (mixed types via `batch()`); never
  collect mixed reads in a `list[Call[Any]]` or unpack an `aggregate` of them.
- Simulate before sending (`VaultSimulator`).
- Amounts are raw on-chain integers; nothing scales by decimals except
  `parse_amount` / `format_amount` (and the `*_shares` pair), no float ever.
- Ids and addresses are nominal types, parsed once at the boundary; spell every
  type argument, never a bare generic.
- A fuse must be registered on the vault (`PlasmaVault.get_fuses()`) and its
  market granted substrates before an action can succeed.
- Adding a protocol: new module in `fuses/` whose classes list every Solidity
  function they encode in `SIGNATURES` (tests fail an undeclared call, but cannot
  catch an extra or never-exercised entry), re-export from `fuses/__init__.py`
  and top-level `__all__` (and both snapshots in `test_public_api.py`), encoding
  test in `test_fuse_encoding.py`, a row in the README protocol table.
- A change to public API, SDK behavior or defaults includes reading `examples/`
  for what it supersedes (hand-rolled code a helper replaces, workarounds, prose
  describing old behavior, checks the SDK now performs, hardcoded values it can
  discover) and updating them in the same PR: tests catch a broken example, not
  one working the old way. Authoring rules: `examples/CONTRIBUTING.md`.

## Substrate decoders: source of truth

- Sync `market_ids.py`, `config/roles.py` and the `substrates.py` registry from
  the Solidity libraries above; add missing entries and carry over the substrate
  type comments. Every new market id gets a decoder registration in the same
  change, sourced from its Solidity substrate lib, never assumed.
- Every typed decoder sets a `type_label` (enum name or protocol tag like
  `EULER_VAULT`); a label-less decode renders as a generic placeholder everywhere.
- Plain-address decoding only when the fuses check `isSubstrateAsAssetGranted`;
  typed layouts get their own decoder with the enum labels carried over.
- A market with no substrate semantics, or an unverifiable layout, stays
  unregistered ON PURPOSE with its reason in `_UNREGISTERED_ON_PURPOSE` and
  renders as a loud `no_decoder(NAME)` (e.g. LITE_PSM=48);
  `test_every_market_has_a_decoder_or_a_reason` fails for a member with neither.
- Never default to plain-address or guess a layout: a wrong decoder renders
  plausible garbage addresses that consumers act on, worse than none (an earlier
  Aave V4 draft did, see `substrates.py`, id 49).
- `decode_substrate(raw, market_id)` uses that market's decoder; without a market
  it returns raw hex. A plain address has 12 zero bytes; a type-byte-plus-address
  layout has 11 (e.g. Ebisu ZAPPER/REGISTRY).

## CLI and MCP

Read [docs/agents/cli-mcp.md](docs/agents/cli-mcp.md) before adding or changing a
command, MCP tool, JSON document or fee wording.

- Every CLI command has an MCP tool with the same argument names (`fusion
  changelog` maps to `server_info`, the rest share names). An optional chain or
  block is `None` when omitted; a chain of `0` is refused, a block of `0` reads
  as latest. Mutating: `vault_add`, `vault_remove`, `config_set_provider`,
  `config_set_etherscan_key`; the rest are read-only.
- `vault info`: keep new reads inside a `Multicall3` batch, not per-call round
  trips.
- Tool schema facts live in the Pydantic return type, `Field(description=...)`
  and `Literal` enums; do not repeat them as docstring prose.
- Fee wording in CLI output, JSON notes and MCP descriptions uses the IPOR app's
  "Fees And Limits" labels, one name per concept, no synonyms.
- `mcp/models.py` forbids extra keys. CLI `--json` and the MCP tool publish one
  document built by the SDK, never a second hand-built shape. A new field goes in
  its TypedDict, the matching model (with a default, for back-compat) and, for vault info, the
  `_full_vault_info_dict` fixture.

## Domain rules (verified against the contracts)

- `fetch_vault_data(ctx, vault, *, block=, lending=, metadata=)` is the snapshot:
  one resolved block (`block`, else `ctx.default_block` with a tag or hash
  resolved to its number, else latest), every read and log scan on
  `ctx.at_block(block)`, returning all that validation and `vault info` need, so
  neither reads the chain. Chain is `ctx.chain_id`. `lending=False` skips lending
  health, position breakdowns, their prices and the unpriceable check;
  `metadata=False` (`validate_vault`'s default) skips display metadata
  (`token_symbols`, `token_decimals`, ERC20 holding symbols), not the asset's
  symbol and decimals or those valuation needs; `metadata=True` reads it in one
  cached Multicall3 batch. `event_scans=False` (`validate_vault`) skips the log
  scans (role holders, pending withdrawal requests), leaving them `None`. Add a
  new chain-state input to the snapshot, never a
  read inside a renderer or validator.
- PlasmaVault serves governance/view functions via `fallback()` delegatecall to
  PlasmaVaultBase, so Etherscan's ABI for the vault address omits callable views
  such as `getDependencyBalanceGraph`. An empty dependency graph means
  "unconfigured on-chain", not "missing function".
- Vaults deployed before the August 2024 audit (no `PLASMA_VAULT_BASE`, e.g.
  early Arbitrum USDC vaults) answer `getMarketSubstrates`, `getTotalSupplyCap`
  and `getPriceOracleMiddleware` with empty data and name the oracle getter
  `getPriceOracle()`. `fetch_vault_data` records them in `unimplemented_getters`
  (a health-check warning each); a required getter answering empty raises
  `UnsupportedVaultVersionError`.
- WithdrawManager: `request_fee` (scheduled exit) and `withdraw_fee` (instant
  exit) are mutually exclusive paths, never summed. `redeemFromRequest` charges
  no fee; the request already paid `request_fee`.
- The `ERC20_VAULT_BALANCE` dependency edge is required only for markets touching
  non-underlying idle tokens (ERC20_VAULT_BALANCE substrates minus underlying).
  Single-asset optimizers legitimately omit it; idle underlying is already in
  `totalAssets` via ERC4626 base accounting.
- `ZeroBalanceFuse` markets are capabilities (swap, flash-loan,
  instant-withdrawal, admin) with structurally zero balance, not venues. They go
  in `zero_balance_fuses` and are not counted as liquidity markets.
- A validation input that cannot be read is never a silent `ok`: a lending
  position whose reads fail is an `UnreadableLendingMarket` (`lending_health`
  warning); a failed lending-health or unpriceable-token read is named in
  `VaultData.failed_reads` (`incomplete_read` warning), as is optional data the
  node did not answer (`_reported_call`): its `None` must not read as "the vault
  has none". Catch chain and transport errors only.
- A node's refusal (rate limit, outage behind a gateway) is never a
  `ContractRevertError`: `rpc_codec` calls an error a revert only for revert
  data, code 3 or a text saying "revert", whatever else `data` holds. Anything
  else raises `RpcResponseError`.
- Reconciliation: `totalAssets = balance_fuses_sum + underlying_on_vault +
  rewards_manager_balance` (`PlasmaVault._getGrossTotalAssets` adds
  `IRewardsClaimManager.balanceOf()`, the vested rewards, when a manager is set;
  0 without one; an unreadable manager or balance is a `rewards_manager_balance`
  warning; pre-rename vaults answer `getRewardsManagerAddress()`). Vaults built
  from contracts before ipor-fusion #475 (Feb 2026), the August 2024 audit
  generation included, return gross minus the unrealized management fee; later
  ones return gross. The version is not readable, so reconciliation decides by
  behavior: it nets the fee (`management_fee_netted`) when `totalAssets` equals
  `max(0, gross - fee)` and not `gross`, with gross built from the stored global
  market total (`PlasmaVault.read_stored_markets_total`, an ERC-7201 slot), never
  from the per-market caches. Never key it on legacy-getter or pre-audit
  detection.
- Balance fuses already price non-underlying ERC20s (e.g. ERC20BalanceFuse values
  BOLD + BOLDUSDC-gauge in WETH terms). Never add all ERC20 values on top of
  balance fuse totals; that double-counts. `erc20_direct_total` in JSON output is
  informational only.
