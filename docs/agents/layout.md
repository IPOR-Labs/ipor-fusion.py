# Module map (`src/ipor_fusion/`)

Read before adding, moving or searching for a module. Module rules (errors,
redaction, encoding, layering, caching) are in [AGENTS.md](../../AGENTS.md).

## Top level

- `redaction.py`: `redact_provider_urls`, the one redactor for exception text (CLI
  group and `main`, every MCP tool through `_RedactingFastMCP.call_tool`,
  `LogScanError` through `core/logs.py`), and `mask_provider_url`.
- `abi_signature.py`: `split_param_types`, the one splitter of a signature's
  parameter types (tuples stay whole). A leaf, so modules `core` imports (`errors`
  among them) can use it.
- `abi_encoding.py`: `encode`, `encode_packed`: `eth_abi` with a checksum-checking
  address encoder (`tests/test_abi_encoding.py`). A leaf.
- `timestamps.py`: `unix_to_iso`, the one rendering of a Unix time; `None` past the year 9999.
- `onchain_text.py`: strips control/invisible characters from, and bounds, text read
  from contracts.
- `chains.py` chain registry; `market_ids.py` `IporFusionMarkets`; `types.py`;
  `errors.py` every SDK exception (`tests/test_error_hierarchy.py`).
- `fusion_errors.py`: `FUSION_ERROR_SIGNATURES`, every custom error of the
  ipor-fusion contracts and their imports, registered by `errors.py` so reverts
  decode by name. `RETIRED_FUSION_ERROR_SIGNATURES`: errors earlier sources declare
  and current ones lack, for older deployments (also registered); `tests/test_fusion_errors.py` fails
  on a selector both tuples share. The retired tuple is built from the previous
  generator output.
- `about.py`: package version, repository URL, CHANGELOG parsing (`fusion
  changelog`, `server_info`). `field_docs.py`: `DOCS`, JSON field descriptions
  shared by CLI output and MCP models.
- `substrates.py`: per-market bytes32 substrate decoding (`decode_substrate`,
  `SubstrateInfo`, `format_market_label`, `market_name`; re-exported from
  `ipor_fusion`), used by CLI, MCP, `readers/lending_health`.
- `validation.py`: `validate_vault` fetches and validates; `validate_vault_state` is
  a pure function of a snapshot (`VaultState` protocol). `VaultValidation`: ordered
  `Finding`s, ok/warning/critical verdict, `Reconciliation`, `Erc20Holdings`, lending
  health. `dependency_graph.py`: balance-graph checks.
- `vault_data.py`: `fetch_vault_data` -> `VaultData` (with `FeeData`,
  `WithdrawManagerData`), `fetch_deployment_info`, cached `resolve_token_symbol` /
  `resolve_token_decimals`. Composes `vault_reads.py` (degrade-to-`None` helpers
  and the rewards manager balance rule), `vault_managers.py` (fee and
  WithdrawManager), `vault_positions.py` (Morpho/Aave position breakdowns and token
  prices), `vault_erc20.py` (ERC20_VAULT_BALANCE holdings).
- `vault_diff.py`: `fetch_vault_balance_diff`, the stored per-market balances, idle
  underlying, rewards and `totalAssets` at two blocks, with its own light reads
  instead of two snapshots. `fetch_transaction_balance_diff`: the same over a
  transaction's block, naming the block's other transactions in which the vault
  emitted an event.
- `vault_info.py`: `build_vault_info_json(data)`, the `fusion vault info --json`
  document, typed block by block (`VaultInfoJson` and nested TypedDicts), and
  `health_check_lists`. It renders the snapshot plus three inputs that are not chain
  state at its block: contract names via the injected `resolve_name` (Etherscan I/O
  on a pool), deployment fields the caller writes into the snapshot from
  `fetch_deployment_info`, and `age_days` from the wall clock.
  `build_vault_diff_json`: `VaultDiffJson`, one document for both results of
  `vault_diff.py`.
- `explorer.py`: Etherscan V2 (single endpoint, needs API key).
- `cache.py`: `ContractCache` protocol (`get`/`put` of immutable facts keyed
  `CacheKey(chain_id, address, field)`), `FileContractCache` (one JSON file, atomic
  replace, corrupt/unwritable degrades to memory), `NullCache`. SDK use goes through
  `cache_get`/`cache_put` on `ctx.cache` (`Web3Context(cache=...)`, default
  `default_contract_cache()` under `$XDG_CACHE_HOME/ipor-fusion/`) or
  `get_contract_name(cache=...)`.
- `preflight.py`: `preflight_execute` checks an execute batch as its sender would
  send it (canCall, registered fuses, MARKET_ID, balance fuses, one `eth_simulateV1`
  run): `ExecutePreflight`, the `fusion vault preflight` document.
  - Without simulation: `simulation_skipped` warning.
  - After a successful run, `totalAssets` before/after: a drop past
    `max_total_assets_drop_bps` plus a per-action rounding allowance (capped at
    1 bps) is a `total_assets_dropped` warning, which a critical-only gate lets
    through.
  - On HyperEVM a `HyperCorePrecompileFailed` revert is `simulation_inconclusive`
    only when an `eth_call` to a HyperCore precompile at chain head answers;
    otherwise, and on every other chain, critical `simulation_failed`.
- `registry.py`: ipor-abi address registry (`fetch_address_registry` ->
  `AddressRegistry`, one raw-GitHub file per chain in `REGISTRY_CHAIN_IDS`, cached
  ten minutes in-process, for good at a commit ref) and `fusion address` documents.
- `fuse_whitelist.py`: on-chain Fuse Whitelist (`IporFusionFuseWhitelistProxy`,
  resolved via `registry.py`): `read_market_fuses` / `read_fuse_entries` (Multicall3
  batches), `check_fuses` + `fuse_whitelist_issues` (warnings added by
  `validate_vault` and `preflight_execute`, naming the active replacement), the
  `fusion fuse whitelist` document. `getFusesByMarketId` returns deprecated fuses
  too, so state is always read alongside. Registry read: 5 s timeout and
  `stale_if_error`, since the check is optional.
- `readers/morpho_vault.py` (+ `morpho_vault_v2.py`, `morpho_vault_contracts.py`):
  `read_morpho_vault`, MetaMorpho V1 / Vault V2 from the chain; allocators,
  sentinels and V2 caps come from the vault's events, read back at the block.
- `morpho_api.py`: the snapshot dataclasses that reader returns, cap id-data
  decoding, and the deprecated GraphQL client (`fetch_market`, `fetch_vault`).
- `market_info.py`: `build_morpho_blue_market_json`, `build_meta_morpho_json`, the
  `fusion market` documents (`MorphoBlueMarketJson`, `MetaMorphoV1Json` /
  `MetaMorphoV2Json`). It and `vault_info.py` skip `from __future__ import
  annotations`, so a TypedDict's `__optional_keys__` is right at run time.

## config, core

- `config/roles.py`: `Roles` IntEnum.
- `core/`:
  - `context` (`Web3Context`), `context_manager` (`ContextManager`), `contract`
    (`Call`, `ContractWrapper`), `multicall` (`Multicall3`).
  - `logs` (`get_logs_adaptive`: every event scan pages `eth_getLogs` within the
    provider's caps from the contract's creation block, under a time and request
    budget; `LogSource`: optional index `Web3Context.get_logs` asks first for a
    topic0-only filter, falling back to the scan on `LogSourceUnavailable`). Storage
    or view reads instead of scans: see `read_balance_fuses`,
    `read_withdraw_manager_address`.
  - `plasma_vault`, `access`, `withdraw_manager`, `rewards_manager`, `fee_manager`,
    `oracle`, `fusion_factory`, `erc20`, `external_state_executor` (NAV marks for
    market 50).
  - `rpc` (`RpcClient`, `Web3Context.rpc`: serves only the methods the SDK calls,
    leaves transport failures as `requests` raises them), `rpc_types` (shapes in and
    out), `rpc_codec` (any answer decodes or raises an `RpcError`;
    `tests/test_rpc_differential.py` compares both with web3 on the same bytes and
    lists deliberate differences in `DEVIATIONS`).
  - `simulation` (`VaultSimulator`, `eth_simulateV1`, `erc20_balance_slot`, ERC-20
    balance overrides), `simulation_result` (run records, `SimulatedLog`, response
    parsing).
  - `fuse_action` (`FuseAction`), `fuse` (`Fuse` base, `StakeFuse`, shared
    validators, substrate packers), `fuse_decoding` (`decode_execute_calldata`,
    `decode_fuse_action`, `fuse_classes_for`: an action back to the function its
    class encoded, from each class's `SIGNATURES`), `address`
    (`_validate_not_zero_address`).

## fuses, readers

- `fuses/`: per-protocol encoders (aave_v3, async_action, compound_v3, erc4626,
  euler_v2, external_state, fluid_instadapp, gearbox_v3, merkl, morpho, ramses_v2,
  uniswap_v3, universal).
  - `events.py` (`extract_events`, `abi_value`, raw-log decoder shared by both event
    families), `external_state_event_decoding.py`, `hypercore_event_decoding.py`
    (specs, classes, decoders; internal modules, names exported from
    `ipor_fusion.fuses` and `ipor_fusion.hypercore` respectively).
  - `hypercore.py` (HyperCore fuses, market 55), `hypercore_pre_hooks.py` (the
    `PlasmaVault` call wiring their pre-hooks), `hyperlend.py` (Hyperlend fuses and
    substrates, market 63, preview; see README, Hyperlend).
  - `base.py` re-exports the `core/fuse.py` base and validators, `FuseAction`,
    `ZERO_ADDRESS` (from `types`). A fuse is a value: equality and hash cover its
    class and every stored attribute.
- `readers/`: lending_health, oracle_mapping (+ oracle_mapping_nodes,
  oracle_mapping_reader), position_manager, aave_v3, aave_v4, compound_v3, euler_v2,
  morpho, morpho_vault*, ramses_v2, uniswap_v3, unpriceable (middleware-priced tokens
  of granted substrates the oracle cannot price), hypercore and hypercore_outcome
  (HyperCore reads and transfer outcomes).
- `hypercore/`, `hyperlend/`: preview names re-exported from `fuses/hypercore*.py` +
  `readers/hypercore*.py`, and `fuses/hyperlend.py`; no code of their own.

## crosschain

Crosschain Plasma Vaults (executor on the hub chain, dispatcher at the same address
on each spoke), split like the contracts. Names mirror the Solidity contracts and
libraries.

- Shared: `messages` (`Command`, `MsgType`, envelopes), `logs` (`log_bytes`, raw-log
  field helpers), `contracts` (wrapper bases), `transport` (`CrosschainTransport`
  seam).
- `lane` (`CrosschainLane`: one executor/dispatcher pair driven without knowing its
  transport; carries its transport's fuse classes and the keeper's attestation
  helpers).
- `discovery` (`discover_deployment` reads market grants, `open_lane`/`open_lanes`
  build lanes; `LANES`, the transport -> lane registry, is the only place knowing
  every concrete lane).
- `errors` (contract custom error signatures, registered so reverts decode by name).
- `simulation` (`CrosschainSimulator`: relay over one `VaultSimulator` per chain,
  impersonating endpoint/router on delivery and funding `SYNTHETIC_TOKEN_SOURCE` by
  storage override where a chain names no token holder. Test and dry-run tooling, a
  keeper does not need it).
- `stargate/`, `ccip/`: per transport, wire codecs, executor/dispatcher/factory
  wrappers, transport, lane. In `ccip/`:
  - `chainlink`: Router, OnRamp, TokenAdminRegistry, token pool (`ccip_token_lane`:
    is there a lane, does the token travel on it), and the 2.0 OffRamp, verifier
    resolver, committee verifier (`CcipOffRamp.execute` is permissionless delivery).
  - `quote`: `quote_ccip_native_fee`, exact native fee of a send, from a simulation
    with the payer's balance at zero.
  - `events`: executor/dispatcher/factory events by topic, one registry mirrored from
    released contracts (earlier deployments' events with other signatures are not
    decoded).
  - `indexer`: fetches a message's verifier result from Chainlink's public indexers
    and builds the `manual_execution` call.
- `fuses/` (`base`, `stargate`, `ccip`): market fuse encoders, mirroring
  `contracts/fuses/crosschain/`, built on `core/fuse.py`: direction is `core` <-
  `crosschain`, and top-level `fuses/` holds no crosschain code.

Adding a transport: a new subpackage, encoders in `crosschain/fuses/`, one `LANES`
entry, a probe in `discovery.detect_transport` (CCIP answers `transportKind()`,
Stargate a non-zero `STARGATE_POOL()`).

Layering: encoders import wire codecs and wrappers; lanes, discovery, transports and
simulator import encoders. `ipor_fusion.crosschain` exports the whole surface. A
package `__init__` runs before its modules and encoders import `ccip.contracts` /
`stargate.layerzero`, so `.ccip` and `.stargate` export only what sits below the
encoders: codecs and wrappers, plus for `.ccip` the Chainlink readers
(`ccip_token_lane`), fee quote (`quote_ccip_native_fee`) and indexer client
(`fetch_verifier_result`, `manual_execution`). `tests/test_crosschain_layering.py`
pins that the SDK's module-level import graph, implicit package-`__init__` edges
included, is acyclic.

## cli, mcp, entry points

- `cli/`: `main.py` root group; `address_cmd.py`, `changelog_cmd.py`,
  `config_cmd.py`, `diff_cmd.py` (`fusion vault diff`), `fuse_cmd.py`,
  `market_cmd.py`, `preflight_cmd.py`, `vault_cmd.py` orchestrate over SDK
  modules; `options.py` shared `--chain-id` / address param types and
  chain/provider resolution; text output in
  `vault_info_view.py` (`fusion vault info`), `vault_markets_view.py` (fuses, balance
  fuses, substrates, lending health), `vault_diff_view.py` (a `VaultDiffJson`
  document), `oracle_mapping_view.py`; `vault_health.py` renders validation;
  `vault_rendering.py` pure formatting; `config_store.py` (XDG
  `~/.config/ipor-fusion/`).
- `mcp/`: `server.py` tools call the SDK directly (no subprocess); `models.py`
  pydantic output; `guide.py` exposes `ipor_fusion.guide` as resources and prompts.
- `entry_cli.py`, `entry_mcp.py` via `[project.scripts]`.
