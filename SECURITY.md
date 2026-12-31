# Security policy

`ipor-fusion` builds, signs and sends transactions that move Plasma Vault capital,
and its readers and validators are what people check a vault with before they act.
A flaw in either can cost funds. Please report one privately.

## Reporting a vulnerability

Email **<security@ipor.io>**. Do not open a public issue, pull request or
discussion, and do not report through Discord, Telegram, X or a direct message to
a team member. It is the channel IPOR Labs publishes for the whole protocol; what
happens after a report and the disclosure guidelines are on
[Security and Audits](https://ipor.io/docs/build-on-fusion/developer-guide/security-and-audits).

Include:

- the version (`pip show ipor-fusion`) and how you installed it;
- what an attacker can do, and what they need for it: a node's answer, calldata, a
  contract's name or revert reason, a configuration file, an MCP client;
- steps to reproduce, ideally a script or a failing test, with the chain and block
  when it depends on chain state.

Leave out private keys, RPC API keys and provider URLs. Do not test on vaults or
funds that are not yours: `VaultSimulator` (`eth_simulateV1`) or a local fork
reproduces most issues without a transaction.

## Scope

In scope, in this repository:

- the `ipor_fusion` package as published on PyPI: fuse encoders, readers,
  validation and preflight, simulation, and transaction signing and sending;
- the `fusion` command-line tool, including how it stores its configuration;
- the local `fusion-mcp` server.

For example: calldata that encodes something other than what the caller asked for;
a reader, decoder or validator that reports what the chain's answer does not say,
or that text set by a contract's deployer (a name, a symbol, a revert reason) can
steer; a private key, provider URL or API key that reaches a log, an error message
or a tool's output.

Reported to the same address, but not part of this repository:

- the IPOR Fusion smart contracts
  ([IPOR-Labs/ipor-fusion](https://github.com/IPOR-Labs/ipor-fusion)), the IPOR web
  application and IPOR-operated services such as the hosted MCP server. Their scope
  is on [Security and Audits](https://ipor.io/docs/build-on-fusion/developer-guide/security-and-audits).

Not a vulnerability of this SDK:

- a flaw in a dependency or in a protocol a vault integrates with. Report it
  upstream, and tell us if it affects the SDK or a vault;
- chain state misreported by the RPC provider a context points at: the SDK trusts
  that node for what the chain holds;
- what the holder of a configured private key can do with it.

## Supported versions

Only the latest stable release on [PyPI](https://pypi.org/project/ipor-fusion/)
gets security fixes, as a new release. Earlier versions, earlier major versions
included, are not patched: upgrade to the latest release.

Development builds (`X.Y.Z.devN`) are not supported releases. A fix reaches them
with the next build from `main`.
