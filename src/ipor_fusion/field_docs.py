"""Single source of truth for `vault info` output-field documentation.

The CLI writes these strings into the JSON payload as ``<field>_note`` keys.
They are also the intended source for the MCP models' Pydantic
``Field(description=...)`` once those blocks are typed, so that the payload
prose and the published output schema cannot drift apart.

Lives in the SDK (not in `cli/` or `mcp/`) because the two adapters are
siblings: MCP must not import `cli.*`, and the CLI must not depend on the
`mcp` extra.

Stability: the KEYS are API — adding or removing one changes what a consumer
can look up. The STRINGS are not; they are editorial and get reworded freely,
including to correct a factual claim about on-chain behavior.

Fee wording follows the IPOR web app.
"""

# Keyed by output block, then by field within that block. Nested rather than
# flat because field names repeat across blocks (`raw`, `formatted`, `error`)
# and the per-block key set is what a schema drift-guard asserts against.
DOCS: dict[str, dict[str, str]] = {
    "fees": {
        "fee_manager": "FeeManager contract governing this vault's fees.",
        "ipor_dao_fee_recipient": (
            "Address receiving the IPOR DAO's share of the performance and "
            "management fees."
        ),
        "deposit_fee_percent": (
            "Onboarding Contribution: charged when a deposit is made into the "
            "vault, in shares rather than assets. null when not known - most "
            "often because this vault's FeeManager predates `getDepositFee`."
        ),
        "request_fee_percent": (
            "Offboarding Contribution for Scheduled Withdrawals: charged at "
            "request time. Applies only to the Scheduled Withdrawal path, "
            "never to an Instant Withdrawal – a user pays one path, never both."
        ),
        "withdraw_fee_percent": (
            "Offboarding Contribution for Instant Withdrawals: charged when "
            "performing an instant withdrawal. Applies only to the Instant "
            "Withdrawal path, never to a scheduled withdrawal request – a user "
            "pays one path, never both."
        ),
        "performance_fee_percent": (
            "Performance Fee the vault actually charges, on share-price gains "
            "above the high-water mark (marked to market, so unrealized gains "
            "count)."
        ),
        "performance_fee_manager_percent": (
            "The same fee as recorded by the FeeManager. Expected to equal "
            "performance_fee_percent; a mismatch means the vault and its "
            "FeeManager have drifted out of sync."
        ),
        "performance_fee_recipients": (
            "Named recipients of the performance fee and their shares. "
            "Excludes the IPOR DAO, whose share is the remainder up to "
            "performance_fee_manager_percent."
        ),
        "high_water_mark": (
            "The performance fee applies only to gains above this exchange "
            "rate: the assets one whole share converts to. The raw value is in "
            "underlying-asset units times high_water_mark_scale, which differs "
            "between FeeManager deployments; assets_per_share is the same rate "
            "in whole assets. null when not known - most "
            "often because this vault's FeeManager predates high-water-mark "
            "support."
        ),
        "management_fee_percent": (
            "Management Fee the vault actually charges, annualized on total assets."
        ),
        "management_fee_manager_percent": (
            "The same fee as recorded by the FeeManager. Expected to equal "
            "management_fee_percent; a mismatch means the vault and its "
            "FeeManager have drifted out of sync."
        ),
        "management_fee_recipients": (
            "Named recipients of the management fee and their shares. Excludes "
            "the IPOR DAO, whose share is the remainder up to "
            "management_fee_manager_percent."
        ),
        "management_fee_last_update_timestamp": (
            "Unix timestamp of the last management-fee accrual update; 0 if "
            "never accrued."
        ),
        "unrealized_management_fee": (
            "Management fee accrued but not yet collected, in underlying asset "
            "units. NOT deducted from total_assets, which is gross of fees per "
            "ERC-4626; subtract this to get net assets."
        ),
    },
    # Exit fees are NOT here — they live in the top-level `fees` object;
    # `fees` below is the cross-reference that keeps a reader from concluding
    # the vault charges nothing on exit.
    "hypercore": {
        "core_user_exists": (
            "Whether the vault has a HyperCore account; false until its first "
            "EVM -> Core deposit, and the NAV is 0 until then."
        ),
        "perp_dex_bitmap": (
            "PerpDexIds config substrate: bit i enables HIP-3 perp dex i in "
            "the NAV; the native dex (0) is always valued."
        ),
        "nav_wad": (
            "Signed NAV the HyperCore valuation library computes (18 decimals): "
            "granted spot tokens at the oracle price plus the account values "
            "of every valued dex, summed and priced once at perp_price_usd; the "
            "perp part is 0 without a SpotToken(0) grant. The balance fuse "
            "reverts when it is negative."
        ),
        "balance_fuse_value_wad": (
            "balanceOf() of the HyperCore balance fuse evaluated in the vault's "
            "storage context through the universal reader: the figure "
            "updateMarketsBalances would store now. Null when the read failed, "
            "for example when the fuse's NAV-jump check against the stored "
            "market value reverts. nav_wad does not apply that check."
        ),
        "nav_matches_balance_fuse": (
            "Whether balance_fuse_value_wad is what the fuse should report at "
            "this block: nav_wad, or pending.cached_value_wad while a HyperCore "
            "action is pending. False means the SDK's identity and the contract "
            "disagree and must be investigated. Null when the fuse value is "
            "unavailable, a NAV-jump revert included, and when it differs from "
            "nav_wad while the pending state is unknown."
        ),
        "spot": (
            "One entry per granted SpotToken substrate: Core balance in Core "
            "wei, the EVM asset it is priced through, the oracle price and the "
            "USD value. A token with no balance values at 0; its price is shown when "
            "the oracle answers."
        ),
        "native_perp": (
            "Account value on Hyperliquid's native perp dex (USDC units, 6 "
            "decimals, signed): margin, PnL, funding and fees already netted. "
            "value_usd is that amount at perp_price_usd."
        ),
        "hip3": (
            "Account value per HIP-3 perp dex the PerpDexIds config enables, in "
            "the valuation library's fixed order (xyz, abcd, para, mkts, io); "
            "units and pricing as for native_perp."
        ),
        "perp_price_usd": (
            "Oracle price of the SpotToken(0) grant's EVM asset, which prices "
            "the account value of every perp dex. Null without a Core account "
            "or without that grant, and when the read failed while the perp "
            "equity sums to 0."
        ),
        "perp_markets": (
            "Granted PerpMarket substrates: action asset, HIP-3 dex and read "
            "index, the perpAssetInfo coin name, the per-order notional cap "
            "(USD, 6 decimals) and whether only reduce-only orders are admitted. "
            "A grant of an asset that is neither native nor HIP-3 authorizes no "
            "order; it is left out and named in a validation warning."
        ),
        "pending": (
            "HyperCorePendingReader.pendingState(): whether a HyperCore action "
            "blocks execute and updateMarketsBalances, the settled predicate, and "
            "the raw last action (class, id, nonce, window). For a Core -> EVM "
            "bridge of the underlying, also the bound rewards manager, its "
            "settlement thresholds and its vesting snapshot. Null when no reader "
            "is known for the chain, when the read reverts or returns a payload "
            "that does not decode as the released reader's struct, and when the "
            "action class or effect kind is a value the SDK does not know."
        ),
    },
    "withdraw_manager_details": {
        "withdraw_window_seconds": (
            "Length of the window, starting at request time, in which a "
            "scheduled withdrawal can be executed (also requires the vault "
            "Alpha to release funds after the request)."
        ),
        "shares_to_release": (
            "Current shares the vault Alpha has approved for release via "
            "releaseFunds()."
        ),
        "last_release_funds_timestamp": (
            "Release timestamp set by the last releaseFunds() call; 0 if never released."
        ),
        "total_pending_shares": (
            "Sum of shares across all pending withdrawal requests."
        ),
        "fees": (
            "The two Offboarding Contributions (for Scheduled and for Instant "
            "Withdrawals) are reported in the top-level `fees` object, not here."
        ),
    },
}
