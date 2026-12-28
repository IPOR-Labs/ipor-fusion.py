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
- **Reverts.** Only an answer that says the contract reverted is a
  `ContractRevertError`. web3 also took an `eth_call` error with `"data": null` or an
  object there for a revert, a rate limit included, so an optional getter could read
  as missing when the node had only refused the request.
- **Malformed answers** raise `MalformedRpcResponseError`; some used to escape as a
  `KeyError` or an ABI decoding error.
- **`extraData`** of a proof-of-authority block stays under `extraData`; it is not
  moved to `proofOfAuthorityData`.
