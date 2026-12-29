# Public API

Read before adding, moving, renaming or removing a public name. See also
[AGENTS.md](../../AGENTS.md) and README, "Public API and stability".

- Every stable public symbol is imported and listed in `ipor_fusion.__all__`; a
  symbol of a stable subpackage (`core`, `config`, `fuses`, `readers`) also goes in
  that subpackage's `__all__`.
- Preview features (`PREVIEW_FEATURES`) export only from their own subpackages,
  never from the top level: crosschain from `crosschain` (`crosschain.fuses`,
  `.ccip`, `.stargate`), HyperCore from `hypercore`, Hyperlend from `hyperlend`
  (these re-export from `fuses/` and `readers/` modules; those subpackages do not
  list them). Their exceptions stay in `errors` and the top level.
  `ipor_fusion.guide` keeps its own namespace.
- Public modules, importable for the names they define and the moved names README
  lists: `about`, `cache`, `chains`, `dependency_graph`, `errors`, `explorer`,
  `field_docs`, `fuse_whitelist`, `market_ids`, `market_info`, `morpho_api`,
  `preflight`, `registry`, `substrates`, `types`, `validation`, `vault_data`,
  `vault_info`.
- Internal: `cli`, `mcp`, every other module and every submodule of a public
  subpackage (`core.contract`, `fuses.base`, ...).
- Adding or removing a name updates the snapshots in `tests/test_public_api.py`
  (every `__all__`, and the names each public module keeps by path); moving a name
  out of a public module leaves a re-export there.
- A project type used in a public signature or field is exported too
  (`tests/test_public_type_reachability.py`).
