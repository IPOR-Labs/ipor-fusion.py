# Vault examples

Canonical, runnable examples for working with IPOR Fusion vaults -- building and
configuring one from scratch, and one-shot operations on a vault (supply, withdraw,
claim, rebalance, inspect). They exist so a developer -- or a coding agent -- can
learn a real workflow from a single readable file, without reverse-engineering the
test suite.

They preview and simulate through `eth_simulateV1`; they never sign or broadcast a
transaction.

## Which example to start with

- [`simple_aave_v3_supply_base.py`](simple_aave_v3_supply_base.py) -- start
  here. Creates a vault on Base, bootstraps its roles, wires a single market
  (Aave V3 supply fuse + balance fuse), grants only the USDC substrate, verifies
  oracle coverage, deposits, and runs one alpha-driven supply.
- [`advanced_euler_v2_credit_market_base.py`](advanced_euler_v2_credit_market_base.py) --
  continue here. Composes four Euler V2 functional fuses (supply, collateral,
  controller, borrow) with the Euler balance fuse, grants two narrow typed
  substrates on one sub-account (cbETH usable as collateral, WETH as a borrow),
  and runs the full credit lifecycle: supply collateral, enable collateral and
  controller, borrow WETH, repay, then unwind (controller before collateral) and
  withdraw the collateral, reading the outstanding debt from the eVault's
  `debtOf` to confirm the position fully closed.
- [`advanced_compound_v3_institutional_usdc_ethereum.py`](advanced_compound_v3_institutional_usdc_ethereum.py) --
  the same lifecycle on one Comet (market 57, Ethereum). Pairs the supply and borrow
  fuses with the balance fuse, grants WETH as collateral and USDC as the borrow gate,
  values the borrowed USDC through the ERC20 market and a dependency edge, then
  supplies, borrows, repays part, lets interest accrue, repays in full and withdraws,
  confirming NAV at each step.
- [`advanced_euler_v2_looping_arbitrum.py`](advanced_euler_v2_looping_arbitrum.py) --
  builds a WBTC-denominated vault on Arbitrum and opens (but does not unwind) a
  leveraged Euler V2 position in one Morpho flash-loan callback: supply WBTC,
  borrow USDC, swap the USDC back to WBTC, and repay the flash loan. It demonstrates
  the four Euler functional fuses, typed swapper substrates and callback-handler
  configuration.
- [`external_state_margin_leg_base.py`](external_state_margin_leg_base.py) -- a
  vault whose capital leaves the chain. Wires the external-state market (50) with
  its operation and balance fuses, grants the typed substrates that market needs
  (asset, one permitted call, a balance account, two custodians, four guards),
  parks USDC at an off-chain venue through the per-vault executor, has two
  custodians propose and confirm the off-venue value, venue PnL included, so the
  NAV moves by that PnL,
  brings the margin home and releases it for a user's scheduled withdrawal, then
  demonstrates the executor rejecting a confirmation that does not match its
  proposal.
- [`timelocked_bootstrap_base.py`](timelocked_bootstrap_base.py) -- the roles
  of a fresh vault with production execution delays. It clones a vault on Base,
  grants ATOMIST, GUARDIAN and ALPHA to accounts of their own, FUSE_MANAGER to
  the ATOMIST account and UPDATE_MARKETS_BALANCES to ALPHA's. It sets the roles'
  minimal execution delays (floors), then raises the delays bottom-up:
  FUSE_MANAGER and ATOMIST to 3 days, OWNER to 14 days, last. Each grantor
  makes its grants before its own delay goes up, since a delayed grantor has to
  schedule every grant.
- [`timelocked_governance_arbitrum.py`](timelocked_governance_arbitrum.py) --
  a governance call under an execution delay. It is the only example that works
  on an existing vault instead of a fresh clone, since `read_call_plan` reads the
  live chain. It reads the ATOMIST's 3-day delay on an Arbitrum vault, asks
  `AccessManager.read_call_plan` how to get a supply-cap change through, sends the
  `schedule` it returns, shows the change reverting while the delay runs, and
  executes it once the delay has passed. A guardian then cancels a second
  scheduled change, which reverts when the ATOMIST sends it after the delay.
- [`crosschain_ccip_usdc_arbitrum_hyperevm.py`](crosschain_ccip_usdc_arbitrum_hyperevm.py) --
  a crosschain vault on the released CCIP contracts as they are deployed: an
  Arbitrum hub vault, a HyperEVM spoke vault and USDC over Chainlink CCIP. It
  configures the deployed (unconfigured) factory pair as its owner would --
  creation codes, asset, route, dispatcher deployment gas limit through the
  factory's 24 h timelock, the creator allowlist -- creates both vaults and the
  executor, wires the crosschain market (the four fuses, the executor and
  spoke-vault substrates, the NAV pre-hook), deploys the dispatcher through the
  factory's deployment ticket, then drives supply, two-key attestation, DEPOSIT,
  REDEEM, recall and claim. The crosschain SDK is a preview feature. It has
  extra prerequisites, listed below.
- [`hypercore_vault_official_deployment_hyperevm.py`](hypercore_vault_official_deployment_hyperevm.py) --
  a vault that is itself a Hyperliquid Core account (HyperCore, market 55; a
  preview feature). It builds its own vault rather than reading a live one, so
  that every fuse it runs is an official one: it clones a USDC vault from the
  official HyperEVM factory, wires the published
  HyperCore fuses, balance fuse and pre-hooks with narrow market-55 grants, reads
  the post-deployment checklist back, checks its constants against live Core
  metadata at head, and builds the Core leg (EVM -> Core bridge, spot -> xyz dex,
  an IOC order and its reduce-only close, dex -> spot, Core -> EVM) as unsigned
  `execute` calldata. Core execution is never simulated, and the HyperCore read
  precompiles do not run in `eth_simulateV1`: the default run stops before the
  Core leg. Its RPC-gated test runs the Core leg too, with the fuses recompiled
  from source against stand-in precompile answers (EVM acceptance only); it needs
  `HYPEREVM_PROVIDER_URL`, `IPOR_FUSION_HYPERCORE_SOURCE_DIR` (an ipor-fusion
  checkout at the release the deployment was built from) and `forge`, and skips
  without them, which is how pull-request CI runs it.

## Prerequisites

- The `ipor-fusion` package installed (or this repo's dev environment).
- An RPC URL per chain the example uses (Base, Arbitrum, HyperEVM) from an
  **archive node that implements `eth_simulateV1`** (Alchemy and other
  geth/reth-based providers do).

## Environment variables

- `BASE_PROVIDER_URL` (required) -- your Base archive RPC endpoint. Never commit it or
  share it; it embeds your provider key.
- `ARBITRUM_PROVIDER_URL` (required by the Arbitrum and crosschain examples) --
  your Arbitrum archive RPC endpoint. Never commit it or share it.
- `HYPEREVM_PROVIDER_URL` (required by the crosschain example) -- your HyperEVM
  archive RPC endpoint. Never commit it or share it.
- `CCIP_EXECUTOR_CREATION_CODE_FILE` and `CCIP_DISPATCHER_CREATION_CODE_FILE`
  (required by the crosschain example) -- files holding the hex creation code of
  `CcipCrosschainExecutor` and `CcipCrosschainDispatcher`, built with Foundry
  (`forge`) in a checkout of
  [ipor-fusion](https://github.com/IPOR-Labs/ipor-fusion) at the release commit
  the example pins (`RELEASE_COMMIT`), after `npm ci`. Run the example without
  them and it prints the two `forge inspect` commands, which link the deployed
  release libraries; it refuses codes whose hashes differ from the release's.

The crosschain example's own test (`tests/test_simulate_examples_crosschain.py`)
builds those codes itself, so it needs `ARBITRUM_PROVIDER_URL`,
`HYPEREVM_PROVIDER_URL`, `forge` and `IPOR_FUSION_CONTRACTS_DIR` -- that checkout
-- (plus `IPOR_FUSION_FOUNDRY_REMAPPINGS` when it has no `node_modules`). Pull
request CI supplies neither the HyperEVM RPC nor the checkout, so it skips there;
run it locally.

## Running

The shell snippets here assume a POSIX shell (bash or zsh); translate `export`
for others (`set -x VAR val` in fish, `$env:VAR = "val"` in PowerShell).

```bash
export BASE_PROVIDER_URL="https://base-mainnet.g.alchemy.com/v2/YOUR_KEY"
uv run python examples/simple_aave_v3_supply_base.py
```

The default run previews the deployment, prints the unsigned creation calldata
and an ordered transaction plan, executes the whole flow through `eth_simulateV1`
-- one batch, except where an example says otherwise -- and asserts the final
state. It signs and broadcasts nothing.

### Inspecting the calldata

Each example exposes pure builder functions (for instance
`unsigned_clone_calldata()` and `build_supply_action()`) that need no provider,
so you can import an example and inspect the exact bytes it would send. The
default run also logs the unsigned `clone(...)` creation calldata.

### Going to production

These examples only simulate; they never broadcast. To submit a flow on-chain, take
the `.calldata` each builder produces and sign it with your own signer -- a multisig,
hardware wallet, or key-management service. (`Call.send(ctx)` performs a direct send from a
configured signer, but a production deployment should not sign with a hot key.) Always
review production configuration independently before using it with real funds.

## Conventions

Every example follows a fixed set of conventions -- one-shot and simulation-only,
self-contained in a single file, with provenance-verified addresses, a deterministic
pinned block, fail-loud assertions, import-safety, and CI coverage. If you are
**writing or editing** an example, read [CONTRIBUTING.md](CONTRIBUTING.md) for the full
rules and the golden-standard structure.

## Scope

Each example is one-shot -- run it once, it performs its task and exits -- and narrow:
one coherent workflow, not a bundle of production concerns (fees, governance,
multi-market strategies). Long-running bots (loops, schedulers, watchers that poll and
act) live in
[`ipor-fusion-alpha-example`](https://github.com/IPOR-Labs/ipor-fusion-alpha-example),
not here. Always review production configuration independently before using it with
real funds. (Writing an example? The full scope rules are in
[CONTRIBUTING.md](CONTRIBUTING.md).)

## See also

- [Python SDK README](../README.md) -- install, quickstart, architecture.
- [ipor-fusion-alpha-example](https://github.com/IPOR-Labs/ipor-fusion-alpha-example) -- a runnable
  alpha-bot template for *long-running* vault operation (a loop/scheduler that watches and acts).
  One-shot actions -- including operations like withdraw or claim -- live here; a continuously
  running bot lives there.
- [IPOR deployments and ABIs](https://github.com/IPOR-Labs/ipor-abi) -- the
  source of provenance for every address used here.
- [IPOR Fusion documentation](https://ipor.io/docs/build-on-fusion)
  -- concepts referenced by the examples: access management, substrates, and the
  price oracle middleware.
