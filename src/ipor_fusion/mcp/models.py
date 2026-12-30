"""Pydantic response models for MCP tools.

Tool functions in mcp/server.py return instances of these models. FastMCP
serializes them via model_dump() and exposes their JSON schema to the LLM.

Design notes:
- Top-level shapes are strictly typed for LLM schema clarity.
- Runtime imports stay pydantic-only — plus `ipor_fusion.types` and
  `ipor_fusion.field_docs`, dependency-light leaves (shared Literal
  vocabularies and shared field documentation live there).
  Heavier SDK types appear only under TYPE_CHECKING (or deferred inside
  methods), and on-chain addresses are plain `str`, not eth_typing NewTypes.
  Enforced by test_mcp_models.py::TestModelsImportGraph.
- Every block is a model, one per shape of the SDK's TypedDict documents (a
  block with several shapes, such as an oracle node's source_detail, is a
  union of them). The one open-keyed block is a substrate entry,
  dict[str, str | bool]: each decoder adds its own keys, some named after a
  unit, and ``error`` is True on a raw substrate but a message from a decoder.
- A block whose keys the producer omits when it has no value (a breakdown
  amount without token metadata, a share price without a USD price) is a
  `_Sparse` model: it dumps only the fields it was given, so the published
  JSON keeps the key absent rather than null.
- Models use extra="forbid": any new field added to build_vault_info_json that
  is not declared here will fail VaultInfoResponse.model_validate(). The SDK
  types its documents as TypedDicts (`VaultInfoJson`, `VaultDiffJson`,
  `MorphoBlueMarketJson`, `MetaMorphoV1Json` / `MetaMorphoV2Json`); these
  models stay the source of the published JSON schema.
  test_mcp_models.py::TestTypedDocumentsMirrorModels holds each TypedDict to
  its model block by block, its pyright-checked
  `_full_vault_info_dict` fixture is a `VaultInfoJson`, and the producer
  contract check in test_cli_commands.py::TestVaultInfoJson::test_json_output
  validates the real build_vault_info_json output against this model.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    TypeAdapter,
    model_serializer,
)

from ipor_fusion.field_docs import DOCS
from ipor_fusion.types import (
    ZERO_ADDRESS,
    AssetSource,
    ChainId,
    Check,
    MappingStatus,
    MarketId,
    NodeStatus,
    PreflightCheck,
    RoleId,
    Severity,
    Verdict,
)

if TYPE_CHECKING:
    from ipor_fusion.about import ChangelogEntry
    from ipor_fusion.readers.oracle_mapping import OracleMapping, OracleNode


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Sparse(_Base):
    """A block whose optional keys are absent, not null, when unset: it dumps
    only the fields it was given."""

    @model_serializer(mode="wrap")
    def _given_fields_only(
        self, handler: SerializerFunctionWrapHandler
    ) -> dict[str, object]:
        dumped: dict[str, object] = handler(self)
        return {k: v for k, v in dumped.items() if k in self.model_fields_set}


# ---------------------------------------------------------------------------
# Shared building blocks
# ---------------------------------------------------------------------------


class Amount(_Sparse):
    """Token amount with both raw and formatted representations."""

    raw: int | str = Field(description="Raw on-chain integer (or 'unlimited').")
    formatted: str = Field(description="Human-readable decimal string.")
    usd: float | None = Field(
        default=None, description="USD value; null when no oracle price."
    )


class AmountWithPercent(Amount):
    percent: float | None = Field(
        default=None,
        description=(
            "abs(delta) as a percent of on-chain totalAssets. Also 0.0 when "
            "totalAssets is 0 and delta.raw is not, where no percentage exists: "
            "read delta.raw before treating 0.0 as agreement."
        ),
    )


class AssetInfo(_Base):
    address: str
    symbol: str
    decimals: int
    price_usd: float | None = Field(
        default=None, description="Underlying-asset USD price; null when no oracle."
    )


class Managers(_Base):
    access: str | None
    price_oracle: str | None
    rewards: str | None
    withdraw: str | None = Field(
        description="WithdrawManager address; null when the vault has none, and "
        "when it could not be read (a health_check warning then names "
        "withdraw_manager).",
    )
    fee: str | None = Field(
        default=None,
        description="FeeManager address; null when the vault has no fee "
        "account configured or the FeeManager could not be resolved from it.",
    )


# ---------------------------------------------------------------------------
# Fees
# ---------------------------------------------------------------------------

_FEE_DOCS = DOCS["fees"]
_HYPERCORE_DOCS = DOCS["hypercore"]


class FeeRecipientEntry(_Base):
    """One named recipient of a performance or management fee."""

    recipient: str
    fee_percent: float = Field(description="This recipient's cut, as a percent.")
    fee_bps: int = Field(description="The same cut in basis points (10000 = 100%).")


class HighWaterMark(_Base):
    """Performance-fee high-water mark and its update schedule."""

    high_water_mark: int = Field(
        description="Exchange rate the performance fee is measured against, as "
        "stored: the raw underlying-asset units one whole share converts to, "
        "times high_water_mark_scale."
    )
    high_water_mark_scale: int = Field(
        default=1,
        description="Factor the stored mark is multiplied by, read from the "
        "FeeManager (HIGH_WATER_MARK_SCALE); 1 on a FeeManager that stores the "
        "mark unscaled.",
    )
    assets_per_share: str | None = Field(
        default=None,
        description="The mark as a decimal amount of the underlying asset per "
        "whole share, at most six decimals.",
    )
    last_update_timestamp: int = Field(
        description="Unix timestamp of the last high-water-mark update; 0 if "
        "never updated."
    )
    last_update_utc: str | None = Field(
        description="last_update_timestamp as an ISO-8601 UTC string; null when "
        "that timestamp is 0."
    )
    update_interval_seconds: int = Field(
        description="Minimum interval between high-water-mark updates."
    )


class FeesSection(_Base):
    """Every fee the vault can charge, the Onboarding and Offboarding
    Contributions included.

    Every key is always present. On a fee value, `null` means "not known" —
    the vault has no withdraw manager, or its FeeManager predates the getter;
    a fee that is genuinely not charged reads 0, never null. On the two
    address fields it also covers a genuine absence, i.e. no fee account
    configured. Scale suffixes: `*_wad` is WAD (1e18 = 100%), `*_bps` is
    basis points (10000 = 100%).

    Each `*_note` field repeats its sibling's description as payload text, for
    consumers that never see this schema. Both are read from
    `ipor_fusion.field_docs.DOCS`, so the producer emits exactly the prose
    this schema publishes; the notes carry no descriptions of their own
    precisely because they *are* the description.
    """

    fee_manager: str | None = Field(description=_FEE_DOCS["fee_manager"])
    fee_manager_note: str
    ipor_dao_fee_recipient: str | None = Field(
        description=_FEE_DOCS["ipor_dao_fee_recipient"]
    )
    ipor_dao_fee_recipient_note: str

    deposit_fee_percent: float | None = Field(
        description=_FEE_DOCS["deposit_fee_percent"]
    )
    deposit_fee_wad: int | None
    deposit_fee_percent_note: str

    request_fee_percent: float | None = Field(
        description=_FEE_DOCS["request_fee_percent"]
    )
    request_fee_wad: int | None
    request_fee_percent_note: str

    withdraw_fee_percent: float | None = Field(
        description=_FEE_DOCS["withdraw_fee_percent"]
    )
    withdraw_fee_wad: int | None
    withdraw_fee_percent_note: str

    performance_fee_percent: float | None = Field(
        description=_FEE_DOCS["performance_fee_percent"]
    )
    performance_fee_bps: int | None
    performance_fee_percent_note: str
    performance_fee_manager_percent: float | None = Field(
        description=_FEE_DOCS["performance_fee_manager_percent"]
    )
    performance_fee_manager_percent_note: str
    performance_fee_recipients: list[FeeRecipientEntry] | None = Field(
        description=_FEE_DOCS["performance_fee_recipients"]
    )
    performance_fee_recipients_note: str
    high_water_mark: HighWaterMark | None = Field(
        description=_FEE_DOCS["high_water_mark"]
    )
    high_water_mark_note: str

    management_fee_percent: float | None = Field(
        description=_FEE_DOCS["management_fee_percent"]
    )
    management_fee_bps: int | None
    management_fee_percent_note: str
    management_fee_manager_percent: float | None = Field(
        description=_FEE_DOCS["management_fee_manager_percent"]
    )
    management_fee_manager_percent_note: str
    management_fee_recipients: list[FeeRecipientEntry] | None = Field(
        description=_FEE_DOCS["management_fee_recipients"]
    )
    management_fee_recipients_note: str
    management_fee_last_update_timestamp: int | None = Field(
        description=_FEE_DOCS["management_fee_last_update_timestamp"]
    )
    management_fee_last_update_utc: str | None
    management_fee_last_update_timestamp_note: str
    unrealized_management_fee: Amount | None = Field(
        description=_FEE_DOCS["unrealized_management_fee"]
    )
    unrealized_management_fee_note: str


# ---------------------------------------------------------------------------
# Withdraw manager
# ---------------------------------------------------------------------------

_WM_DOCS = DOCS["withdraw_manager_details"]


class PendingRequestEntry(_Base):
    """One scheduled withdrawal awaiting execution."""

    account: str
    shares: Amount
    end_withdraw_window_timestamp: int = Field(
        description="Unix timestamp at which this request's withdrawal window closes."
    )
    end_withdraw_window_utc: str | None = Field(
        description="end_withdraw_window_timestamp as an ISO-8601 UTC string; "
        "null for a time past the year 9999, which ISO-8601 cannot write."
    )
    remaining_seconds: int = Field(
        description="Seconds of window left at the queried block; 0 once closed."
    )
    can_withdraw: bool = Field(
        description="True when the request can be executed at the queried block: "
        "the window is open and a releaseFunds() call has happened since the "
        "request was made."
    )
    assets: Amount | None = Field(
        default=None,
        description="What `shares` currently converts to; null when the "
        "conversion read failed.",
    )


class WithdrawManagerDetails(_Base):
    """Scheduled-withdrawal state: the release window and what is queued in it.

    The two Offboarding Contributions are NOT here; they live in the top-level
    `fees` object alongside the Onboarding Contribution, so one object answers
    what the vault costs. `fees_note` is that cross-reference, and is the one
    `*_note` field with no sibling of its own.
    """

    withdraw_window_seconds: int = Field(
        description=_WM_DOCS["withdraw_window_seconds"]
    )
    withdraw_window_seconds_note: str
    fees_note: str
    shares_to_release: Amount = Field(description=_WM_DOCS["shares_to_release"])
    shares_to_release_note: str
    last_release_funds_timestamp: int = Field(
        description=_WM_DOCS["last_release_funds_timestamp"]
    )
    last_release_funds_utc: str | None
    last_release_funds_timestamp_note: str
    pending_requests: list[PendingRequestEntry] | None = Field(
        description="Requests whose window has not yet closed, one per account; "
        "null when the WithdrawRequestUpdated log scan could not complete."
    )
    total_pending_shares: Amount | None = Field(
        description=_WM_DOCS["total_pending_shares"]
    )
    total_pending_shares_note: str


class FuseEntry(_Sparse):
    address: str
    contract: str = Field(
        description="Contract name resolved via Etherscan; '?' if unknown."
    )
    market_id: MarketId | None = Field(
        default=None,
        description="Market this fuse serves; absent when the fuse exposes none.",
    )
    market: str | None = Field(
        default=None,
        description="Human-readable market name (falls back to the id as string).",
    )


class BreakdownAmount(_Sparse):
    """One position amount; symbol, decimals and formatted are absent without
    the token's metadata, usd also without its oracle price."""

    raw: int
    token: str
    symbol: str | None = None
    decimals: int | None = None
    formatted: str | None = None
    usd: float | None = None


class MorphoBreakdownEntry(_Base):
    """One Morpho Blue market of a balance fuse."""

    morpho_market_id: str
    collateral_symbol: str | None
    loan_symbol: str | None
    collateral: BreakdownAmount
    borrow: BreakdownAmount
    supply: BreakdownAmount


class AaveBreakdownEntry(_Base):
    """One Aave V3 reserve of a balance fuse."""

    asset: str
    asset_symbol: str | None
    supply: BreakdownAmount
    variable_debt: BreakdownAmount
    stable_debt: BreakdownAmount


class BalanceFuseEntry(_Base):
    """A balance fuse entry with an optional protocol-specific breakdown:
    Morpho per market or Aave V3 per reserve."""

    market: str
    market_id: MarketId
    balance: Amount
    fuse: str
    contract: str
    pct_of_total: float | None = Field(default=None)
    depends_on: list[str] | None = Field(default=None)
    position_breakdown: list[MorphoBreakdownEntry] | list[AaveBreakdownEntry] | None = (
        Field(default=None)
    )


class ERC20Entry(_Sparse):
    """ERC-20 balance entry; field set varies by data availability."""

    address: str
    symbol: str
    decimals: int | None = None
    balance: Amount | None = None
    price_usd: float | None = None
    usd_value: float | None = None
    note: str | None = None


class Reconciliation(_Base):
    balance_fuses_total: Amount
    underlying_on_vault: Amount
    rewards_manager_balance: Amount | None = Field(
        default=None,
        description="RewardsClaimManager.balanceOf(), which totalAssets includes; "
        "0 without a manager or when it could not be read.",
    )
    management_fee_netted: Amount | None = Field(
        default=None,
        description="Unrealized management fee subtracted from sum: totalAssets "
        "nets it on vaults built before ipor-fusion #475; 0 otherwise.",
    )
    erc20_direct_total: Amount
    sum: Amount
    on_chain_total_assets: Amount
    delta: AmountWithPercent
    pending_withdrawals: Amount
    implied_market_total: Amount
    market_storage_divergence: int


class LendingMarketHealth(_Base):
    protocol: str
    market_id: str | int
    market_name: str
    substrate_id: str | None = None
    current_ltv: float | None
    max_ltv: float | None
    health_factor: float | None
    total_collateral_usd: float | None
    total_debt_usd: float | None
    ltv_usage_percent: float | None
    is_warning: bool
    is_critical: bool


class UnreadableLendingMarket(_Base):
    """A lending position whose health could not be read: unknown, not
    healthy."""

    protocol: str
    market_id: MarketId
    market_name: str
    substrate_id: str | None
    reason: str


class LendingHealth(_Base):
    markets: list[LendingMarketHealth]
    unreadable: list[UnreadableLendingMarket] = Field(default_factory=list)
    worst_ltv_usage_percent: float | None


class HealthCheck(_Base):
    ok: list[str] = Field(
        description="Passing-check lines (one per healthy check), not a boolean."
    )
    warnings: list[str]
    criticals: list[str]


# ---------------------------------------------------------------------------
# Tool response models
# ---------------------------------------------------------------------------


class ActionResult(_Base):
    """Generic 'operation succeeded' message with the human-readable detail."""

    message: str


class VaultListEntry(_Base):
    address: str
    label: str
    chain: str
    chain_id: ChainId


class ConfigShowResponse(_Base):
    providers: dict[str, str] = Field(
        description="Map of chain_id (string) to RPC provider URL, masked to "
        "scheme and host; the stored value may carry an API key."
    )
    vaults: list[VaultListEntry]
    etherscan_api_key: str | None = Field(
        default=None,
        description="Masked ('***') when set, null when unset.",
    )


# ---------------------------------------------------------------------------
# Role-account models
# ---------------------------------------------------------------------------


class RoleAccountEntry(_Base):
    """One confirmed role membership on a vault's AccessManager."""

    account: str
    role_id: RoleId
    role_name: str = Field(
        description="Canonical enum name; UNKNOWN_ROLE_<id> when unmapped."
    )
    is_member: bool
    execution_delay: int = Field(
        description="Execution timelock in seconds (0 = immediate)."
    )


class RoleAccountsResponse(_Base):
    """Role holders on a Plasma Vault's AccessManager."""

    vault: str
    access_manager: str
    chain_id: ChainId
    role_filter: str | None = Field(
        default=None,
        description="Canonical role name when filtered; null = all roles.",
    )
    accounts: list[RoleAccountEntry]


# ---------------------------------------------------------------------------
# Oracle-mapping models
# ---------------------------------------------------------------------------


class OraclePriceModel(_Base):
    """Price block; non-null only when the getAssetPrice() read succeeded."""

    raw: str = Field(description="Raw getAssetPrice() answer.")
    decimals: int = Field(description="Decimals of the raw answer.")
    normalized_wad: str = Field(
        description="Price rescaled to 18 decimals (integer string)."
    )


class _AggregatorDetail(_Base):
    """One aggregator-compatible feed read; every key is null when the round
    could not be read, description when the feed lacks it."""

    description: str | None
    round_id: str | None
    answer: str | None
    decimals: int | None
    started_at: int | None
    started_at_utc: str | None
    updated_at: int | None
    updated_at_utc: str | None
    answered_in_round: str | None


class ChainlinkDetail(_AggregatorDetail):
    """ChainlinkAggregator / chainlink_style leaves, with the proxy evidence
    (null when unanswered)."""

    aggregator: str | None
    phase_id: int | None


class _FeedAddress(_Base):
    address: str


# _FeedAddress comes last so its field comes first, as the producer writes it.
class AggregatorFeedDetail(_AggregatorDetail, _FeedAddress):
    """A DualCrossReferencePriceFeed component feed."""


class DualXrefDetail(_Base):
    asset_x: str
    asset_x_asset_y_feed: AggregatorFeedDetail
    asset_y_usd_feed: AggregatorFeedDetail
    derived_price_wad: str | None


class Erc4626Detail(_Base):
    vault: str
    underlying: str
    share_decimals: int | None
    rate: str | None


class MorphoOracleFeed(AggregatorFeedDetail):
    """A feed behind a Morpho oracle; role names the getter it came from."""

    role: str


class MorphoFeedDetail(_Base):
    morpho_oracle: str
    collateral_token: str | None
    loan_token: str
    morpho_price: str | None
    oracle_feeds: list[MorphoOracleFeed] | None = Field(
        description="Feeds the oracle uses; null when it does not expose them, "
        "so their freshness cannot be read."
    )


class MiddlewareFallbackDetail(_Base):
    """delegated_to names the global middleware a manager delegates to;
    otherwise chainlink_feed_registry the middleware's own fallback."""

    delegated_to: str | None
    chainlink_feed_registry: str | None


SourceDetail = (
    ChainlinkDetail
    | DualXrefDetail
    | Erc4626Detail
    | MorphoFeedDetail
    | MiddlewareFallbackDetail
)
_SOURCE_DETAIL: TypeAdapter[SourceDetail | None] = TypeAdapter(SourceDetail | None)


class OracleNodeModel(_Base):
    """One asset's resolved price feed (recursive for derived feeds)."""

    asset: str
    symbol: str | None = Field(description="ERC-20 symbol; null when unreadable.")
    decimals: int | None
    source: str | None = Field(
        description="Configured price-feed address; null when none/unreadable."
    )
    source_type: str = Field(
        description="DualCrossReferencePriceFeed, ChainlinkAggregator, "
        "chainlink_style, ERC4626PriceFeed, "
        "CollateralTokenOnMorphoMarketPriceFeed, middleware_fallback, or "
        "custom_unknown. ChainlinkAggregator is claimed only when the full "
        "AggregatorV3Interface answers with sane metadata; chainlink_style "
        "merely answers latestRoundData — verify the address yourself if "
        "identity matters."
    )
    price: OraclePriceModel | None = Field(
        description="Authoritative getAssetPrice() read; null when the read failed."
    )
    path: list[str] = Field(
        description="Human-readable resolution chain, e.g. "
        "['wstETH', 'convertToAssets(1 share)', 'stETH', 'Chainlink feed']."
    )
    status: NodeStatus = Field(
        description="resolved: own feed explained and every dependency "
        "resolved. partially_resolved: own feed explained, but some "
        "descendant is not resolved. partial: this node's own resolution is "
        "incomplete — see reason."
    )
    reason: str | None = Field(
        default=None, description="Why the node is partial; null otherwise."
    )
    source_detail: SourceDetail | None = Field(
        default=None,
        description="Type-specific raw reads; null when no probe ran. "
        "Aggregator-compatible reads (Chainlink-tier leaves, dual-xref "
        "component feeds) carry description, round_id, answer, decimals, "
        "started_at, started_at_utc, updated_at, updated_at_utc, "
        "answered_in_round — raw values, no staleness judgment; description "
        "is null when the feed does not implement it, and a *_utc twin is "
        "null for a synthetic epoch-0 timestamp or one past the year "
        "9999 (the raw int keeps fidelity). Chainlink-tier leaves add aggregator and phase_id "
        "(proxy-deployment evidence; null when unanswered).",
    )
    dependencies: list[OracleNodeModel] = Field(
        default_factory=list,
        description="Nodes this feed derives its price from (empty for leaves).",
    )

    @classmethod
    def from_node(cls, node: OracleNode) -> OracleNodeModel:
        return cls(
            asset=node.asset,
            symbol=node.symbol,
            decimals=node.decimals,
            source=node.source,
            source_type=node.source_type,
            price=OraclePriceModel(
                raw=node.price.raw,
                decimals=node.price.decimals,
                normalized_wad=node.price.normalized_wad,
            )
            if node.price is not None
            else None,
            path=node.path,
            status=node.status,
            reason=node.reason,
            source_detail=_SOURCE_DETAIL.validate_python(node.source_detail),
            dependencies=[cls.from_node(dep) for dep in node.dependencies],
        )


class OracleAssetModel(_Base):
    """The vault's underlying ERC-20 asset."""

    address: str
    symbol: str | None = Field(description="ERC-20 symbol; null when unreadable.")
    decimals: int | None


class OracleMappingResponse(_Base):
    """How a Plasma Vault prices every configured asset at a pinned block."""

    vault: str
    vault_name: str | None
    asset: OracleAssetModel
    price_oracle: str
    block_number: int
    asset_source: AssetSource = Field(
        description="How assets were enumerated: 'getConfiguredAssets' or "
        "'events' (AssetPriceSourceUpdated log replay)."
    )
    status: MappingStatus = Field(
        description="Roll-up of the configured-asset roots: resolved when "
        "every root resolved (vacuously for zero assets), unresolved when "
        "every root is partial (total failure), partially_resolved "
        "otherwise."
    )
    configured_assets: list[OracleNodeModel]
    unresolved: list[OracleNodeModel] = Field(
        description="Flat mirror of every partial node (own resolution "
        "incomplete). partially_resolved parents are not repeated here — "
        "they self-describe."
    )

    @classmethod
    def from_mapping(cls, mapping: OracleMapping) -> OracleMappingResponse:
        """Build the response from the SDK dataclass."""
        return cls(
            vault=mapping.vault,
            vault_name=mapping.vault_name,
            asset=OracleAssetModel(
                address=mapping.asset.address,
                symbol=mapping.asset.symbol,
                decimals=mapping.asset.decimals,
            ),
            price_oracle=mapping.price_oracle,
            block_number=mapping.block_number,
            asset_source=mapping.asset_source,
            status=mapping.status,
            configured_assets=[
                OracleNodeModel.from_node(node) for node in mapping.configured_assets
            ],
            unresolved=[OracleNodeModel.from_node(node) for node in mapping.unresolved],
        )


# ---------------------------------------------------------------------------
# Vault-validation models
# ---------------------------------------------------------------------------


class FindingModel(_Base):
    check: Check
    severity: Severity
    message: str


class Erc20HoldingsModel(_Base):
    """The ERC20_VAULT_BALANCE tokens read directly."""

    tokens: list[ERC20Entry]
    value_in_asset: Amount
    market_cached_value: Amount = Field(
        description="What the ERC20_VAULT_BALANCE market last stored for "
        "these tokens, in the asset."
    )
    unpriced_tokens: list[str] = Field(
        description="Held tokens that could not be valued, as 'address (symbol)'."
    )


class VaultValidationResponse(_Base):
    """Health verdict of one Plasma Vault at one block; the same document as
    ``fusion vault validate --json``."""

    vault: str
    chain: str
    chain_id: ChainId
    block: int
    block_timestamp: int
    block_timestamp_utc: str | None = Field(
        description="block_timestamp as an ISO-8601 UTC string; "
        "null for a time past the year 9999, which ISO-8601 cannot write."
    )
    asset: AssetInfo
    verdict: Verdict = Field(
        description="Worst severity found: critical if any critical finding, "
        "else warning if any warning, else ok."
    )
    findings: list[FindingModel] = Field(
        description="Every check in the order it ran, ok ones included."
    )
    reconciliation: Reconciliation
    erc20: Erc20HoldingsModel
    lending_health: LendingHealth | None = Field(
        description="LTV and health factor per lending market (Morpho, Aave "
        "V3/V4) and the positions that could not be read; null when the vault "
        "has no lending position."
    )


# ---------------------------------------------------------------------------
# Vault-diff models
# ---------------------------------------------------------------------------


class BalanceChangeModel(_Base):
    """One balance at both ends of the range, in the underlying asset."""

    before: Amount
    after: Amount
    delta: Amount = Field(
        description="after - before; raw and formatted are negative when the "
        "balance fell. A fall too small for formatted reads '-0.0': raw is exact."
    )


class _MarketRef(_Base):
    market: str = Field(description="Market name; the id when it has no known name.")
    market_id: MarketId


# _MarketRef comes last so its fields come first, as the producer writes them.
class MarketBalanceChangeModel(BalanceChangeModel, _MarketRef):
    """The change of the balance the vault stores for one market."""


class DiffBlockModel(_Base):
    block: int
    block_timestamp: int
    block_timestamp_utc: str | None = Field(
        description="block_timestamp as an ISO-8601 UTC string; "
        "null for a time past the year 9999, which ISO-8601 cannot write."
    )


class DiffAssetModel(_Base):
    """The underlying asset. It has no price, since the price can differ between
    the two blocks."""

    address: str
    symbol: str = Field(description="'?' when it could not be read.")
    decimals: int


class DiffTransactionModel(_Base):
    """The transaction whose block was diffed."""

    hash: str
    other_transactions: list[str] = Field(
        description="The block's other transactions in which the vault emitted "
        "an event; their effect is mixed into the changes. Empty means none was "
        "seen: a plain transfer of the underlying to the vault is not detected."
    )


class VaultDiffResponse(_Base):
    """A Plasma Vault's balances at the end of two blocks and their change."""

    vault: str
    chain: str
    chain_id: ChainId
    before: DiffBlockModel
    after: DiffBlockModel = Field(
        description="Every transaction after the before block, up to and "
        "including the after block, contributes to the changes."
    )
    transaction: DiffTransactionModel | None = Field(
        description="Set when one transaction's block was diffed; null for a "
        "block range."
    )
    asset: DiffAssetModel
    total_assets: BalanceChangeModel = Field(
        description="The vault's own totalAssets(), read rather than summed: its "
        "change can differ from the sum of the other changes."
    )
    underlying_balance_on_vault: BalanceChangeModel = Field(
        description="The underlying held directly on the vault, outside any market."
    )
    rewards_manager_balance: BalanceChangeModel | None = Field(
        description="Vested rewards counted in totalAssets, 0 without a rewards "
        "manager; null when they could not be read at one of the blocks."
    )
    markets: list[MarketBalanceChangeModel] = Field(
        description="Every market with a balance fuse at either block, unchanged "
        "ones included. Balances are the ones the vault stores, refreshed only "
        "when an operation touches the market or one it depends on: a delta mixes "
        "the funds moved with the interest and price changes since the previous "
        "refresh, and no change does not mean that the position earned nothing."
    )


# ---------------------------------------------------------------------------
# Market tool models
# ---------------------------------------------------------------------------


class MorphoMarketParamsModel(_Base):
    loan_token: str
    collateral_token: str
    oracle: str
    irm: str
    lltv: str = Field(description="LLTV in wad (1e18 = 100%) as a string.")


class MorphoMarketStateModel(_Base):
    total_supply_assets: str
    total_supply_shares: str
    total_borrow_assets: str
    total_borrow_shares: str
    liquidity_assets: str
    fee_wad: str
    last_update: int


class MorphoMarketRatesModel(_Base):
    rate_per_second_wad: str
    utilization: float
    borrow_apy: float
    supply_apy: float


class MorphoLoanAssetModel(_Base):
    address: str
    symbol: str
    decimals: int


class MorphoVaultPublicAllocatorConfig(_Base):
    fee_wei: str
    max_in: str
    max_out: str
    admin: str | None = None


class MorphoVaultAssetModel(_Base):
    symbol: str
    decimals: int


class MorphoSupplyingVault(_Base):
    address: str
    name: str
    symbol: str
    asset: MorphoVaultAssetModel
    total_assets: str
    supply_assets: str
    supply_cap: str
    allocators: list[str]
    public_allocator_config: MorphoVaultPublicAllocatorConfig | None = None


class MorphoBlueMarketResponse(_Base):
    """Morpho Blue market parameters, state, APYs, and supplying vaults."""

    market_id: str
    chain_id: ChainId
    public_allocator: str | None = None
    market_params: MorphoMarketParamsModel
    state: MorphoMarketStateModel
    rates: MorphoMarketRatesModel
    api_error: str | None = None
    loan_asset: MorphoLoanAssetModel | None = None
    collateral_asset: MorphoLoanAssetModel | None = None
    vaults: list[MorphoSupplyingVault] | None = None


class MetaMorphoAdapterModel(_Base):
    address: str
    type: str
    assets: str
    inner_vault: str | None


class MetaMorphoCapModel(_Base):
    """A Vault V2 cap; the market fields are null unless type is MarketV1."""

    cap_id: str
    type: str
    id_data: str
    absolute_cap: str
    relative_cap_wad: str
    allocation: str
    room: str
    market_id: str | None
    loan_token: str | None
    collateral_token: str | None
    oracle: str | None
    irm: str | None
    lltv: str | None


class MetaMorphoFlowCapModel(_Base):
    max_in: str
    max_out: str


class MetaMorphoPublicAllocatorModel(_Base):
    fee_wei: str
    admin: str | None
    flow_caps: dict[str, MetaMorphoFlowCapModel] = Field(
        description="PublicAllocator flow caps keyed by Morpho Blue market id."
    )


class MetaMorphoAllocationModel(_Base):
    market_id: str
    lltv: str
    loan_symbol: str
    loan_decimals: int
    collateral_symbol: str
    supply_assets: str
    supply_cap: str
    cap_room: str
    market_supply_apy: float


class MetaMorphoVaultResponse(_Base):
    """Discriminated by `version` ('v1' or 'v2'): the fields of the other
    version are null."""

    version: str
    chain_id: ChainId
    address: str
    name: str
    symbol: str
    asset: MorphoLoanAssetModel
    total_assets: str
    # v2-only fields
    idle_assets: str | None = None
    liquidity: str | None = None
    share_price: float | None = None
    max_apy: float | None = None
    performance_fee: float | None = None
    performance_fee_recipient: str | None = None
    management_fee: float | None = None
    management_fee_recipient: str | None = None
    sentinels: list[str] | None = None
    liquidity_adapter: MetaMorphoAdapterModel | None = None
    adapters: list[MetaMorphoAdapterModel] | None = None
    caps: list[MetaMorphoCapModel] | None = None
    # v1-only fields
    fee_wad: str | None = None
    guardian: str | None = None
    fee_recipient: str | None = None
    public_allocator: MetaMorphoPublicAllocatorModel | None = None
    allocations: list[MetaMorphoAllocationModel] | None = None
    # shared
    owner: str
    curator: str | None = None
    allocators: list[str]
    event_scan_error: str | None = Field(
        default=None,
        description="Why the vault's events could not be read; allocators and "
        "sentinels are then empty (unknown) and v2 caps only those its "
        "adapters allocate under.",
    )


class HyperCoreSpotLegEntry(_Base):
    """One granted Core spot token in the HyperCore NAV."""

    token_index: int
    evm_asset: str = Field(description="EVM ERC-20 the token is priced through.")
    total_wei: int = Field(description="Core balance in Core wei of the token.")
    hold_wei: int
    wei_decimals: int | None = Field(
        description="Core wei decimals; null when the token was not looked up."
    )
    price_usd: float | None = Field(
        description="Oracle price; null when the balance is zero or unpriced."
    )
    value_usd: float


class HyperCorePerpLegEntry(_Base):
    """One perp dex in the HyperCore NAV (0 native, otherwise a HIP-3 dex)."""

    dex: int
    account_value_usd6: int = Field(
        description="Signed accountMarginSummary.accountValue, USDC units with 6 "
        "decimals."
    )
    value_usd: float = Field(
        description="account_value_usd6 at perp_price_usd; 0 when that is null. "
        "For display: nav_wad prices the sum of the dexes once."
    )


class HyperCorePerpMarketEntry(_Base):
    """One granted PerpMarket substrate."""

    asset: int = Field(description="CoreWriter action asset.")
    dex: int
    read_index: int = Field(description="Index the read precompiles take.")
    coin: str | None = Field(
        description="perpAssetInfo coin name; null when the precompile read failed."
    )
    max_notional_usd6: int
    reduce_only_required: bool


class HyperCorePendingEntry(_Base):
    """HyperCorePendingReader.pendingState(): `pending` and `settled` are the
    authoritative predicates; the raw fields stay after a settlement until a
    pre-hook's settleIfReady() clears every field of the record except
    `action_nonce` and `last_order_l1_block`."""

    pending: bool
    settled: bool
    action_class: Literal["NONE", "TRANSFER", "ORDER"]
    action_id: int
    action_nonce: int
    pending_until: int
    pending_until_utc: str | None = Field(
        description="pending_until as an ISO-8601 UTC string; "
        "null for a time past the year 9999, which ISO-8601 cannot write."
    )
    enqueued_l1_block: int
    enqueued_evm_block: int
    cached_value_wad: int
    current_l1_block: int = Field(
        description="0 when the L1 precompile was unavailable."
    )
    current_timestamp: int
    l1_block_available: bool
    effect_kind: Literal["NONE", "CORE_SPOT", "EVM_BALANCE"] = Field(
        description="The balance a transfer waits for before it settles."
    )
    effect_token_index: int = Field(description="Core token of a CORE_SPOT effect.")
    effect_evm_asset: str = Field(description="ERC-20 of an EVM_BALANCE effect.")
    expected_balance: int = Field(
        description="Balance (Core wei or token units) that settles the transfer."
    )
    timeout_at: int = Field(
        description="Unix time after which the transfer settles without the effect."
    )
    last_order_l1_block: int = Field(
        description="Core L1 block of the last order; another waits for the next."
    )
    effect_rewards_manager: str = Field(
        default=ZERO_ADDRESS,
        description=(
            "Rewards manager bound to a Core -> EVM bridge of the underlying; "
            "the zero address when none is bound. The other effect_rewards_* "
            "and expected_rewards_* fields are 0 then."
        ),
    )
    effect_rewards_update_balance_timestamp: int = Field(
        default=0,
        description="The manager's getVestingData().updateBalanceTimestamp at send.",
    )
    expected_rewards_raw_sum: int = Field(
        default=0,
        description=(
            "Settlement threshold: the vault's underlying balance plus the "
            "manager's own underlying token balance must reach it (one of the "
            "bound transfer's settlement conditions)."
        ),
    )
    expected_rewards_vested_sum: int = Field(
        default=0,
        description=(
            "Settlement threshold: the vault's underlying balance plus the "
            "manager's balanceOf() (vested rewards) must reach it (one of the "
            "bound transfer's settlement conditions)."
        ),
    )
    effect_rewards_transferred_tokens: int = Field(
        default=0,
        description="The manager's getVestingData().transferredTokens at send.",
    )
    effect_rewards_last_update_balance: int = Field(
        default=0,
        description="The manager's getVestingData().lastUpdateBalance at send.",
    )


class HyperCoreSection(_Base):
    """Live state of the HyperCore market (55): the NAV identity leg by leg,
    the balance fuse's own figure, the granted perp markets and the pending
    action. The `*_note` fields carry the DOCS text the CLI payload ships."""

    market_id: MarketId
    market: str
    balance_fuse: str
    core_user_exists: bool = Field(description=_HYPERCORE_DOCS["core_user_exists"])
    core_user_exists_note: str
    perp_dex_bitmap: int = Field(description=_HYPERCORE_DOCS["perp_dex_bitmap"])
    perp_dex_bitmap_note: str
    nav_wad: int = Field(description=_HYPERCORE_DOCS["nav_wad"])
    nav_wad_note: str
    nav_usd: float
    balance_fuse_value_wad: int | None = Field(
        description=_HYPERCORE_DOCS["balance_fuse_value_wad"]
    )
    balance_fuse_value_wad_note: str
    nav_matches_balance_fuse: bool | None = Field(
        description=_HYPERCORE_DOCS["nav_matches_balance_fuse"]
    )
    nav_matches_balance_fuse_note: str
    spot: list[HyperCoreSpotLegEntry] = Field(description=_HYPERCORE_DOCS["spot"])
    spot_note: str
    native_perp: HyperCorePerpLegEntry | None = Field(
        description=_HYPERCORE_DOCS["native_perp"]
    )
    native_perp_note: str
    hip3: list[HyperCorePerpLegEntry] = Field(description=_HYPERCORE_DOCS["hip3"])
    hip3_note: str
    perp_price_usd: float | None = Field(
        default=None, description=_HYPERCORE_DOCS["perp_price_usd"]
    )
    perp_price_usd_note: str = _HYPERCORE_DOCS["perp_price_usd"]
    perp_markets: list[HyperCorePerpMarketEntry] = Field(
        description=_HYPERCORE_DOCS["perp_markets"]
    )
    perp_markets_note: str
    pending: HyperCorePendingEntry | None = Field(
        description=_HYPERCORE_DOCS["pending"]
    )
    pending_note: str


class VaultLinks(_Sparse):
    ipor_app: str
    etherscan: str | None = Field(
        default=None, description="Absent on a chain without a known explorer."
    )


class DeploymentModel(_Base):
    block: int
    timestamp: int
    timestamp_utc: str | None = Field(
        description="timestamp as an ISO-8601 UTC string; "
        "null for a time past the year 9999, which ISO-8601 cannot write."
    )
    age_days: int


class DeploymentErrorModel(_Base):
    """Why the deployment block could not be found."""

    error: str


class SharePriceModel(_Sparse):
    """Assets per whole share; usd is absent when the asset has no price."""

    asset: float
    usd: float | None = None


class DependencyGraphModel(_Base):
    """The balance dependency graph by market label."""

    edges: dict[str, list[str]]
    update_reach: dict[str, list[str]]
    update_groups: list[list[str]]


class VaultInfoResponse(_Base):
    """Full on-chain state of a Plasma Vault."""

    vault: str
    name: str | None = None
    links: VaultLinks = Field(description="External URLs.")
    chain: str
    chain_id: ChainId
    block: int
    is_latest: bool = Field(
        default=False,
        description="True when the query targeted the latest block (block is the "
        "resolved height at read time); False for a pinned historical block.",
    )
    block_timestamp: int
    block_timestamp_utc: str | None = Field(
        description="block_timestamp as an ISO-8601 UTC string; "
        "null for a time past the year 9999, which ISO-8601 cannot write."
    )
    deployment: DeploymentModel | DeploymentErrorModel | None = None
    asset: AssetInfo
    share_decimals: int
    total_assets: Amount
    total_supply: Amount
    share_price: SharePriceModel | None = None
    supply_cap: Amount
    managers: Managers
    role_accounts: list[RoleAccountEntry] | None = Field(
        default=None,
        description="All confirmed role holders on the AccessManager; "
        "null when the RoleGranted log scan could not complete "
        "(the provider kept rejecting eth_getLogs pages, or the scan timed out).",
    )
    fees: FeesSection | None = None
    withdraw_manager_details: WithdrawManagerDetails | None = None
    fuses: list[FuseEntry]
    balance_fuses: list[BalanceFuseEntry]
    zero_balance_fuses: list[BalanceFuseEntry] = Field(
        default_factory=list,
        description="Markets backed by a ZeroBalanceFuse (structurally-zero "
        "balance): swap/flash-loan/admin capabilities, not liquidity venues. "
        "Kept separate from balance_fuses so they are not counted as markets.",
    )
    instant_withdrawal_fuses: list[FuseEntry]
    substrates: dict[str, list[dict[str, str | bool]]] = Field(
        description="Per-market substrate entries; outer keys are human-readable "
        "market labels. An entry carries address (with symbol and contract when "
        "known) or raw (with error: true when undecodable), substrate_type, and "
        "the decoder's own string fields."
    )
    dependency_graph: DependencyGraphModel | None = None
    erc20_balances: list[ERC20Entry]
    reconciliation: Reconciliation
    lending_health: LendingHealth | None = None
    hypercore: HyperCoreSection | None = Field(
        default=None,
        description=(
            "HyperCore (market 55) live state; null unless the vault is on "
            "HyperEVM with a HyperCore balance fuse."
        ),
    )
    health_check: HealthCheck


# ---------------------------------------------------------------------------
# Server-info models
# ---------------------------------------------------------------------------


class ChangelogEntryModel(_Base):
    """One release section of the changelog shipped inside the package."""

    version: str = Field(
        description="Release version, without the changelog heading's leading 'v'."
    )
    date: str | None = Field(
        description="Release date (YYYY-MM-DD); null when the heading carries none."
    )
    notes: str = Field(
        description="Raw markdown for the release, heading excluded; empty "
        "for a release that carried no entries of its own."
    )

    @classmethod
    def from_entry(cls, entry: ChangelogEntry) -> ChangelogEntryModel:
        return cls(version=entry.version, date=entry.date, notes=entry.notes)


class PreviewFeatureModel(_Base):
    """A feature shipped for integration testing, not production."""

    name: str = Field(description="Feature name: the package area it covers.")
    scope: str = Field(description="What the preview status applies to.")
    status: Literal["preview"] = Field(
        default="preview",
        description="Always 'preview': not production. The contracts are under "
        "active development, the SDK follows only their official deployment "
        "(the official contracts where none exists yet), "
        "and interfaces may change or be removed between minor versions, with no backward compatibility. Route no "
        "production capital through these features.",
    )


def _package_preview_features() -> list[PreviewFeatureModel]:
    from ipor_fusion.about import PREVIEW_FEATURES

    return [
        PreviewFeatureModel(name=feature.name, scope=feature.scope)
        for feature in PREVIEW_FEATURES
    ]


class ServerInfoResponse(_Base):
    """Identity of the running MCP server, plus what changed in its releases."""

    name: str = Field(description="MCP server name as sent in the handshake.")
    version: str = Field(description="Installed ipor-fusion package version.")
    repository: str = Field(
        description="Source repository URL; empty when the package metadata "
        "declares none."
    )
    changelog: list[ChangelogEntryModel] = Field(
        description="Newest first, and only a slice of the release history: "
        "the running version's entry alone unless since asked for "
        "more. Empty when nothing matches: no section for the running "
        "version, or no release newer than since."
    )
    preview_features: list[PreviewFeatureModel] = Field(
        default_factory=_package_preview_features,
        description="Package areas that are preview, not production (currently "
        "crosschain and HyperCore). Everything the package ships outside these "
        "is production.",
    )


class PreflightActionModel(_Base):
    index: int
    fuse: str
    registered: bool = Field(description="Whether the vault lists the fuse.")
    market_id: int | None = Field(
        description="The fuse's MARKET_ID(); null when it does not answer."
    )
    candidates: list[str] = Field(
        description="SDK fuse classes encoding this selector; several when shapes "
        "are shared, empty when no SDK encoder builds it."
    )


class PreflightFindingModel(_Base):
    check: PreflightCheck
    severity: Severity
    message: str


class PreflightSimulationModel(_Base):
    success: bool
    revert_reason: str | None
    gas_used: int
    total_assets_before: int | None = Field(description="Raw, asset decimals.")
    total_assets_after: int | None = Field(description="Raw, asset decimals.")


class ExecutePreflightResponse(_Base):
    """An execute batch checked as its sender would send it."""

    vault: str
    chain_id: ChainId
    block_number: int = Field(
        description="Base block of the static reads; the simulation runs in the "
        "next block, 12 seconds later."
    )
    sender: str
    verdict: Verdict
    execute_immediate: bool = Field(
        description="The sender may call execute now (canCall immediate)."
    )
    execute_delay: int = Field(
        description="Seconds the sender's call must be scheduled ahead; 0 when "
        "immediate or not allowed at all."
    )
    execute_scheduled_at: int | None = Field(
        description="For a delayed sender: when the operation for this exact "
        "calldata becomes executable (0: not scheduled or expired); null otherwise."
    )
    actions: list[PreflightActionModel]
    findings: list[PreflightFindingModel]
    simulation: PreflightSimulationModel | None = Field(
        description="null when not simulated (simulate=false or no eth_simulateV1)."
    )


class AddressMatch(_Base):
    chain_id: ChainId
    chain: str
    name: str = Field(description="Contract name in the ipor-abi registry.")
    address: str


class AddressLookupResponse(_Base):
    """Registry entries matching a name substring or an address."""

    query: str
    query_type: Literal["address", "name"] = Field(
        description="'address' for 0x and 40 hex digits (exact match), else 'name' "
        "(case-insensitive substring)."
    )
    match_count: int
    matches: list[AddressMatch]


class AddressName(_Base):
    name: str
    chain_ids: list[ChainId] = Field(description="Chains registering this name.")


class AddressNamesResponse(_Base):
    """Every contract name in the registries read."""

    chain_ids: list[ChainId] = Field(description="Chains whose registry was read.")
    names: list[AddressName]


class FuseWhitelistEntry(_Base):
    fuse: str
    state: Literal["active", "deprecated", "removed", "not_listed"]
    fuse_type: int = Field(description="Fuse type id in the whitelist.")
    type_name: str = Field(description="The whitelist's name of fuse_type.")
    role: Literal["action", "balance"] | None = Field(
        description="From the type name; null when the name does not tell."
    )
    added_at: int = Field(description="Unix time the fuse was listed.")


class FuseWhitelistResponse(_Base):
    """The fuses the chain's Fuse Whitelist lists for one market."""

    chain_id: ChainId
    chain: str
    whitelist: str = Field(description="IporFusionFuseWhitelistProxy address.")
    market_id: int
    market: str
    fuses: list[FuseWhitelistEntry] = Field(
        description="Active fuses first; deprecated and removed ones only when "
        "requested."
    )


class AddressListResponse(_Base):
    """One chain's full ``{name: address}`` registry."""

    chain_id: ChainId
    chain: str
    ref: str = Field(description="ipor-abi git ref the map was read at.")
    count: int
    addresses: dict[str, str]
