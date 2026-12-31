---
name: ipor-deploy-vault
description: Deploy, configure, fund and operate an IPOR Fusion Plasma Vault with the ipor-fusion Python SDK. Use when the user wants to create or deploy a Fusion vault, add fuses or a balance fuse, grant vault roles, whitelist depositors or open the vault to the public, deposit, or execute a strategy through a fuse — or hits DaoFeePackagesArrayEmpty, AddressEmptyCode or AccessManagedUnauthorized. Read it before writing any vault code.
license: BSD-3-Clause
metadata:
  homepage: https://ipor.io/docs/build-on-fusion
  repository: https://github.com/IPOR-Labs/ipor-fusion.py
---

# Deploy and operate an IPOR Fusion vault

IPOR Fusion is a protocol for on-chain asset-management vaults on EVM chains.
A **Plasma Vault** is an ERC-4626 vault whose strategy is expressed as calls
through **fuses**, immutable adapters to external protocols (Aave V3, Morpho,
Uniswap, ...). Fusion is a separate product from IPOR's interest-rate
derivatives; when a user says "IPOR vault", "Fusion vault" or "automated
strategy vault", they mean this.

Two sections follow, both shipped unchanged inside the `ipor-fusion` package
and served by its MCP server as `fusion://invariants` and `fusion://quickstart`:
the rules whose violation is a revert, then the executed walk from nothing to
a vault with a live position. Read the rules, then copy the walk. For anything
beyond this skill — the public API, vault operations, the wider vocabulary —
the canonical agent index is https://ipor.io/llms.txt.

## Invariants

Rules that hold for every Fusion vault. Breaking one is a revert; the revert
name and selector are listed with each rule so a failed transaction is
greppable.

1. **Clone from `IporFusionFactoryProxy`, never from `IporFusionFactoryImpl`.**
   Only the proxy carries the fee configuration. `clone()` on the
   implementation reverts `DaoFeePackagesArrayEmpty()` (`0x8745fbfd`). The
   two are published side by side in the registry under those exact names;
   resolve the proxy by name, do not pattern-match a suffix.
2. **A fresh clone grants the owner only `OWNER_ROLE` (1).** Every
   configuration and execute call from that account reverts
   `AccessManagedUnauthorized(address)` (`0x068ca9d8`) until the roles are
   granted through the vault's access manager: `ATOMIST_ROLE` (100) first,
   because it administers the others, then `FUSE_MANAGER_ROLE` (300) for
   configuration and `ALPHA_ROLE` (200) for `execute`.
3. **Register all three before the first `execute` on a market:**
   `add_fuses([...])`, `grant_market_substrates(market_id, [...])` and
   `add_balance_fuse(market_id, balance_fuse)`. Any order between them works;
   what is not optional is that all three precede `execute`. `execute` on a market with no
   balance fuse reverts `AddressEmptyCode(address)` (`0x9996b315`) with the
   zero address; an action outside the granted substrates reverts inside the
   fuse. A flash-loan fuse needs one more step: the lender calls back into the
   vault mid-`execute`, which reverts `HandlerNotFound()` (`0x4bf4de4e`) unless
   `update_callback_handler(handler, sender, selector)` registered a handler
   for that caller and selector. Morpho Blue (`MorphoFlashLoanFuse`) calls
   `onMorphoFlashLoan(uint256,bytes)`, served by `CallbackHandlerMorpho`; the
   Euler EVC calls `onEulerFlashLoan(bytes)` from an `EulerV2BatchFuse` batch,
   served by the Euler callback handler. Take the handler address from the
   chain's `addresses.json` in ipor-abi.
4. **A fresh clone is private.** `deposit` and `mint` revert
   `AccessManagedUnauthorized(address)` (`0x068ca9d8`) until either the
   depositor holds `WHITELIST_ROLE` (800), which keeps the vault private, or an
   Atomist calls `convert_to_public_vault()`, which opens deposits to every
   address and cannot be reverted. A vault run by its owner's own bot
   whitelists the depositor; only a vault that takes outside money goes public.
5. **Fuses are immutable and addresses are per chain.** A fuse cannot be
   upgraded; new strategies are composed from already-registered fuses, and a
   new fuse is needed only for an action no registered fuse covers. Factory,
   fuse and token addresses differ on every chain and so may the registry
   names for the same role: Base publishes both `BalanceFuseAaveV3` and
   `AaveV3WithPriceOracleMiddlewareBalanceFuse`, Arbitrum only the latter, so a
   name that resolves on one chain may not exist on the next. Resolve
   `(chain, name)` in `ipor-abi`; never reuse an address across chains.
   A registry entry is not a whitelist entry. Before adding or deploying a
   fuse, check the chain's Fuse Whitelist: `fusion fuse whitelist --chain base
   --market-id 11` or the MCP tool `fuse_whitelist` lists a market's active
   fuses. On-chain it is `IporFusionFuseWhitelistProxy` in the same
   `addresses.json`: `getFusesByMarketId(market_id)` returns a market's fuses,
   active and deprecated together, and only those whose
   `getFuseByAddress(fuse)` reports `fuseState` 1 (active) belong in a new
   vault. Use an active fuse when one covers the action. A redeployed or
   forked copy of a whitelisted fuse is never whitelisted, and the IPOR app
   shows its market as unknown; a fuse for an action no active fuse covers
   goes through the whitelist review at
   https://ipor.io/docs/build-on-fusion/integrating-a-new-market.md.
6. **`.send(ctx)` signs locally and needs a private key in the `Web3Context`;
   `.call(ctx)` previews without one.** Sending through a context built with
   `signer=` alone raises `ValueError("Private key required for sending
   transactions")`.

## Common errors

| Selector | Revert | What happened | Fix |
|---|---|---|---|
| `0x8745fbfd` | `DaoFeePackagesArrayEmpty()` | `clone()` was sent to `IporFusionFactoryImpl` | Send it to `IporFusionFactoryProxy` for that chain |
| `0x9996b315` | `AddressEmptyCode(address)` | `execute()` touched a market with no balance fuse | `add_balance_fuse(market_id, balance_fuse)` before the first `execute` on that market |
| `0x4bf4de4e` | `HandlerNotFound()` | A protocol called back into the vault during `execute()` (a flash loan) and no handler is registered for its address and selector | `update_callback_handler(handler, sender, selector)` before the first `execute` that triggers the callback |
| `0x068ca9d8` | `AccessManagedUnauthorized(address)` | The caller lacks the role the function requires: `FUSE_MANAGER` for `add_fuses`, `grant_market_substrates`, `add_balance_fuse`, `update_callback_handler`; `ALPHA` for `execute`; `WHITELIST` for `deposit` and `mint` on a private vault | `AccessManager.grant_role(role, account, Period(0))` from the role's admin (`OWNER` grants `ATOMIST`, `ATOMIST` grants the rest); for a reverting `deposit`, whitelist the depositor or convert the vault to public |
| `ValueError: Private key required for sending transactions` | SDK, before any transaction | `.send(ctx)` on a `Web3Context` without a key | `Web3Context.from_url(url, private_key=...)` or `Web3Context(RpcClient(url), chain_id, signer=..., private_key=...)` |
| `TransactionOutcomeUnknown`, `TransactionTimeout` | SDK, after the transaction was posted | The post or the receipt wait failed, or the node's answer to the post does not say what became of it (a timeout, "transaction not found", no JSON-RPC); the transaction may still land | Look up `exc.tx_hash` with `ctx.rpc.get_transaction_receipt` (or compare the signer's nonce) before sending again; a resend with `nonce=exc.nonce` lets at most one of them land, and while the first is pending a node typically accepts it only at higher fees |
| `TransactionRejected` | SDK, the node's answer to the post | The node answered the post with an error, usually a refusal ("nonce too low", "insufficient funds"); also an `RpcResponseError`, with the answer in `exc.message`, `exc.code` and `exc.data`. A node without the method raises `RpcMethodUnavailableError`; an "already known" answer is no error, `send` waits for the receipt | Look up `exc.tx_hash` first: a gateway may answer with an error after forwarding the post, or "nonce too low" after its repeat landed. If it did not land, fix the cause and send again |

## Quickstart

The path from nothing to a vault with a live position is eleven transactions,
all signed by the account that will own the vault. There is no shortcut in the
SDK: every one of them is mandatory. The invariants (`fusion://invariants`)
say what reverts when a step is skipped. Copy the walk and change only the
addresses.

## Install

```bash
pip install 'ipor-fusion[signer]'                           # SDK (Python 3.11+); [signer] signs with a private key
curl -L https://foundry.paradigm.xyz | bash && foundryup    # anvil, for fork tests
anvil --fork-url <BASE_RPC_URL> --chain-id 8453             # then point the SDK at :8545
```

The hosted read-only server at `https://mcp.ipor.io/mcp` and the bundled
`fusion-mcp` server inspect vaults; neither deploys, configures, deposits or
executes. Those go through the SDK below.

Operator tooling for a HyperCore vault (market 55, preview) calls the
Hyperliquid API through Hyperliquid's `hyperliquid-python-sdk`, which conflicts
with `ipor-fusion` on `eth-utils`. The README section "HyperCore with `hyperliquid-python-sdk`"
(https://github.com/IPOR-Labs/ipor-fusion.py/blob/main/README.md#hypercore-with-hyperliquid-python-sdk)
gives the uv override that installs both and the workaround for pip.

## The walk: clone, roles, market, access posture, deposit, execute

Base, USDC into Aave V3. Executed end to end on a Base fork with this SDK: all
eleven transactions land, the vault's idle USDC goes from 0 to the deposit
through `deposit()`, and its aToken balance rises after `execute`. Swap the
four addresses for another chain or market; keep the order.

```python
import os

from eth_account import Account

from ipor_fusion import (
    ERC20,
    AccessManager,
    Amount,
    FusionFactory,
    IporFusionMarkets,
    Period,
    PlasmaVault,
    Roles,
    Web3Context,
    parse_checksum_address,
    parse_fuse_address,
)
from ipor_fusion.fuses import AaveV3SupplyFuse

# A Base RPC, or an anvil fork of Base: anvil --fork-url <BASE_RPC_URL> --chain-id 8453
OWNER_PRIVATE_KEY = os.environ["OWNER_PRIVATE_KEY"]  # .send(ctx) signs locally; .call(ctx) previews need no key
owner = Account.from_key(OWNER_PRIVATE_KEY).address  # owns, configures and operates the vault
# from_url reads the chain id from the node and repeats a post only if it never
# reached one; Web3Context.send says what to do after a timeout.
ctx = Web3Context.from_url("http://localhost:8545", private_key=OWNER_PRIVATE_KEY)

# Generic addresses are ChecksumAddress; fuse addresses carry their role (FuseAddress).
FACTORY_PROXY = parse_checksum_address("0x1455717668fA96534f675856347A973fA907e922")  # IporFusionFactoryProxy, Base
USDC = parse_checksum_address("0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913")
SUPPLY_FUSE = parse_fuse_address("0x425683fA12d0B062A2b087a1625f7d1602b43804")  # SupplyFuseAaveV3, Base
BALANCE_FUSE = parse_fuse_address("0xf53f3EaFfDf67539256365cA7299540A98b60BA9")  # BalanceFuseAaveV3, Base

# 1. Deploy, then read the addresses actually created from the mined receipt.
#    Do not use a prior .call(ctx) preview: another clone can consume those CREATE
#    addresses before this transaction lands.
factory = FusionFactory(FACTORY_PROXY)
clone = factory.clone(
    asset_name="My Vault",
    asset_symbol="MV",
    underlying_token=USDC,
    redemption_delay_seconds=Period(0),
    owner=owner,
)
receipt = clone.send(ctx)
# The factory's admin can replace the component factories: read them at the receipt's block.
# If either call below raises, do not send another clone: this one was mined. A reorg may have
# moved it to another block, so fetch its receipt again:
#     from ipor_fusion import parse_tx_hash
#     new_receipt = ctx.rpc.get_transaction_receipt(parse_tx_hash(receipt["transactionHash"]))
# None: not mined again yet, ask later; if it stays None, do as after a timeout (see
# Web3Context.send). Status 0: it reverted, no vault exists. Status 1: repeat the two calls
# with `new_receipt` in place of `receipt`. If the decode raises again, a factory may have been
# replaced later in the same block: read the factories at new_receipt["blockNumber"] - 1 instead.
factories = factory.get_factory_addresses().call(ctx, block=receipt["blockHash"])
instance = factory.decode_clone_receipt(receipt, component_factories=factories)
vault_address = instance.plasma_vault
access_manager_address = instance.access_manager

# 2. Roles. The clone grants `owner` only OWNER_ROLE. ATOMIST first: it administers the rest.
am = AccessManager(access_manager_address)
am.grant_role(Roles.ATOMIST_ROLE, owner, Period(0)).send(ctx)
am.grant_role(Roles.FUSE_MANAGER_ROLE, owner, Period(0)).send(ctx)
am.grant_role(Roles.ALPHA_ROLE, owner, Period(0)).send(ctx)

# 3. Market, in this order: fuses -> substrates -> balance fuse.
vault = PlasmaVault(vault_address)
vault.add_fuses([SUPPLY_FUSE]).send(ctx)
usdc_substrate = bytes(12) + bytes.fromhex(USDC[2:])  # address right-aligned in bytes32
vault.grant_market_substrates(IporFusionMarkets.AAVE_V3, [usdc_substrate]).send(ctx)
vault.add_balance_fuse(IporFusionMarkets.AAVE_V3, BALANCE_FUSE).send(ctx)

# 4. Access posture. A fresh clone is private and deposit() reverts until one of these.
am.grant_role(Roles.WHITELIST_ROLE, owner, Period(0)).send(ctx)  # (a) own bot: whitelist the depositor
# vault.convert_to_public_vault().send(ctx)              # (b) outside money: ATOMIST-only, one-way

# 5. Fund and run the first strategy step. The depositor must already hold the USDC.
amount = Amount(1_000 * 10**6)  # raw units: 1,000 USDC at 6 decimals
ERC20(USDC).approve(vault_address, amount).send(ctx)
vault.deposit(amount, owner).send(ctx)
vault.execute([AaveV3SupplyFuse(SUPPLY_FUSE).supply(asset=USDC, amount=amount)]).send(ctx)
```

Notes on the walk:

- `clone` versus `clone_supervised`: same arguments; the supervised variant
  is gated by a maintenance role. Use `clone`.
- The balance fuse above is the `BalanceFuseAaveV3` entry of the registry
  for Base and is verified working on a fresh clone. Vaults already in
  production may register a different one for the same market; to match
  them, read `PlasmaVault(address).read_balance_fuses(ctx)` on such a vault.
- Substrate layouts are market-specific. For Aave V3 the substrate is the
  asset address right-aligned in 32 bytes; other markets use typed layouts,
  decoded by `ipor_fusion.substrates` and documented in the fuse libraries
  of the contracts repository.
- Give the bot its own key: grant `ALPHA_ROLE` to the bot's address instead
  of `owner`, and keep the owner key offline.

## Factory proxies per chain

`clone()` goes to the proxy column. The implementation column is listed only
so you recognise and avoid it. Verify against `ipor-abi` before use; the
registry is the source of truth and is regenerated on release.

| Chain | Chain id | `IporFusionFactoryProxy` (use) | `IporFusionFactoryImpl` (reverts) | Vault tooling | Verified |
|---|---|---|---|---|---|
| Ethereum | 1 | `0xcd05909C4A1F8E501e4ED554cEF4Ed5E48D9b852` | `0x14d120C365Debd920eaDf0a7AC31e659Bc58217b` | validated | implementation slot |
| Flare | 14 | `0xE75F3565D67645775351A9886F2b598f07d1860B` | `0x6C1ff6eBf5e92Dbc5591E7cCF455829De9C46579` | factory only | implementation slot |
| BSC | 56 | `0x1FF46189e9A62b33Cf203AE6286ffAf118B3fE5F` | `0x4D42F5a00F222381D88d059e2c1b3557EeE14E1D` | validated | implementation slot |
| Unichain | 130 | `0xC9b4E839e86284C558791C13Bda97999fc49aF63` | `0x73c7CA802403BB21e9608C937c556C04d5eeBAD6` | validated | implementation slot |
| Polygon | 137 | `0x7348b2C9A09c1a35eE7276Be22290493E99db58C` | `0x645373A672a324Bc2866101384fb54ac6FD14475` | validated | implementation slot |
| Monad | 143 | `0x62DFfe8bCaaf7960f858a4f7dDC83cc98F04cEDC` | `0x1017f0032460B3c8FBB92Bfd350F708Ff6229137` | validated | implementation slot |
| HyperEVM | 999 | `0x6bBc827F34b4e862d15215ABd4AC0E3886181665` | `0x010430cbdE2Bb8ACC48D7aDfbEb99812E83f1156` | validated | implementation slot |
| Robinhood | 4663 | `0xDF7A590b60072476E355A8EfF33e4872440bDc7C` | `0x9d897beA78F8747d8f9C45d5734089ca7225AE90` | validated | implementation slot |
| Base | 8453 | `0x1455717668fA96534f675856347A973fA907e922` | `0x378fEb2E96082FB965E2BB922AEE484d07c14014` | validated | implementation slot |
| Plasma | 9745 | `0x70d41759FBF90fB63c88197217cB08F93a1c65CB` | `0x346DA190c60d6101B77DA613a252c7aE25A7a120` | validated | implementation slot |
| Arbitrum | 42161 | `0x134fCAce7a2C7Ef3dF2479B62f03ddabAEa922d5` | `0x86C8Ea8800EB6bc8C846c3e0230178520a0ED721` | validated | implementation slot |
| Avalanche | 43114 | `0xa00b6379833D77fA9C9497b32dae00dF39Ac751e` | `0x0f358Bb3d14AB911dBfAF4d9061097e7F5Cf123F` | validated | implementation slot |
| Ink | 57073 | `0xEC53f69Bd1D991a2F99e96DE66E81D0E42A61D8D` | `0xEF774B9767cC9FC813A2b595BE870A13D5B367C0` | validated | implementation slot |
| Katana | 747474 | `0xc29b8D591d6a3f109Ca7ba384F2e00162866D37B` | `0x4a4De6e86AD0d0546F55B595cA75f55803D940bA` | validated | implementation slot |

A deployed factory is not the same as supported tooling. "Validated" chains are
`SUPPORTED_CHAIN_IDS` (`ipor_fusion.chains`): `fusion vault info`/`validate`
and `fetch_vault_data` run there. On a "factory only" chain `clone()` works,
but the vault tooling raises `UnsupportedChainError` until the chain is
validated. "Implementation slot" means the proxy's EIP-1967 implementation
slot was read on chain and matches the registry's `IporFusionFactoryImpl`.
The factory implementations are upgraded in place, so the implementation
column changes with releases while the proxy stays.

Resolve fuse addresses by registry name and chain from `ipor-abi`
(`SupplyFuseAaveV3`, `BalanceFuseAaveV3`, ...):
`fetch_address_registry(ChainId(8453)).address("SupplyFuseAaveV3")` in the SDK,
`fusion address lookup SupplyFuseAaveV3 --chain base`, or the MCP tool
`address_lookup` (the hosted server's `fusion_address_lookup`). The SDK class
for a registry name swaps the parts: `SupplyFuseAaveV3` is `AaveV3SupplyFuse`.
Then confirm the fuse is active in the chain's Fuse Whitelist with
`fusion fuse whitelist` or the MCP tool `fuse_whitelist` (invariant 5).

## Pointers

- Documentation: https://ipor.io/docs/build-on-fusion
- SDK: https://github.com/IPOR-Labs/ipor-fusion.py (PyPI `ipor-fusion`);
  `tests/test_simulate_vault_from_scratch_base.py` runs this walk in one
  `eth_simulateV1` batch
- Contract ABIs and per-chain addresses: https://github.com/IPOR-Labs/ipor-abi
- Contracts: https://github.com/IPOR-Labs/ipor-fusion
- A strategy bot that operates an existing vault:
  https://github.com/IPOR-Labs/ipor-fusion-alpha-example
- Read-only inspection of any live vault, no key needed:
  `https://mcp.ipor.io/mcp`. The `fusion-mcp` server bundled with the SDK
  (`pip install 'ipor-fusion[mcp]'`) serves this guide as the resources
  `fusion://glossary`, `fusion://architecture`, `fusion://invariants` and
  `fusion://quickstart`
