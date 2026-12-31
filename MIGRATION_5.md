# Migrating to ipor-fusion 5.0

5.0 replaces web3 with the SDK's own JSON-RPC client, `RpcClient`, and no longer
installs web3. `eth-account` moves to the `signer` extra. Code that only builds a
context with `Web3Context.from_url` and runs wrappers on it needs no change, except in
its `except` clauses and, if it passes a `private_key`, in what it installs.

> **An `except` clause that names a web3 exception stops matching without an
> error.** `except Web3RPCError` still imports where web3 is installed, and never
> catches what the SDK raises. Search for `web3.exceptions` first.

## Checklist

1. If you pass a `private_key`, install `ipor-fusion[signer]`; without it the
   `Web3Context` constructor raises `ImportError`. If your own code imports web3 or
   `eth_account`, declare that package in your own dependencies.
2. Replace web3 exceptions around SDK calls ([Exceptions](#exceptions)).
3. Replace `ctx.web3` with `ctx.rpc` ([The client](#the-client)).
4. Replace `Web3Context(web3, ...)`, `VaultSimulator(web3, ...)` and other calls that
   took a `Web3` with an `RpcClient`.
5. Replace types from `web3.types` ([Types](#types)).
6. Read [Behavior changes](#behavior-changes) if you send transactions.
7. Replace `fetch_market` and `fetch_vault` ([The Morpho API client](#the-morpho-api-client)).

## The client

```python
from ipor_fusion import RpcClient, Web3Context

ctx = Web3Context.from_url("https://YOUR_NODE")  # unchanged
rpc = RpcClient("https://YOUR_NODE", timeout_s=30)
```

| 4.x | 5.0 |
|---|---|
| `ctx.web3` | `ctx.rpc` |
| `Web3Context(Web3(Web3.HTTPProvider(url)), chain_id)` | `Web3Context(RpcClient(url), chain_id)` |
| `web3=` (`Web3Context`, `VaultSimulator`, `get_logs_adaptive`, `find_creation_block`, ...) | `rpc=` |
| `ctx.web3.eth.block_number`, `.chain_id`, `.gas_price` | `ctx.rpc.block_number()`, `.chain_id()`, `.gas_price()` |
| `ctx.web3.eth.get_block(n)` | `ctx.rpc.get_block(n)` |
| `ctx.web3.eth.call(tx)`, `.get_code(address)`, `.get_storage_at(address, slot)` | the block is required: `ctx.rpc.call(tx, "latest")`, `.get_code(address, "latest")`, `.get_storage_at(address, slot, "latest")` |
| `ctx.web3.eth.get_transaction_receipt(h)` raises `TransactionNotFound` | `ctx.rpc.get_transaction_receipt(h)` returns `None` |
| `ctx.web3.eth.wait_for_transaction_receipt(h)` raises `TimeExhausted` | `ctx.rpc.wait_for_receipt(h)` returns `None` |
| `ctx.web3.provider.make_request(method, params)["result"]` | `ctx.rpc.request(method, params)`, which raises on an error answer |
| `InFlightLimit(n).install(web3)`, `.middleware` | `RpcClient(url, slots=InFlightLimit(n))` |

`RpcClient` has the methods the SDK calls and no others: no contracts, ENS,
subscriptions or batches. For those, use web3 beside the SDK.

Middleware and custom providers have no equivalent. To change the transport (other
headers, a cache, recorded answers), subclass `RpcClient` and override `request`; the
other methods all go through it and keep decoding.

## Exceptions

Every one below derives from `RpcError` and `IporFusionError`.

| 4.x (web3) | 5.0 (`ipor_fusion`) |
|---|---|
| `Web3Exception` | `RpcError` |
| `Web3RPCError` | `RpcResponseError` (`message`, `code`, `data`) |
| `ContractLogicError`, `ContractCustomError` | `ContractRevertError` (`message`, `data`) |
| `ContractPanicError` | `PanicRevertError` |
| `MethodUnavailable` | `RpcMethodUnavailableError` |
| `RequestTimedOut` | `RpcTimeoutError` |
| `BadResponseFormat` | `MalformedRpcResponseError` |
| `BlockNotFound` | `BlockNotFoundError` |
| `TransactionNotFound` | `TransactionNotFoundError` |
| `TimeExhausted` from `send` | `TransactionTimeout` |

`ContractRevertError` is not an `RpcResponseError`: 4.x code that caught
`Web3RPCError` did not catch a `ContractLogicError` either. When no usable HTTP
answer came, `requests` exceptions still pass through.

`TransactionTimeout` is no longer a `TimeExhausted`, and `TransactionRejected` is an
`RpcResponseError` instead of a `Web3RPCError`: `exc.rpc_response` and
`exc.user_message` are gone, `exc.code` and `exc.data` hold the answer.

## Types

| 4.x (`web3.types`) | 5.0 (`ipor_fusion`) |
|---|---|
| `BlockIdentifier` | `BlockId` |
| `TxReceipt`, `LogReceipt`, `BlockData`, `TxData` | `RpcReceipt`, `RpcLog`, `RpcBlock`, `RpcTransaction` |
| `TxParams` | `TransactionParams`; `CallParams` for a call |
| `FilterParams` | `LogFilter` |
| `Timestamp`, `Nonce`, `Wei` | `Timestamp`, `Nonce`, `Wei` |

Receipts, logs and blocks are plain dicts: `receipt["status"]` works as before,
`receipt.status` does not.

## Behavior changes

- **Sending.** A timeout or a "transaction not found" answer to the post raises
  `TransactionOutcomeUnknown`, with the transaction's hash and nonce; in 4.x web3's
  own exception passed through without them.
- **Receipt wait.** `send` still waits 120 s for the receipt; `receipt_timeout_s` on
  `Web3Context` or `Web3Context.from_url` changes that. Between two requests for
  the receipt it pauses 0.1 s during the first second and longer after that, a
  tenth of the time already waited and at most 2 s, where web3 paused 0.1 s
  throughout. `ctx.rpc.wait_for_receipt` follows the same schedule: `poll_s` is its
  first and shortest pause, not a fixed one as web3's `poll_latency` was. Pass
  `max_poll_s` equal to `poll_s` to keep the pause fixed.
- **Reverts.** Only an answer that says the contract reverted is a
  `ContractRevertError`. web3 also took an `eth_call` error with `"data": null` or an
  object there for a revert, a rate limit included, so an optional getter could read
  as missing when the node had only refused the request.
- **Malformed answers** raise `MalformedRpcResponseError`; some used to escape as a
  `KeyError` or an ABI decoding error.
- **Retries.** A read that fails in a way that may pass is still repeated up to
  four times, with a pause that doubles from 0.125 s. Each pause is now drawn
  between half and one and a half of that, so requests that failed together do not
  come back together, and a `Retry-After` header adds the wait it asks for, at most
  5 s per repeat: against a provider that sends one, a read can take about 20 s
  longer before it fails.
- **`extraData`** of a proof-of-authority block stays under `extraData`; it is not
  moved to `proofOfAuthorityData`.

## The Morpho API client

`fetch_market` and `fetch_vault` are gone, with `MorphoApiMarket`, `VaultAllocation`,
`MorphoApiError` and `morpho_api.MORPHO_API_URL`. Morpho removed fields both queries
asked for, so neither returned data any more, and retires the API on 2027-01-31.
Read the chain instead; the chain id comes from the context, not from an argument.

| 4.x | 5.0 |
|---|---|
| `fetch_vault(address, chain_id)` | `read_morpho_vault(ctx, address)`, the same `VaultV1Info` / `VaultV2Info` |
| `fetch_market(market_id, chain_id)` | `MorphoReader(morpho_blue_address(ctx.chain_id))`, below |
| `except MorphoApiError` | `MorphoVaultNotFoundError`, `MorphoMarketNotFoundError`; node failures raise `RpcError` |

```python
from ipor_fusion import (
    MorphoReader,
    Web3Context,
    morpho_blue_address,
    parse_morpho_market_id,
)

ctx = Web3Context.from_url("https://YOUR_NODE")
market_id = parse_morpho_market_id("0x...")  # your market
reader = MorphoReader(morpho_blue_address(ctx.chain_id))
params, state = reader.read_existing_market(ctx, market_id)
rates = reader.read_rates_from(ctx, state, params)
```

| `MorphoApiMarket` | From the chain |
|---|---|
| `lltv`, `loan_token`, `collateral_token`, `oracle`, `irm` | the same names on `params` |
| `supply_assets`, `borrow_assets` | `state.total_supply_assets`, `state.total_borrow_assets` |
| `liquidity_assets` | `state.total_supply_assets - state.total_borrow_assets` |
| `fee_wad` | `state.fee` |
| `utilization`, `supply_apy`, `borrow_apy` | the same names on `rates` |
| `timestamp` | `state.last_update`, the last interest accrual rather than the time of the read |
| `loan_symbol`, `loan_decimals`, `collateral_symbol`, `collateral_decimals` | `ERC20(token).symbol()` / `.decimals()` |
| `vaults` | no replacement |

`state` holds what Morpho Blue stores: its totals do not include the interest since
`last_update`.

**The vaults supplying a market have no replacement:** the chain keeps no list of
them. For a MetaMorpho V1 vault you already know, `read_morpho_vault` gives what a
`VaultAllocation` held: name, asset, total assets and allocators, `supply_assets`
and `supply_cap` of each market of its withdraw queue (`allocations`), the
PublicAllocator fee and admin (`public_allocator`) and the flow caps
(`public_allocator_flow_caps`, `(max_in, max_out)` per market). Allocators come from
the vault's events: when those cannot be read, the list is empty and
`event_scan_error` says why.
