"""Zero USD prices preserve known values and do not change raw accounting."""

from dataclasses import replace

from _validation import validate
from hypothesis import example, given, settings
from hypothesis import strategies as st
from test_validation import Queue, State

from ipor_fusion.vault_info import build_vault_validation_json


@settings(max_examples=100)
@example(amount=0, decimals=0)
@example(amount=2**256 - 1, decimals=255)
@given(amount=st.integers(0, 2**256 - 1), decimals=st.integers(0, 255))
def test_zero_price_is_known_and_preserves_raw_accounting(
    amount: int, decimals: int
) -> None:
    state = State(
        total_assets=amount,
        asset_decimals=decimals,
        underlying_balance_on_vault=amount,
        rewards_manager_balance=amount,
        stored_markets_total=0,
        unrealized_management_fee=amount,
        withdraw_manager_data=Queue(
            shares_to_release=amount, shares_to_release_assets=amount
        ),
    )
    priced = validate(state, amount).reconciliation
    zero = validate(replace(state, asset_price_usd=0.0), amount)
    unknown = validate(replace(state, asset_price_usd=None), amount).reconciliation
    recon = zero.reconciliation
    assert recon.on_chain_total_assets_usd == 0.0
    assert unknown.on_chain_total_assets_usd is None
    usd_fields = [name for name in recon.__dataclass_fields__ if name.endswith("_usd")]
    for name in usd_fields:
        assert getattr(recon, name) == 0.0
    for name in recon.__dataclass_fields__:
        if name not in usd_fields:
            assert (
                getattr(recon, name) == getattr(priced, name) == getattr(unknown, name)
            )
    document = build_vault_validation_json(zero, "ethereum")
    assert document["reconciliation"]["on_chain_total_assets"]["usd"] == 0.0
