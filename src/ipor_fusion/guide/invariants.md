# IPOR Fusion invariants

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
| `ValueError: Private key required for sending transactions` | SDK, before any transaction | `.send(ctx)` on a `Web3Context` without a key | `Web3Context.from_url(url, private_key=...)` or `Web3Context(w3, chain_id, signer=..., private_key=...)` |
| `TransactionOutcomeUnknown`, `TransactionTimeout` | SDK, after the transaction was posted | The post or the receipt wait failed; the transaction may still land. On a provider that repeats the post, a node's rejection arrives as `TransactionOutcomeUnknown`, with the rejection as `exc.__cause__` | Look up `exc.tx_hash` with `ctx.web3.eth.get_transaction_receipt` (or compare the signer's nonce) before sending again; a resend with `nonce=exc.nonce` lets at most one of them land, and while the first is pending a node typically accepts it only at higher fees |
| `TransactionRejected` | SDK, the node's answer to the post | On a provider that posts once, the node answered the post with an error that web3 raises as a plain `Web3RPCError`, usually a refusal ("nonce too low", "insufficient funds"); also a `Web3RPCError`, with the answer in `exc.rpc_response`. A class web3 picks for the answer (`MethodUnavailable`, `RequestTimedOut`, `TransactionNotFound`) propagates unchanged; an "already known" answer is no error, `send` waits for the receipt | Look up `exc.tx_hash` first: a gateway may answer with an error after forwarding the post, or "nonce too low" after its repeat landed. If it did not land, fix the cause and send again |
