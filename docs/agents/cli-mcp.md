# CLI and MCP

Read before adding or changing a command, MCP tool, JSON document or fee wording.
The rules are in [AGENTS.md](../../AGENTS.md).

## Commands and tools

- `fusion address` (lookup, names, list; ipor-abi registry via `registry.py`),
  `fusion config` (set-provider, set-etherscan-key, show), `fusion fuse` (whitelist;
  via `fuse_whitelist.py`), `fusion market` (morpho-blue, meta-morpho), `fusion
  vault` (add, remove, list/ls, info, validate, role-accounts, oracle-mapping,
  preflight), `fusion changelog`.
- Read-only tools: `vault_info`, `vault_validate`, `vault_preflight`, `vault_list`,
  `vault_role_accounts`, `vault_oracle_mapping`, `market_morpho_blue`,
  `market_meta_morpho`, `address_lookup`, `address_names`, `address_list`,
  `fuse_whitelist`, `config_show`, `server_info`.
- Argument types `ChainArg`, `BlockArg`. Clients fill optional integers with `0`;
  genesis never holds a vault, hence block `0` = latest.
- The return type becomes `outputSchema`; the docstring keeps only a one-line
  summary, behavioral notes and cost warnings (repeated schema prose drifts).

`set-provider` and `config_set_provider` share `config_store.provider_chain`: a
node of another chain than the one given is refused, a silent one is saved and
reported as unchecked (one attempt, `CHECK_TIMEOUT_S`), and no message quotes
the request's exception text, which carries the URL.

## Fetching and caching

`vault info` runs independent pipelines (vault/asset, fees, WithdrawManager,
markets, roles) concurrently on a `ThreadPoolExecutor`, each a short chain of
`Multicall3` batches. A `from_url` context bounds requests in flight
(`max_concurrent_requests`, default 8; an `InFlightLimit` shares one bound across
contexts) whatever the pool nesting, so a new fan-out needs no limit of its own.
Contract names, token symbols and decimals and deployment blocks are cached per
chain in `$XDG_CACHE_HOME/ipor-fusion/contract_cache.json`
(`<chain>:<address>:<field>` keys); tests redirect it with
`monkeypatch.setenv("XDG_CACHE_HOME", ...)` or inject a cache.

## Fee labels

As in the app's "Fees And Limits" table (a vault's page on app.ipor.io), in CLI
output, JSON notes and MCP descriptions, so a question in the app's words matches.
JSON keys mirror the contracts, so a description names the getter beside the label.

| Label | Getter |
|---|---|
| Management Fee | `getManagementFeeData` |
| Performance Fee | `getPerformanceFeeData` |
| Onboarding Contribution | FeeManager `getDepositFee` |
| Offboarding Contribution for Scheduled Withdrawals | WithdrawManager `getRequestFee` |
| Offboarding Contribution for Instant Withdrawals | `getWithdrawFee` |

## JSON documents

- `mcp/models.py` is the source of the published JSON schema. The SDK builder returns
  its TypedDict (`build_vault_info_json`, `build_vault_validation_json`, the `fusion
  market` builders) and the tool validates it into the mirroring model.
- `TestTypedDocumentsMirrorModels` (`test_mcp_models.py`) holds every TypedDict to
  its model block by block, a union block (`deployment`, `position_breakdown`,
  `source_detail`) shape by shape.
- Every block is a model; one whose optional keys the producer omits is a `_Sparse`
  model, dumping only the fields given, so the key stays absent rather than null.
  `TestNestedBlocksDumpVerbatim` pins that typed blocks dump exactly what the
  producer wrote.
- Substrate entries stay open-ended on both sides (`SubstrateEntryJson`,
  `dict[str, str | bool]`): each decoder adds its own fields.
