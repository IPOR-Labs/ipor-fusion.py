<p align="center">
    <img height="80px" width="80px" src="https://ipor.io/images/ipor-fusion.svg" alt="IPOR Fusion Python SDK"/>
    <h1 align="center">IPOR Fusion Python SDK</h1>
</p>

`ipor_fusion` is the official Python SDK for **IPOR Fusion Plasma Vaults** — typed abstractions for DeFi protocol interactions on EVM chains through a fuse adapter pattern.

Maintained by <a href="https://ipor.io">IPOR Labs AG</a>.

> **Preview, not production:** the crosschain market (54: Stargate and CCIP executors,
> dispatchers, lanes, fuses), the HyperCore market (55: fuses, readers, events) and the
> Hyperlend market (63: fuses and substrates) are under active development. For the
> crosschain and HyperCore markets the SDK follows their official deployment listed in
> ipor-abi (the 2026-10-21 contracts release for crosschain, the 2026-11-19 one for
> HyperCore) and nothing earlier. The Hyperlend market follows the public contracts only;
> its fuses are whitelisted on HyperEVM. Their interfaces may change or be removed between
> minor versions, with no backward compatibility. Route no production capital through them.
> Everything else in the package is production. `server_info` and `fusion changelog`
> list the same status (`PREVIEW_FEATURES`).

[Documentation](https://ipor.io/docs/build-on-fusion) · [SDK docs](https://ipor.io/docs/build-on-fusion/alpha/sdk) · [llms.txt for AI agents](https://ipor.io/llms.txt) · [Hosted MCP server](https://mcp.ipor.io/mcp) · [Example bot](https://github.com/IPOR-Labs/ipor-fusion-alpha-example) · [Contracts](https://github.com/IPOR-Labs/ipor-fusion) · [Security policy](https://github.com/IPOR-Labs/ipor-fusion.py/blob/main/SECURITY.md)

<table>
  <tr>
    <td><strong>Workflow</strong></td>
    <td>
        <a href="https://github.com/IPOR-Labs/ipor-fusion.py/actions/workflows/ci.yml">
            <img src="https://github.com/IPOR-Labs/ipor-fusion.py/actions/workflows/ci.yml/badge.svg" alt="CI">
        </a>
        <a href="https://github.com/IPOR-Labs/ipor-fusion.py/actions/workflows/cd.yml">
            <img src="https://github.com/IPOR-Labs/ipor-fusion.py/actions/workflows/cd.yml/badge.svg" alt="CD">
        </a>
        <a href="https://github.com/IPOR-Labs/ipor-fusion.py/actions/workflows/release.yml">
            <img src="https://github.com/IPOR-Labs/ipor-fusion.py/actions/workflows/release.yml/badge.svg"
alt="Release">
        </a>
    </td>
  </tr>
  <tr>
    <td><strong>Social</strong></td>
    <td>
        <a href="https://discord.com/invite/bSKzq6UMJ3">
            <img alt="Chat on Discord" src="https://img.shields.io/discord/832532271734587423?logo=discord&logoColor=white">
        </a>
        <a href="https://x.com/ipor_io">
            <img alt="X (formerly Twitter) URL" src="https://img.shields.io/twitter/url?url=https%3A%2F%2Fx.com%2Fipor_io&style=flat&logo=x&label=%40ipor_io&color=green">
        </a>
        <a href="https://t.me/IPOR_official_broadcast">
            <img alt="IPOR Official Broadcast" src="https://img.shields.io/badge/-t?logo=telegram&logoColor=white&logoSize=%3D&label=ipor">
        </a>
    </td>
  </tr>
  <tr>
    <td><strong>Code</strong></td>
    <td>
        <a href="https://pypi.org/project/ipor-fusion/">
            <img alt="PyPI version" src="https://img.shields.io/pypi/v/ipor-fusion?color=blue">
        </a>
        <a href="https://github.com/IPOR-Labs/ipor-fusion.py/blob/main/LICENSE">
            <img alt="GitHub License" src="https://img.shields.io/github/license/IPOR-Labs/ipor-fusion.py?color=blue">
        </a>
        <a href="https://pypi.org/project/ipor-fusion/">
            <img alt="Python Version" src="https://img.shields.io/pypi/pyversions/ipor-fusion">
        </a>
        <a href="https://github.com/IPOR-Labs/ipor-fusion.py/blob/main/pyproject.toml">
            <img alt="Linter: Ruff" src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json">
        </a>
        <a href="https://deepwiki.com/IPOR-Labs/ipor-fusion.py">
            <img alt="DeepWiki" src="https://img.shields.io/badge/DeepWiki-IPOR--Labs%2Fipor--fusion.py-blue.svg?logo=data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAACwAAAAyCAYAAAAnWDnqAAAAAXNSR0IArs4c6QAAA05JREFUaEPtmUtyEzEQhtWTQyQLHNak2AB7ZnyXZMEjXMGeK/AIi+QuHrMnbChYY7MIh8g01fJoopFb0uhhEqqcbWTp06/uv1saEDv4O3n3dV60RfP947Mm9/SQc0ICFQgzfc4CYZoTPAswgSJCCUJUnAAoRHOAUOcATwbmVLWdGoH//PB8mnKqScAhsD0kYP3j/Yt5LPQe2KvcXmGvRHcDnpxfL2zOYJ1mFwrryWTz0advv1Ut4CJgf5uhDuDj5eUcAUoahrdY/56ebRWeraTjMt/00Sh3UDtjgHtQNHwcRGOC98BJEAEymycmYcWwOprTgcB6VZ5JK5TAJ+fXGLBm3FDAmn6oPPjR4rKCAoJCal2eAiQp2x0vxTPB3ALO2CRkwmDy5WohzBDwSEFKRwPbknEggCPB/imwrycgxX2NzoMCHhPkDwqYMr9tRcP5qNrMZHkVnOjRMWwLCcr8ohBVb1OMjxLwGCvjTikrsBOiA6fNyCrm8V1rP93iVPpwaE+gO0SsWmPiXB+jikdf6SizrT5qKasx5j8ABbHpFTx+vFXp9EnYQmLx02h1QTTrl6eDqxLnGjporxl3NL3agEvXdT0WmEost648sQOYAeJS9Q7bfUVoMGnjo4AZdUMQku50McDcMWcBPvr0SzbTAFDfvJqwLzgxwATnCgnp4wDl6Aa+Ax283gghmj+vj7feE2KBBRMW3FzOpLOADl0Isb5587h/U4gGvkt5v60Z1VLG8BhYjbzRwyQZemwAd6cCR5/XFWLYZRIMpX39AR0tjaGGiGzLVyhse5C9RKC6ai42ppWPKiBagOvaYk8lO7DajerabOZP46Lby5wKjw1HCRx7p9sVMOWGzb/vA1hwiWc6jm3MvQDTogQkiqIhJV0nBQBTU+3okKCFDy9WwferkHjtxib7t3xIUQtHxnIwtx4mpg26/HfwVNVDb4oI9RHmx5WGelRVlrtiw43zboCLaxv46AZeB3IlTkwouebTr1y2NjSpHz68WNFjHvupy3q8TFn3Hos2IAk4Ju5dCo8B3wP7VPr/FGaKiG+T+v+TQqIrOqMTL1VdWV1DdmcbO8KXBz6esmYWYKPwDL5b5FA1a0hwapHiom0r/cKaoqr+27/XcrS5UwSMbQAAAABJRU5ErkJggg==">
        </a>
    </td>
  </tr>
</table>

> **Which version is this?** This README describes the version it ships with. The
> repository page on GitHub shows `main`, which can be ahead of the latest release,
> so a snippet copied from there may not run on the version you installed. The
> README of an installed version is on that version's PyPI page,
> `https://pypi.org/project/ipor-fusion/<version>/` (`pip show ipor-fusion` prints
> the version), and in the installed package:
> `python -c "from importlib.metadata import metadata; print(metadata('ipor-fusion')['Description'])"`.

> **Upgrading from 4.x?** 5.0 replaces web3 with the SDK's own `RpcClient`:
> `ctx.web3` is `ctx.rpc`, and an `except` clause that names a web3 exception no
> longer catches anything the SDK raises. A `private_key` needs the `signer` extra. See
> [MIGRATION_5.md](https://github.com/IPOR-Labs/ipor-fusion.py/blob/main/MIGRATION_5.md).

> **Upgrading from 3.x?** 4.0 breaks 3.x SDK code at run time: wrappers are
> built from an address alone and every execution takes the context
> (`.call(ctx)`, `.send(ctx)`), chain-reading methods are `read_*(ctx, ...)`, the
> vault read is one pinned snapshot, and several modules and names moved. A 3.x call
> such as `PlasmaVault(ctx, address)` fails only when it runs, so a broad
> `except Exception` can hide it. Follow the ordered checklist in
> [MIGRATION_4.md, *Start here*](https://github.com/IPOR-Labs/ipor-fusion.py/blob/main/MIGRATION_4.md#start-here).

## Quickstart

### Install

```bash
pip install 'ipor-fusion[signer]'
```

The `signer` extra installs `eth-account`, which signs with a private key. Reading,
simulating and building calldata or transactions for an external signer need only
`pip install ipor-fusion`.

### Connect and execute

```python
from ipor_fusion import (
    AaveV3SupplyFuse,
    Amount,
    PlasmaVault,
    Web3Context,
    parse_checksum_address,
    parse_fuse_address,
    parse_plasma_vault_address,
)

# 1. Create a Web3 context with your provider and private key
ctx = Web3Context.from_url(
    url="https://arb-mainnet.g.alchemy.com/v2/YOUR_KEY",
    private_key="0x...",
)

# 2. Wrap the PlasmaVault contract (an address only; contexts are passed at execution)
vault = PlasmaVault(parse_plasma_vault_address("0xVAULT_ADDRESS"))

# 3. Build a fuse action (e.g. supply USDC to Aave V3)
fuse = AaveV3SupplyFuse(parse_fuse_address("0xFUSE_ADDRESS"))
action = fuse.supply(
    asset=parse_checksum_address("0xUSDC_ADDRESS"),
    amount=Amount(1_000_000),  # 1 USDC (6 decimals)
)

# 4. Execute on-chain (execute() returns a Call; .send(ctx) signs and submits it)
receipt = vault.execute([action]).send(ctx)
```

Fuse, factory and manager addresses per chain are published in
[ipor-abi](https://github.com/IPOR-Labs/ipor-abi) (`mainnet/mainnet-<chain>-fusion/addresses.json`);
`fetch_address_registry(chain_id).address("SupplyFuseAaveV3")` reads them by name (`from ipor_fusion import fetch_address_registry`).
A fuse must also be registered on the vault; `vault.get_fuses().call(ctx)` lists the registered ones.

Amounts are raw on-chain integers (`Amount`, `Shares` in `ipor_fusion.types`); the SDK scales by decimals
only in explicit boundary converters.
`parse_amount("1.5", Decimals(6))` and `format_amount(Amount(1_500_000), Decimals(6))` convert exactly at the
boundary (no floats, no rounding; `parse_shares` / `format_shares` for shares at the share token's decimals).

### Read, send, or simulate

Every wrapper method returns a `Call` instead of executing. Wrappers and `Call`s hold no
`Web3Context`: the context is a required argument wherever something runs, and methods that
must read the chain to answer are named `read_*` and take it first
(`vault.read_balance_fuses(ctx)`). The same `Call` powers all three modes:

```python
from ipor_fusion import VaultSimulator

total = vault.total_assets().call(ctx)          # eth_call -> Amount
receipt = vault.execute([action]).send(ctx)     # signed tx -> RpcReceipt
payload = vault.execute([action]).calldata   # raw bytes for an external signer

# Simulate first via eth_simulateV1 (no local node); alpha is the account allowed to call execute()
sim = VaultSimulator(ctx.rpc, vault=vault.address, alpha=parse_checksum_address("0xALPHA"))
before = sim.observe(vault.total_assets())      # SimulationObservation[Amount]
sim.execute([action])
after = sim.observe(vault.total_assets())
result = sim.run()
if result.all_success:
    print(after.value - before.value)
```

`.send(ctx)` waits for the receipt for the context's `receipt_timeout_s`: 120 s
unless you pass another to `Web3Context` or `Web3Context.from_url`, as a congested
chain may need. Between two requests for the receipt it pauses 0.1 s during the
first second and longer after that: a tenth of the time already waited, at most
2 s.

A `.send(ctx)` whose connection fails after the transaction may have reached a
node, or whose receipt wait fails, raises `TransactionOutcomeUnknown`
(`TransactionTimeout` when the wait timed out), never a `requests` exception; a
node's error answer to the post is covered below. Its `tx_hash` is the transaction
to look up before sending again, and its `nonce` the one to resend with;
`TransactionError` means it landed and reverted. A node's error answer to the
post raises `TransactionRejected` with the same two fields and the answer's
`message`, `code` and `data`; it is also an `RpcResponseError`. The answer is
usually a refusal but does not prove one, so look up its `tx_hash` before sending
again too. An answer that says nothing about the transaction (a timeout,
"transaction not found", a body that is not JSON-RPC) raises
`TransactionOutcomeUnknown`, and a node that lacks the method
`RpcMethodUnavailableError`. An "already known" answer (the whole message, as Geth,
Erigon, Nethermind, Reth or Besu word it) means the node holds this very
transaction: `.send(ctx)` waits for its receipt as after an accepted post.

Read a batch back from calldata, e.g. to review a multisig transaction:

```python
from ipor_fusion import AaveV3SupplyFuse, decode_execute_calldata, decode_fuse_action, fuse_classes_for

# The class behind each fuse address you know (from the registry or your config);
# fuse_classes_for(action) lists the candidates when you do not.
known = {fuse.address: AaveV3SupplyFuse}
for action in decode_execute_calldata(payload):  # execute / claimRewards calldata
    cls = known.get(action.fuse)
    if cls is None:
        print(action.fuse, "one of", [c.__name__ for c in fuse_classes_for(action)])
        continue
    decoded = decode_fuse_action(action, cls)
    print(decoded.label, decoded.args)  # AaveV3SupplyFuse.enter ((asset, amount, e_mode),)
```

### Size a move between markets

A successful transaction does not prove that a withdrawal moved the amount you
asked for. Supply fuses cap a withdrawal at the vault's position. When the source
market has less free liquidity than that, the Aave V3 and Morpho fuses written before
2025-09-11, which vaults still use, catch the failure, withdraw nothing and let the
batch go on, so the supply that follows is paid from the vault's idle balance or
reverts. Later ones revert the whole batch.

Choose the smallest of these amounts, all read at one block, and skip the move when
it is zero or too small to be worth the gas:

- the amount the strategy wants to move;
- the vault's position in the source market;
- the free liquidity of the source: `total_supply_assets - total_borrow_assets` of a
  Morpho market; on Aave V3 the underlying balance of the aToken or, from 3.1, the
  pool's `getVirtualUnderlyingBalance(asset)`, whichever is lower;
- the room under the supply cap of the destination, if it has one. Interest uses up
  an Aave V3 cap too, so keep a margin when the reserve is close to it.

```python
from ipor_fusion import MorphoBlueMarketId, MorphoReader

morpho = MorphoReader(parse_checksum_address("0xMORPHO_BLUE"))
market_id = MorphoBlueMarketId("0xMARKET_ID")
requested = Amount(50_000_000_000)

at_block = ctx.at_block(ctx.rpc.block_number())
position = morpho.read_position_breakdown(at_block, market_id, vault.address)
market = morpho.market(market_id).call(at_block)
liquidity = market.total_supply_assets - market.total_borrow_assets
withdrawable = Amount(min(requested, position.supply_assets, liquidity))
```

Liquidity can still leave between the read and the execution. Compare the positions
before and after, in the simulation and again after the transaction, instead of
relying on the status.

An Aave V3 supply also carries an e-mode, which applies to the whole vault.
`AaveV3SupplyFuse.supply` leaves it unchanged unless you pass `e_mode`: a category
from 1 to 255 selects it, and 0 turns e-mode off.

## CLI Quickstart

The SDK ships with a `fusion` CLI for inspecting and managing Plasma Vaults from the terminal.

You need an RPC provider URL — get a free key at [Alchemy](https://www.alchemy.com/) or [Infura](https://www.infura.io/).

```bash
# Install with CLI extras (pipx keeps dependencies isolated)
pipx install 'ipor-fusion[cli]'

# Configure an RPC provider (auto-detects chain ID; with --chain-id, a node
# serving another chain is refused)
fusion config set-provider https://arb-mainnet.g.alchemy.com/v2/YOUR_KEY

# Inspect a vault (auto-saves to config on first use)
fusion vault info 0xB8a451107A9f87FDe481D4D686247D6e43Ed715e --chain-id ethereum

# Validate a vault: ok / warning / critical verdict, exit status 1 on critical
fusion vault validate 0xB8a451107A9f87FDe481D4D686247D6e43Ed715e --chain-id ethereum

# List saved vaults
fusion vault list

# Check an execute batch before signing it (role, fuses, balance fuses, simulation)
fusion vault preflight 0xVAULT_ADDRESS --calldata 0xEXECUTE_CALLDATA --sender 0xALPHA

# Inspect a Morpho Blue market or MetaMorpho vault
fusion market morpho-blue 0xMARKET_ID --chain ethereum
fusion market meta-morpho 0xVAULT_ADDRESS --chain ethereum

# Find IPOR Fusion contracts in the ipor-abi registry
fusion address lookup SupplyFuseAaveV3 --chain base
fusion address list --chain base

# Whitelisted fuses of a market: reuse one instead of deploying a copy
fusion fuse whitelist --chain arbitrum --market-id 11
```

The CLI and the local `fusion-mcp` server keep their configuration in
`$XDG_CONFIG_HOME/ipor-fusion/config.json` (by default
`~/.config/ipor-fusion/config.json`). This file holds secrets in plain text: the
Etherscan API key and the provider URLs, which usually contain an RPC API key.
Keep it out of version control and out of anything you share.
On Linux and macOS, every save makes the file readable only by its owner. A file
written by an earlier version keeps its permissions until the next save, so run
`chmod 600` on it to protect it right away.

## MCP Server

Two ways to reach IPOR Fusion from an MCP-compatible AI assistant (Claude Code, Cursor, Windsurf, etc.).

### Hosted server (no install)

`https://mcp.ipor.io/mcp` is public, unauthenticated and read-only — inspect any Fusion vault without your own RPC key.

```bash
claude mcp add --transport http ipor-fusion https://mcp.ipor.io/mcp
```

```json
{
  "mcpServers": {
    "ipor-fusion": {
      "type": "http",
      "url": "https://mcp.ipor.io/mcp"
    }
  }
}
```

Tools: `vaults_list`, `vault_info`, `vault_validate`, `vault_preflight`, `vault_oracle_mapping`, `fuse_whitelist`, `fusion_addresses_list`, `fusion_address_names`, `fusion_address_lookup`, `market_morpho_blue`, `market_meta_morpho`, `docs_search`, `docs_get`.

### Local server (from the SDK)

The SDK ships a `fusion-mcp` server that exposes the CLI over MCP, against your own RPC providers and local config.

```bash
# Install with MCP extras (pipx keeps dependencies isolated)
pipx install 'ipor-fusion[mcp]'
```

Add to your MCP client configuration (e.g. `.mcp.json`):

```json
{
  "mcpServers": {
    "ipor-fusion": {
      "command": "fusion-mcp",
      "type": "stdio"
    }
  }
}
```

Available tools:

| Tool | Description |
|------|-------------|
| `server_info` | Server name, running version and changelog entries |
| `config_show` | Show current configuration (providers, vaults, API key status) |
| `config_set_provider` | Set RPC provider URL for a chain (auto-detects chain ID, refuses a node of another chain) |
| `config_set_etherscan_key` | Set Etherscan API key (enables contract name resolution) |
| `vault_info` | Full on-chain vault state — assets, fuses, balances, fees, lending health, reconciliation |
| `vault_validate` | Health verdict (ok / warning / critical) with the reconciliation, lending-health and ERC20 numbers behind it, plus a warning for each fuse not active in the Fuse Whitelist |
| `vault_preflight` | Check execute calldata as its sender would send it: permission, fuses, balance fuses, simulation |
| `vault_role_accounts` | Accounts holding each AccessManager role on a vault |
| `vault_oracle_mapping` | Price-oracle sources per asset for a vault |
| `vault_list` | List all saved vaults |
| `vault_add` | Save a vault to the local config (auto-fetches on-chain name) |
| `vault_remove` | Remove a vault from the local config |
| `market_morpho_blue` | Morpho Blue market parameters, tokens and state (on-chain) |
| `market_meta_morpho` | MetaMorpho V1 or Morpho Vault V2 roles, allocations and caps (on-chain) |
| `address_lookup` | IPOR Fusion contracts by name substring or address (ipor-abi registry) |
| `address_names` | Contract names in the registry, with the chains that have them |
| `address_list` | One chain's full `{name: address}` registry |
| `fuse_whitelist` | The fuses the chain's Fuse Whitelist lists for a market (active first) |

Configure providers and vaults via `fusion config` or the MCP config tools first.

Besides the tools, `fusion-mcp` serves the guide from `ipor_fusion.guide` as the
resources `fusion://glossary`, `fusion://architecture`, `fusion://invariants` and
`fusion://quickstart` (the executed deploy-and-operate walk), and the prompts
`quickstart`, `deploy_vault`, `analyze_vault`, `trace_oracle_pricing` and
`explain_fuse` (slash commands in clients that support MCP prompts).

## Agent skills

[`skills/ipor-deploy-vault/SKILL.md`](https://github.com/IPOR-Labs/ipor-fusion.py/blob/main/skills/ipor-deploy-vault/SKILL.md) teaches a
coding agent the full clone → roles → market → access posture → deposit → execute
walk, with the invariants and the revert selectors, before it writes vault code.
Its body is `fusion://invariants` and `fusion://quickstart` from `ipor_fusion.guide`
verbatim (a test keeps them identical), so the skill and the MCP resources are one
text with two delivery paths. It follows the
[Agent Skills](https://agentskills.io/specification) format and versions with the
SDK. One install per machine:

```bash
# Claude Code — plugin with the skill and the hosted MCP server
/plugin marketplace add IPOR-Labs/ipor-fusion.py
/plugin install ipor-fusion@ipor-fusion

# Codex CLI, Gemini CLI, Cursor — the skill; add the MCP server as shown above
npx skills add IPOR-Labs/ipor-fusion.py -g -a codex      # or gemini-cli, cursor
```

## Common errors

Reverts on the deploy-and-configure path, keyed by selector so a failed transaction is greppable. This table and the full invariants ship in the wheel as [`ipor_fusion.guide`](https://github.com/IPOR-Labs/ipor-fusion.py/blob/main/src/ipor_fusion/guide/invariants.md), which `fusion-mcp` serves as `fusion://invariants`.

| Selector | Revert | What happened | Fix |
|---|---|---|---|
| `0x8745fbfd` | `DaoFeePackagesArrayEmpty()` | `clone()` was sent to `IporFusionFactoryImpl` | Send it to `IporFusionFactoryProxy` for that chain |
| `0x9996b315` | `AddressEmptyCode(address)` | `execute()` touched a market with no balance fuse | `add_balance_fuse(market_id, balance_fuse)` before the first `execute` on that market |
| `0x4bf4de4e` | `HandlerNotFound()` | A protocol called back into the vault during `execute()` (a flash loan) and no handler is registered for its address and selector | `update_callback_handler(handler, sender, selector)` before the first `execute` that triggers the callback |
| `0x068ca9d8` | `AccessManagedUnauthorized(address)` | The caller lacks the role the function requires: `FUSE_MANAGER` for `add_fuses`, `grant_market_substrates`, `add_balance_fuse`, `update_callback_handler`; `ALPHA` for `execute`; `WHITELIST` for `deposit` and `mint` on a private vault | Check first with `AccessManager.can_call(caller, target, selector).call(ctx)` (a closed target or a missing role answers `immediate=False, delay=0`; a role with an execution delay answers its `delay`). `AccessManager.grant_role(role, account, Period(0))` from the role's admin (`OWNER` grants `ATOMIST`, `ATOMIST` grants the rest); for a reverting `deposit`, whitelist the depositor or convert the vault to public |
| `ImportError: A private key requires extra dependencies.` | SDK, building a `Web3Context` | `private_key=` without the `signer` extra | `pip install 'ipor-fusion[signer]'` |
| `ValueError: Private key required for sending transactions` | SDK, before any transaction | `.send(ctx)` on a `Web3Context` without a key | `Web3Context.from_url(url, private_key=...)` or `Web3Context(RpcClient(url), chain_id, signer=..., private_key=...)` |
| `TransactionOutcomeUnknown`, `TransactionTimeout` | SDK, after the transaction was posted | The post or the receipt wait failed, or the node's answer to the post does not say what became of it (a timeout, "transaction not found", no JSON-RPC); the transaction may still land | Look up `exc.tx_hash` with `ctx.rpc.get_transaction_receipt` (or compare the signer's nonce) before sending again; a resend with `nonce=exc.nonce` lets at most one of them land, and while the first is pending a node typically accepts it only at higher fees |
| `TransactionRejected` | SDK, the node's answer to the post | The node answered the post with an error, usually a refusal ("nonce too low", "insufficient funds"); also an `RpcResponseError`, with the answer in `exc.message`, `exc.code` and `exc.data`. A node without the method raises `RpcMethodUnavailableError`; an "already known" answer is no error, `send` waits for the receipt | Look up `exc.tx_hash` first: a gateway may answer with an error after forwarding the post, or "nonce too low" after its repeat landed. If it did not land, fix the cause and send again |

`clone()` grants the owner only `Roles.OWNER_ROLE` (1). OWNER grants `Roles.ATOMIST_ROLE` (100), which administers `Roles.FUSE_MANAGER_ROLE` (300, configuration), `Roles.ALPHA_ROLE` (200, `execute`) and `Roles.WHITELIST_ROLE` (800, `deposit` on a private vault).

Configuration order on a fresh vault: `add_fuses` → `grant_market_substrates` → `add_balance_fuse` → `execute`; all three configuration steps are mandatory.

A flash-loan fuse also needs `update_callback_handler(handler, sender, selector)` before its first `execute`: Morpho Blue calls back `onMorphoFlashLoan(uint256,bytes)`, the Euler EVC `onEulerFlashLoan(bytes)`, and an unregistered callback reverts `HandlerNotFound()`.

The full clone → configure → deposit → execute sequence is exercised in [`tests/test_simulate_vault_from_scratch_base.py`](https://github.com/IPOR-Labs/ipor-fusion.py/blob/main/tests/test_simulate_vault_from_scratch_base.py).

Custom errors of the IPOR Fusion contracts and the libraries they import
(OpenZeppelin included) decode by name, so a simulated or sent call that reverts
reads `AccessManagedUnauthorized(0x...)`, `UnsupportedFuse()` or
`NavSettledStale(8453)` in `SimulationResult.revert_reason` and `TransactionError`
instead of a bare selector. Importing `ipor_fusion.crosschain` also registers
`CROSSCHAIN_ERROR_SIGNATURES`.
`register_custom_errors([...])` adds your own, and `SimulationResult.raise_for_failure()`
raises `SimulationError` naming the first failed call.

The CCIP relay of `CrosschainSimulator` (preview) takes a `CCIPMessageSent` log
only from the source chain's OnRamp, so `CcipChain` requires `on_ramps`. Code
that builds a `CcipChain` adds, with a context at the block of the simulation,
`on_ramps=ccip_on_ramps(ctx, router, peer_selectors)`. `ccip_events` and
`find_ccip_events` read the logs of every contract unless `emitters=` names the
ones to trust.

## Vault construction examples

Runnable, canonical examples for building and configuring a vault from scratch live in
[`examples`](https://github.com/IPOR-Labs/ipor-fusion.py/tree/main/examples). They preview and simulate through `eth_simulateV1` — nothing is
ever signed or broadcast.

- [Simple Aave V3 supply vault](https://github.com/IPOR-Labs/ipor-fusion.py/blob/main/examples/simple_aave_v3_supply_base.py) — start here for vault
  creation, role bootstrap, and configuring a single supported market.
- [Advanced Euler V2 credit-market vault](https://github.com/IPOR-Labs/ipor-fusion.py/blob/main/examples/advanced_euler_v2_credit_market_base.py) —
  continue here for composing multiple functional fuses, typed Euler substrates and sub-accounts,
  and an ordered collateral → borrow → repay → unwind lifecycle.
- [Compound V3 Institutional USDC borrow](https://github.com/IPOR-Labs/ipor-fusion.py/blob/main/examples/advanced_compound_v3_institutional_usdc_ethereum.py) —
  a WETH vault on market 57: collateral, borrow, repay and withdrawal with NAV at each step, the
  USDC substrate as the borrow gate, and the ERC20 market valuing the borrowed USDC through a
  dependency edge.
- [External-state margin leg](https://github.com/IPOR-Labs/ipor-fusion.py/blob/main/examples/external_state_margin_leg_base.py) — a vault whose capital
  sits off-chain: typed market-50 substrates, a dual-custodian propose/confirm marking the NAV,
  the scheduled-withdrawal prep an alpha performs, and a mismatched confirmation being rejected.
- [Timelocked role bootstrap](https://github.com/IPOR-Labs/ipor-fusion.py/blob/main/examples/timelocked_bootstrap_base.py) —
  the roles of a fresh vault with production execution delays: the grants, the roles' minimal
  execution delays (floors), then the delays raised bottom-up, each grantor making its grants
  before its own delay goes up.
- [Crosschain CCIP vault, Arbitrum hub and HyperEVM spoke](https://github.com/IPOR-Labs/ipor-fusion.py/blob/main/examples/crosschain_ccip_usdc_arbitrum_hyperevm.py) —
  the released crosschain contracts as deployed: configure the CCIP factory pair as its owner,
  create both vaults and the executor, wire the crosschain market and NAV pre-hook, deploy the
  dispatcher, then supply → attest → DEPOSIT → REDEEM → recall → claim USDC (preview feature).
- [HyperCore vault on the official deployment](https://github.com/IPOR-Labs/ipor-fusion.py/blob/main/examples/hypercore_vault_official_deployment_hyperevm.py) —
  a HyperEVM vault that trades on Hyperliquid Core (market 55, preview): wiring the published
  HyperCore fuses, pre-hooks and grants on a factory clone, and building the Core leg (bridge,
  dex transfers, an order and its reduce-only close, Core → EVM) as unsigned `execute` calldata.
  Core execution is never simulated; see the example for what is.
```bash
export BASE_PROVIDER_URL="https://base-mainnet.g.alchemy.com/v2/YOUR_KEY"
uv run python examples/simple_aave_v3_supply_base.py
uv run python examples/advanced_euler_v2_credit_market_base.py
uv run python examples/external_state_margin_leg_base.py
uv run python examples/timelocked_bootstrap_base.py
```

The Compound example needs an Ethereum archive RPC:

```bash
export ETHEREUM_PROVIDER_URL="https://eth-mainnet.g.alchemy.com/v2/YOUR_KEY"
uv run python examples/advanced_compound_v3_institutional_usdc_ethereum.py
```

The crosschain example needs Arbitrum and HyperEVM archive RPCs and the executor and dispatcher
creation codes built with Foundry from the contracts release it pins; run without them, it prints
the `forge inspect` commands that build them:

```bash
export ARBITRUM_PROVIDER_URL="https://arb-mainnet.g.alchemy.com/v2/YOUR_KEY"
export HYPEREVM_PROVIDER_URL="https://YOUR_HYPEREVM_ARCHIVE_NODE"
export CCIP_EXECUTOR_CREATION_CODE_FILE=executor.hex CCIP_DISPATCHER_CREATION_CODE_FILE=dispatcher.hex
uv run python examples/crosschain_ccip_usdc_arbitrum_hyperevm.py
```

No RPC key? `BASE_PROVIDER_URL=https://mainnet.base.org` (Base's public RPC) runs the examples out of
the box — it supports `eth_simulateV1` and serves their pinned blocks. It is rate-limited, so use a
dedicated archive node for repeated or CI runs.

The HyperCore example runs on HyperEVM:

```bash
export HYPEREVM_PROVIDER_URL="https://YOUR_HYPEREVM_ARCHIVE_NODE"
uv run python examples/hypercore_vault_official_deployment_hyperevm.py
```

## Public API and stability

The supported API is `ipor_fusion.__all__`: import from `ipor_fusion`. Removing or
renaming a name in it, or changing a signature incompatibly, waits for a major
release; adding one does not.

- **Public subpackages** declare their own `__all__`, each a subset of the top
  level: `ipor_fusion.core`, `config`, `fuses` and `readers`. `ipor_fusion.guide`
  (the packaged docs) keeps its names in its own namespace.
- **Public modules** stay importable for the top-level names they define:
  `about`, `cache`, `chains`, `dependency_graph`, `errors`, `explorer`, `field_docs`,
  `market_ids`, `market_info`, `morpho_api`, `substrates`, `types`, `validation`,
  `vault_data` and `vault_info` (all under `ipor_fusion.`). A name that moved out of
  one of them keeps its old path there (`vault_data.FeeData`,
  `vault_data.WithdrawManagerData`, `validation.Erc20Holding`,
  `validation.Erc20Holdings`).
- **Internal:** `ipor_fusion.cli`, `ipor_fusion.mcp`, every other module (e.g.
  `vault_reads`) and every submodule of a public subpackage (e.g.
  `ipor_fusion.core.contract`, `ipor_fusion.fuses.base`; import their names from
  the subpackage or `ipor_fusion`), underscore names, and names in no `__all__`.
  They change without notice; the CLI and the MCP server are stable as commands
  and tools, not as Python modules.
- **Preview features** (`PREVIEW_FEATURES` in `ipor_fusion.about`) export only
  from their own subpackages, `ipor_fusion.crosschain` (with `crosschain.fuses`,
  `crosschain.ccip` and `crosschain.stargate`), `ipor_fusion.hypercore` and
  `ipor_fusion.hyperlend`, never from the top level, and keep no backward
  compatibility: a minor release may change or remove them (see [Preview features](#preview-features-ipor_fusioncrosschain-ipor_fusionhypercore-ipor_fusionhyperlend)). Their exception classes
  stay in `ipor_fusion.errors`, and the `vault info` document's HyperCore blocks
  (`HyperCoreJson`, ...) stay with the document.
- **Third-party types** are not re-exported: import `ChecksumAddress` and
  `HexAddress` from `eth_typing`. The SDK's own types (`ChainId`, `Amount`,
  `PlasmaVaultAddress`, `Timestamp`, `BlockId`, `RpcReceipt`, ...) come from `ipor_fusion` or `ipor_fusion.types`; a preview feature's ids
  (`CommandId`, `HyperCoreAsset`, ...) come from its subpackage.

`tests/test_public_api.py` snapshots every `__all__` and the names each public
module keeps by path, so a change to the surface is a deliberate, reviewed edit.
`tests/test_public_type_reachability.py` fails when a public signature or field
uses a project type that no `__all__` exports.

## Architecture

The SDK uses a **fuse adapter pattern**:

- **Fuses** encode protocol-specific calls into `FuseAction` objects (pure calldata, no state)
- **PlasmaVault** batches and executes `FuseAction` sequences on-chain via `execute()`; a batch is atomic
- **Web3Context** manages the node connection (an `RpcClient`), signing, and transaction dispatch
- **Call** is the lazy result of every wrapper method: `.call(ctx)`, `.send(ctx)`, `.calldata`, or feed it to `VaultSimulator`

```
Fuse.method()  -->  FuseAction  -->  PlasmaVault.execute([actions])  -->  Call  -->  .send(ctx) / simulate
```

### Core modules (`ipor_fusion.core`)

| Module | Purpose |
|--------|---------|
| `Web3Context` | Node connection, signing, tx dispatch, gas estimation |
| `RpcClient` | The JSON-RPC client under it (`ctx.rpc`): the methods the SDK calls, over HTTP; override `request` for another transport |
| `Call` | Pre-encoded contract call; `.call(ctx)`, `.send(ctx)`, `.calldata`, `.build_transaction(ctx)` |
| `PlasmaVault` | ERC-4626 vault — execute, deposit, withdraw, previews, fuse, market, fee and limit configuration |
| `VaultSimulator` | Batch `execute` + reads through `eth_simulateV1`, multi-block, no local node |
| `FusionFactory` | Deploy a new vault (`clone`, `clone_supervised`) |
| `AccessManager` | Role-based access control; `read_call_plan(ctx, call, caller=)` says whether a restricted call goes now, must be scheduled (execution delay), waits, is ready or is forbidden, and gives the call to send now; `schedule`, `execute` and `cancel` build the timelock calls |
| `RewardsManager` | Claim and vest rewards |
| `WithdrawManager` | Time-windowed withdrawal requests |
| `FeeManager` | Deposit, performance, and management fee configuration and harvesting |
| `ContextManager` | Run calls on approved context-aware targets on the caller's behalf |
| `FeeAccount` | Fee escrow account, resolves its `FeeManager` |
| `PriceOracleMiddleware` | Asset price feeds |
| `PriceOracleMiddlewareManager` | Per-vault price-source overrides |
| `ExternalStateExecutor` | NAV propose/confirm for off-vault capital (market 50); the executor's thresholds (`staleness_max`, `big_change_bps`, `dust_threshold`, `min_update_interval`), the live aggregate (`get_balance_fuse_snapshot`) and the pre-hook's staleness clock (`get_oldest_update_timestamp`) |
| `read_external_state`, `ExternalStateVaultState` | The market's vault-scoped state from the vault's ERC-7201 storage at one block: executor, the balance fuse's cached total, the custodian marker it last checked (a timestamp on the earlier executor build, the confirm count on the 2026-10-21 one) and the pause flag the pre-hook enforces (no getter exposes them) |
| `decode_external_state_event`, `EXTERNAL_STATE_TOPICS` | The ExternalState events the vault emits (big change, cache updates, unpause, rescue, executor creation and deployment, operation enter/exit), decoded by topic with their raw log identity; a malformed listed log raises |
| `erc20_balance_slot`, `VaultSimulator.with_erc20_balance` | Fund any address with any ERC-20 in a simulation by a storage override (slot found by probing), no holder to impersonate |
| `ERC20` | Token reads and approvals |

### Supported protocols (`ipor_fusion.fuses`)

| Protocol | Fuses |
|----------|-------|
| Aave V3 | `AaveV3SupplyFuse`, `AaveV3BorrowFuse` |
| Morpho | `MorphoSupplyFuse`, `MorphoCollateralFuse`, `MorphoBorrowFuse`, `MorphoFlashLoanFuse`, `MorphoClaimFuse` |
| Euler V2 | `EulerV2SupplyFuse`, `EulerV2CollateralFuse`, `EulerV2ControllerFuse`, `EulerV2BorrowFuse`, `EulerV2BatchFuse`, `EulerV2SwapDeployFuse`, `EulerV2SwapReconfigureFuse`, `EulerV2SwapRegistryFuse` |
| Uniswap V3 | `UniswapV3SwapFuse`, `UniswapV3NewPositionFuse`, `UniswapV3ModifyPositionFuse`, `UniswapV3CollectFuse` |
| Ramses V2 | `RamsesV2NewPositionFuse`, `RamsesV2ModifyPositionFuse`, `RamsesV2CollectFuse`, `RamsesClaimFuse` |
| Compound V3 | `CompoundV3SupplyFuse`, `CompoundV3BorrowFuse`, `CompoundV3ClaimFuse` |
| Gearbox V3 | `GearboxSupplyFuse`, `GearboxStakeFuse` |
| ERC-4626 | `ERC4626SupplyFuse` |
| Fluid Instadapp | `FluidInstadappSupplyFuse`, `FluidInstadappStakingFuse` |
| Merkl | `MerklClaimFuse`, `MerklClaimWrapperFuse` |
| Universal | `UniversalTokenSwapperFuse` |
| Off-vault capital | `AsyncActionFuse` (market 40), `ExternalStateOperationFuse` (market 50) |

Euler V2 (market 11) substrates come in two kinds: an eVault entry (`euler_substrate`, `EulerV2Substrate`) and an EulerSwap pool entry (`euler_swap_pool_substrate`, `EulerV2SwapPoolSubstrate`, bit 64 set). Decode a granted word of either kind with `decode_euler_v2_substrate`. A pool's supply and borrow eVaults must stay granted as eVault entries on its sub-account while the pool is live: EulerV2BalanceFuse counts the debt of named vaults only, so `fusion vault validate` warns (`euler_pool_debt_not_accounted`) about pool debt on a vault the market does not name. `EulerV2Substrate.from_bytes` raises `ValueError` on a pool entry, where earlier releases returned an eVault entry with the pool's address. `euler_substrate`, `EulerV2Substrate` and `sub_account` raise `ValueError` on a vault address that is not `0x` and 40 hex digits, has surrounding whitespace, or has mixed case with a wrong EIP-55 checksum; pass a checksummed address.

`UniversalTokenSwapperFuse(address, abi=...)` must name the ABI revision that the deployed fuse at `address` accepts. A wrong revision encodes a selector the contract lacks, and the swap reverts. Each revision matches these deployed fuses:

| `UniversalTokenSwapperAbi` | Deployed fuses (markets 12 and 1202) |
|---|---|
| `LEGACY` | Base and other older deployments |
| `MIN_AMOUNT_OUT` | HyperEVM |
| `TOKENS_TO_RETURN` | Arbitrum, contracts release of 2026-10-21 |

Omitting `abi=` selects `LEGACY` and emits a `FutureWarning`. A future major release will require `abi=`. Code that turns warnings into errors (`-W error`, or pytest's `filterwarnings = error`) fails without it, so pass `abi=` explicitly, `LEGACY` included.

`ERC4626SupplyFuse`, `GearboxSupplyFuse` and `FluidInstadappSupplyFuse` encode for the same deployed contract, `Erc4626SupplyFuse`, and take its ABI revision the same way: `ERC4626SupplyFuse(address, abi=...)`. The number of fields in the deployed fuse's `exit` struct tells the revisions apart. The chain alone does not: several revisions can be deployed on one chain.

| `ERC4626SupplyFuseAbi` | `supply` bounds | `withdraw` bounds | Fields in `exit` |
|---|---|---|---|
| `LEGACY` | none | none | 2 |
| `MIN_SHARES_OUT` | `min_shares_out` | `max_shares_burned` | 3 |
| `MIN_ASSETS_OUT` | `min_shares_out` | `max_shares_burned`, `min_assets_out` | 4 |

Every bound of the chosen revision is required; pass `0` to go without that protection. Omitting `abi=` selects `LEGACY` and emits a `FutureWarning`, as above.

### Preview features (`ipor_fusion.crosschain`, `ipor_fusion.hypercore`, `ipor_fusion.hyperlend`)

Not production (see the note at the top) and outside the stable top level:
import these from their subpackage. They track the current official contracts
only, with no backward compatibility: from 4.1 on, a minor release may change or
remove any of these names and drops support for retired deployments (such as
the pilot executors and factories). Pin an exact version if you depend on them.

| Name | Purpose |
|------|---------|
| `StargateCrosschainExecutor`, `CcipCrosschainExecutor` | Crosschain executor reads and attestation (`propose_balance`, `approve_balance`) |
| `StargateCrosschainDispatcher`, `CcipCrosschainDispatcher` | Remote dispatcher state (`observation`, tracked idle, command lane) |
| `StargateCrosschainFactory`, `CcipCrosschainFactory` | Executor creation and route/asset configuration reads |
| `CrosschainLane`, `open_lane` | One executor/dispatcher pair driven transport-agnostically: supply, recall, command, claim, buckets, attestation (`attestation`, `needs_attestation`, `staleness_max`); `enforces_min_received` identifies real supply floors (CCIP requires zero); `open_lane` detects the transport and finds the fuses, refusing an unknown transport or a role without exactly one fuse |
| `discover_deployment`, `open_lanes` | Read a vault's crosschain market from the hub alone (executors with manager, transport, factory, fuse candidates, attestation keys and spokes served; remote vaults per spoke) and open its lanes; an executor of an unknown transport or another vault is reported (`CrosschainExecutorInfo.problems`) and never gets a lane; `LANES` maps a transport kind to its lane class |
| `CrosschainSimulator` | Multi-chain `eth_simulateV1` relay: replays LayerZero and CCIP messages between pinned chains by impersonating the endpoint or router on delivery, no bridge needed |
| `ccip_token_lane` | Whether a CCIP message lane exists from a chain and whether a token's pool serves it, read on Chainlink's Router, OnRamp, TokenAdminRegistry and pool |
| `decode_hypercore_event`, `hypercore_events` | The HyperCore fuse events and the pending library's `HyperCoreActionEnqueued` / `HyperCoreActionSettled`, decoded by topic with their raw log identity under the same input contract as `decode_external_state_event`; a malformed listed log raises `HyperCoreEventDecodeError` |
| Crosschain fuses (market 54): `StargateCrosschainSupplyFuse`, `StargateCrosschainCommandFuse`, `CcipCrosschainSupplyFuse`, `CcipCrosschainCommandFuse`, `CrosschainClaimFuse`; transport-agnostic bases `CrosschainSupplyFuse` / `CrosschainCommandFuse` with `StargateSendParams` / `CcipSendParams`, plus `Command`, `CrosschainSubstrateLib`, `OptionsBuilder` | `ipor_fusion.crosschain` |
| HyperCore fuses (market 55): `HyperCoreDepositFuse`, `HyperCoreMarginFuse`, `HyperCoreSendFuse`, `HyperCoreOrderFuse`, `HyperCoreCancelFuse`, `HyperCoreBuilderFeeFuse`, `HyperCoreSubstrates` | `ipor_fusion.hypercore`, with `HyperCoreReader`, `read_hypercore_vault_state`, the event decoders and `HyperCorePreHookWiring` (the capital-flow and pending-action pre-hooks on their selectors, `HYPERCORE_CAPITAL_FLOW_SELECTORS` / `HYPERCORE_PENDING_ACTION_SELECTORS`; `read_hypercore_pre_hook_check` catches a swapped pair on chain, raising `HyperCorePreHookWiringError`; `HYPERCORE_CAPITAL_FLOW_PRE_HOOK_ID` is the capital-flow hook's marker, which `capital_flow_pre_hook_id` reads) |
| Hyperlend fuses (market 63): `HyperlendSupplyFuse`, `HyperlendBorrowFuse`, `HyperlendCollateralFuse`, `HyperlendRepayWithATokensFuse`, `HyperlendSubstrates` | `ipor_fusion.hyperlend` |

The crosschain API supports only the contracts of the 2026-10-21 release; earlier
deployments are unreadable (`MIGRATION_4.md`). `open_lane` and `discover_deployment`
take the market ID explicitly (54, or a keccak-derived one from
`crosschain_market_id(name)` for a vault built with its own): `discover_deployment`
reads the market's executor grants; `open_lane` takes an executor address and uses the
market ID to find the vault's matching fuses unless they are passed.

Discovery reports what it cannot use instead of refusing the vault: `transport_kind`
is `None` for a transport the SDK does not know, `fuses` is `None` unless the executor
is this vault's and each role has exactly one fuse (`fuse_candidates` lists them), and
a getter the contract does not answer is `None` and named in `unread`. A node error
still raises. Choose between several fuses with `open_lanes(..., fuses={executor:
LaneFuses(...)})` or `open_lane(..., fuses=...)`; the SDK never picks one.

The HyperCore API supports only the contracts of the 2026-11-19 release. The SDK
reads a market-55 vault of an earlier build by the rules of that release, so two of
its answers can be wrong for such a vault:

- The pending state comes from the release's `HyperCorePendingReader`, whose
  pending and settled rules can differ from the vault's own pre-hooks.
- Perp equity is priced through the vault's USDC oracle. An earlier balance fuse
  counts it 1:1, so `nav_matches_balance_fuse` can be false and validation warns.

At a block before the release's `HyperCorePendingReader` was deployed, the reader
has no code. The pending state is then missing, and validation reports an
`incomplete_read` warning.

Such a vault moves to the supported release by replacing its market-55 fuses,
balance fuse and pre-hooks with the ones ipor-abi lists.

#### HyperCore with `hyperliquid-python-sdk`

This SDK has no Hyperliquid API client. For Info queries, the websocket and
`evmUserModify`, use Hyperliquid's official `hyperliquid-python-sdk`. Its
`Exchange.use_big_blocks(enable)` sends `evmUserModify`, which routes the
account's HyperEVM transactions to big or small blocks. The two packages
conflict on `eth-utils`. `hyperliquid-python-sdk` 0.24.0 requires
`eth-utils<6`. `ipor-fusion` requires `eth-utils>=6,<7`. uv resolves the pair
with an override:

```toml
[project]
dependencies = [
    "ipor-fusion>=4.2,<6",
    "hyperliquid-python-sdk==0.24.0",
]

[tool.uv]
override-dependencies = ["eth-utils>=6,<7"]
```

- The override is safe for `eth-utils`: `hyperliquid-python-sdk` 0.24.0 calls
  only its `keccak` and `to_hex`. Pin the Hyperliquid SDK exactly and recheck
  this when you upgrade it.
- Never override `eth-account`. The Hyperliquid SDK signs every action with it.
  Both packages accept `eth-account` 0.13, which the resolver picks.
- Keep a floor on `ipor-fusion`. Without one, uv settles the conflict silently
  by picking `ipor-fusion` 3.1.0, the last release before `eth-utils` 6. That
  release has no `ipor_fusion.hypercore`.
- `uv pip install` takes the same override from a file:
  `--overrides overrides.txt`, with the line `eth-utils>=6,<7` in it.

pip has no overrides. With pip, install `ipor-fusion` first, then
`hyperliquid-python-sdk==0.24.0` with `--no-deps`, then its other dependencies
(`websocket-client`, `requests`, `msgpack`) by hand. That last install ends with
an `ERROR: pip's dependency resolver ...` message about the `eth-utils`
conflict, yet it succeeds. `pip check` reports the same conflict. Ignore both:
the Hyperliquid SDK uses only `keccak` and `to_hex`, which `eth-utils` 6 keeps. The alternative is to call the Hyperliquid
HTTP API directly.

#### Hyperlend (market 63)

`ipor_fusion.hyperlend` holds the fuse encoders of the Hyperlend lending market
(`contracts/fuses/hyperlend/` in `ipor-fusion`). It is a preview: the family is
whitelisted on HyperEVM and has no audit, and it follows only the official
contracts, with no backward compatibility.

| Class.method | Solidity function | Action |
|---|---|---|
| `HyperlendSupplyFuse.supply(asset, amount)` | `HyperlendSupplyFuse.enter((address,uint256))` | Supply, clipped to the vault's balance |
| `HyperlendSupplyFuse.withdraw(asset, amount)` | `HyperlendSupplyFuse.exit((address,uint256))` | Withdraw, clipped to the aToken balance |
| `HyperlendBorrowFuse.borrow(asset, amount)` | `HyperlendBorrowFuse.enter((address,uint256))` | Borrow at the variable rate |
| `HyperlendBorrowFuse.repay(asset, amount)` | `HyperlendBorrowFuse.exit((address,uint256))` | Repay; `MAX_UINT256` repays all |
| `HyperlendCollateralFuse.enable_collateral(asset)` | `HyperlendCollateralFuse.enter(address)` | Enable the asset as collateral |
| `HyperlendCollateralFuse.disable_collateral(asset)` | `HyperlendCollateralFuse.exit(address)` | Disable the asset as collateral |
| `HyperlendRepayWithATokensFuse.repay_with_atokens(asset, amount, min_amount)` | `HyperlendRepayWithATokensFuse.enter((address,uint256,uint256))` | Repay debt by burning aTokens; the call reverts below `min_amount`, and zero turns that guard off |

Build an action with the fuse class for the Hyperlend address you were given, and
pass its arguments by name, for example
`HyperlendSupplyFuse(parse_fuse_address("0xFUSE_ADDRESS")).supply(asset=usdc, amount=Amount(1_000_000))`.
The result is a fuse action for `execute()`, as in the Aave V3 example above.
Import the classes and `HyperlendSubstrates` from `ipor_fusion.hyperlend`.

Do not build Hyperlend actions with the Aave V3 classes. `AaveV3BorrowFuse.borrow` and
`repay` and `AaveV3SupplyFuse.withdraw` encode the same bytes as the Hyperlend
actions of the same shape. `AaveV3SupplyFuse.supply` does not: its `enter` selector
`0x41b11ae7` is shared with `HyperlendRepayWithATokensFuse.repay_with_atokens`, and
its extra e-mode word becomes `min_amount`. Aimed at a repay-with-aTokens fuse it
repays debt with the aTokens (the default is a minimum of 256 raw units, `e_mode=0`
means none); aimed at a `HyperlendSupplyFuse` it reverts.

Substrates (`HyperlendSubstrates`): grant an `asset(asset)` word for each asset the
fuses act on, and a `max_ltv(max_ltv)` word for the cap (WAD, at most 1e18). The
effective cap is the lowest granted MaxLtv, at most the limit set in the fuse
constructor. A borrow, a collateral disable and a withdrawal of a collateral asset
revert with `HyperlendLtvCapExceeded` when the position is over that cap. Changing
the cap means granting the whole substrate list again. A MaxLtv word with a bit set
above the low 64 reverts that check once the vault has debt; `fusion vault validate`
warns about it and about any other word that is neither kind (a
`malformed_substrate` finding).

Required vault configuration, besides the fuses and the substrates above:

- Every granted asset other than the vault's underlying is also granted as a
  substrate of `ERC20_VAULT_BALANCE` (7), which needs its `Erc20BalanceFuse`. A
  withdrawal or a borrow leaves the asset on the vault, and only market 7 values it
  there; without the grant `totalAssets` omits it. `fusion vault validate` warns
  about a granted Hyperlend asset that market 7 does not track (an
  `untracked_erc20_asset` finding). A vault that grants
  only its underlying on Hyperlend needs neither this nor the edge below: idle
  underlying is already in `totalAssets`.
- With such an asset granted, a dependency from `HYPERLEND` (63) to
  `ERC20_VAULT_BALANCE` (7), direct or through another market. Register the market 7
  balance fuse before adding it, or in the same transaction: an edge to a market
  without a balance fuse reverts every refresh of market 63. `fusion vault
  validate` reports such an edge on any vault as a critical
  `dependency_without_balance_fuse` finding.
- Every granted asset is a listed reserve of the Hyperlend pool and has a price in
  the vault's PriceOracleMiddleware before it is granted. The balance fuse reads
  the reserve of every granted asset, position or not, and that read reverts for
  an asset the pool does not list: `balanceOf()` of market 63 and every `execute`
  that touches it then revert, and so does a redemption that reaches an instant
  withdraw entry for it (one funded by idle underlying or by earlier entries does
  not). The SDK checks the price (an `unpriceable_token` finding) but
  does not read the pool's reserve list yet.

Instant withdraw: `HyperlendSupplyFuse` is also an instant withdraw fuse. Its entry
is `(fuse address, [amount, asset])`. `amount` is in the vault's base asset and
the vault overwrites it. `asset` is that asset's address as a right-aligned word, the
same word as `HyperlendSubstrates.asset(asset)`. Add entries only for the vault's
base asset. The withdrawal is clipped to the free liquidity of the reserve. When the
asset is enabled as collateral and the vault has debt, the LTV check runs after the
withdrawal, outside the try/catch, so an instant withdrawal that crosses the cap
fails that entry: newer vaults skip it, older vaults revert the whole redemption.
Hyperlend enables collateral on the first supply from a zero balance, so keep a
base-asset buffer unflagged (`supply`, then `disable_collateral`, in one `execute`).

Not in this preview: reading a Hyperlend position. `fusion vault info` shows the
market's substrates, and lending health reports market 63 as not read. A health
reading comes in a later release.

### Readers (`ipor_fusion.readers`)

Read-only aggregators over positions and health, no fuses involved:

| Reader | Purpose |
|--------|---------|
| `MorphoReader`, `AaveV3Reader`, `CompoundV3Reader`, `EulerV2VaultReader` | Market params, rates and vault positions per lending protocol |
| `UniswapV3Reader`, `RamsesV2Reader` | LP position details |
| `fetch_vault_lending_health` | Health factor per lending market a vault is in (Morpho, Aave V3/V4, Euler V2, Compound V3; any other market that can borrow is listed as unreadable) |
| `build_oracle_mapping` | How the vault prices every configured asset |

### Reading at one block

`fetch_vault_data`, `validate_vault` (so `fusion vault info`, `vault validate` and the
MCP tools on them) and `preflight_execute` pin their reads to one block. A node can
still answer such a read from the state of another block, without an error. Each
Multicall3 batch of these reads therefore also reads the block it ran in, at no extra
request, and `VaultData.block_witness` keeps the lowest and highest answer. When one
differs from the block asked for, validation and preflight warn
(`inconsistent_block`): the figures may mix the state of several blocks. On HyperEVM a
consistent read of a recent block needs a node that keeps historical state; with a node
that does not, nearly every HyperEVM vault gets this warning.

On Arbitrum and Robinhood `block.number` is the parent chain's, so the block's timestamp
is compared, and blocks of the same second cannot be told apart. `block_witness.status`
is `"not_checked"` where no batch answered for itself, as before Multicall3 was deployed.
Not covered: `eth_getCode`, `eth_getStorageAt`, log scans, reads outside a batch
(including a failed sub-call run again on its own), HyperCore precompiles and
`eth_simulateV1`.

Three other readers say which block they read, in the same way:

- `read_hypercore_transfer_snapshot` (and the `after` of `read_hypercore_transfer_outcome`):
  `block_number` is the block the node answered from, not the one asked for. Where the node
  did not say, it is the one asked for and `block_witness.status` is `"not_checked"`. So
  two snapshots answered from the same head have one `block_number`, and
  `compare_hypercore_transfer` refuses them.
- `CrosschainLane.read_hub_state`: `LaneHubState.block_number` and `block_witness`.
- `read_hypercore_vault_state` reads in several batches, so it reports no single number:
  with a context pinned to a number, `block_witness.status` says whether all of them ran in
  that block.

### Supported networks

The on-chain vault tooling (`fusion vault info`, `role-accounts`, `oracle-mapping`) is
validated on every live vault of these chains (`SUPPORTED_CHAIN_IDS`):

- **Ethereum** mainnet
- **Arbitrum** One
- **Base**
- **HyperEVM**
- **Unichain**
- **Plasma**
- **Avalanche** C-Chain
- **Katana**
- **Monad**
- **Polygon** PoS
- **BNB Smart Chain**
- **Ink** and **Robinhood**, which have no live vault yet: validated on a vault freshly
  cloned through their FusionFactory on a fork

Balance fuses and the withdraw manager are read from vault storage. The remaining event
scans (role holders, pending withdraw requests) page `eth_getLogs` within the provider's
limits (`get_logs_adaptive`). Where a provider caps the range, such as 10,000 blocks on
Unichain and Plasma, an old contract needs thousands of requests: past
`Web3Context.log_scan_max_requests` (1,000 by default; `None` lifts it) or
`log_scan_timeout_s` the scan raises `LogScanError`, and `vault info` reports those two
fields as unavailable (`null`) rather than partial. The withdraw manager scans its events
only when neither storage slot names one; if that fails, an `incomplete_read` warning names
`withdraw_manager`, and its `null` does not mean that the vault has none. A `LogSource` on the context, such as
a service that caches an explorer's log API, answers those scans instead
(`Web3Context(log_source=…)`); when it raises `LogSourceUnavailable` the RPC scan runs.

Immutable contract facts (token symbols and decimals, contract names, deployment blocks)
are cached per chain and address in the context's `ContractCache`. The default,
`FileContractCache`, is `$XDG_CACHE_HOME/ipor-fusion/contract_cache.json`
(`~/.cache/...`), written atomically and ignored when corrupt or unwritable. A service
passes `Web3Context(..., cache=NullCache())` to keep nothing, `FileContractCache(path)`
to move it, or its own `get` / `put` implementation; `get_contract_name(..., cache=)`
takes the same object.

## Development

```bash
uv sync --all-extras --locked                              # Install dependencies (as CI)
uv run pytest tests/test_fuse_encoding.py -n auto -v       # Unit tests (fast, offline)
uv run pytest -v -s                                        # All tests; live ones skip without their provider
uv run ruff format ./                                      # Format
uv run ruff check ./                                       # Lint
uv run pyright                                             # Type check
```

Each integration test runs when its provider URL is in `.env` (eth_simulateV1 at a
pinned fork block, no local node) and skips otherwise; HyperEVM tests also need
`HYPEREVM_PROVIDER_URL`, and the source-backed rehearsals a contracts checkout (see
docs/agents/testing.md):

```bash
cp .env.example .env
# Edit .env with ARBITRUM_PROVIDER_URL, ETHEREUM_PROVIDER_URL, BASE_PROVIDER_URL
```

Contributor and coding-agent instructions (commands, conventions, invariants, domain rules) live in [AGENTS.md](https://github.com/IPOR-Labs/ipor-fusion.py/blob/main/AGENTS.md).

## Examples

For full usage patterns, see the example repository: [ipor-fusion-alpha-example](https://github.com/IPOR-Labs/ipor-fusion-alpha-example)
