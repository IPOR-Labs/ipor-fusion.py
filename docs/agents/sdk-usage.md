# SDK usage model

Read before writing SDK code or examples. The rules are in
[AGENTS.md](../../AGENTS.md).

## Call[T] (`core/contract.py`)

- Every `ContractWrapper` method (one per Solidity function) returns a `Call`.
  Construction is offline: a wrapper is its address (plus genuine contract
  parameters such as a legacy oracle's decimals); a `Call` holds `to`, `data`,
  output types and decoder.
- `.call(ctx)`: `eth_call` at the context's (possibly pinned) block, `block=`
  overrides, decodes to `T`. `.send(ctx)`: signs and submits, returns an
  `RpcReceipt`. `.build_transaction(ctx)` / `.estimate_gas(ctx)`: preview without
  signing (default `"latest"`). `.calldata`, `.decode(raw)`, `.map(f)` stay offline.
  A `Call` without `output_types` (a write) raises on `.call(ctx)`.
- The same `Call` feeds `VaultSimulator.observe`: reads, sends and simulations share
  one definition.

## read_* methods and context owners

- What must execute to answer (storage, log scan, a read depending on a read):
  `PlasmaVault.read_balance_fuses(ctx)`,
  `AccessManager.read_all_role_accounts(ctx)`, `MorphoReader.read_rates(ctx, id)`.
  Decide by the I/O performed, not the class name: an offline `Call` builder
  (`PlasmaVault.universal_read`) or pure helper (`precompile_index_of`) never takes
  the prefix.
- Resolvers that probe the chain to pick a wrapper (`price_oracle_middleware(ctx, a)`,
  `resolve_access_manager`, `ExternalStateExecutor.for_vault`) return context-free
  wrappers.
- Executors and orchestrators own contexts: `Multicall3(ctx)`, `VaultSimulator`,
  `CrosschainSimulator`, `OracleMappingReader(ctx, oracle)`, `CrosschainLane`
  (`hub_ctx` for the executor, `spoke_ctx` for the dispatcher at the same address;
  eager `read_hub_state()` / `read_observation()` run on the right one, its Calls on
  whichever the caller picks).
- `default_block` is read-only. `ctx.at_block(n)` copies; reads and the `get_logs`
  upper bound default to `n`; `Call.call(ctx, block=n)` pins one read.
- Explicit chain example: `ExternalStateExecutor.pending_proposals(account,
  chain_id=)`.

## Batching

- One type: `Multicall3(ctx).aggregate(calls)` (raises as `.call(ctx)` would) or
  `.try_aggregate(calls)` (`None` per failed read): many Calls, one `eth_call`, one
  block.
- Mixed types: `batch = Multicall3(ctx).batch()`; `batch.add(call)` returns
  `BatchValue[T]` (raises from `batch.run()`), `batch.try_add(call)`
  `BatchValue[T | None]`; after one `batch.run()` each `.value` keeps its type.
- Every batch, re-run and no-Multicall fallback runs on its `ctx`. A loop or thread
  pool of `.call(ctx)`s costs a round trip each; RPC latency, not decoding, makes the
  vault tooling slow.

## Fuses

Stateless encoders: a method returns an immutable `FuseAction(fuse_address,
calldata)`, touching no chain. `Fuse` builds it with
`self._action_raw(solidity_signature, values)`; shared `_validate_*` helpers raise
before encoding (HyperCore adds integer-width checks, `_validate_uint` /
`_validate_positive_uint` in `fuses/hypercore.py`). `PlasmaVault.execute([actions])`
runs the batch atomically.

## Simulation

`VaultSimulator(rpc, vault=, alpha=)` batches `execute` and `observe` calls into one
`eth_simulateV1` round trip, across blocks via `next_block`. `observe(call, label=)`
returns `SimulationObservation[T]`; after `run()`, `.value` is the typed read (raises
if it reverted) from the latest run, so a crosschain relay round re-resolves it.
Labels only name calls in `result.calls` and failures. Integration tests and examples
use this instead of a local node.

## Nominal types

- Units: `types.py` `NewType`s (`Amount`, `Shares`, `MarketId`, ...). Boundary
  converters: decimal text in, raw integer out.
- `PlasmaVaultAddress`, `FuseAddress`, `AccessManagerAddress` (NewTypes of
  `ChecksumAddress`): wrappers, getters and records return them, so they cannot be
  passed for each other; `parse_*_address` brands raw input. Generic plumbing
  (`ContractWrapper`, `Call`, `Multicall3`, logs, storage, simulation overrides,
  ERC20 and account inputs, event emitters) and recognition boundaries
  (`resolve_access_manager`'s input) stay `ChecksumAddress`; external vaults
  (ERC4626, Euler, MetaMorpho) are not `PlasmaVaultAddress`.
- `ChainId`, `MarketId` (each `IporFusionMarkets` member is one), `RoleId | Roles`,
  `ChecksumAddress` in every signature; `HexAddress` only for lowercase addresses
  decoded from substrates; `MorphoBlueMarketId` is `0x` + 64 lowercase hex, from
  `parse_morpho_market_id`.
- Raw input is parsed at the boundary (click param types, MCP tools, user config).
  `src/`, `examples/`, `scripts/`, `tests/typed_client/` have `reportArgumentType`
  on, so a bare `int`/`str` for a nominal type fails pyright; other tests keep it off
  and pass literals. The same roots turn on `reportMissingTypeArgument` and
  `reportUnknownParameterType` (`tuple[int, str]` for a decoded ABI tuple,
  `Call[object]` for an ignored result, `RawLog` for a raw log).
