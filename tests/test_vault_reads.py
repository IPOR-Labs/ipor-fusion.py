"""The rule that turns a vault's rewards manager reads into one manager."""

from __future__ import annotations

import pytest
from eth_typing import ChecksumAddress
from eth_utils import to_checksum_address

from ipor_fusion.vault_reads import _rewards_manager_address

CURRENT, LEGACY = (to_checksum_address("0x" + byte * 20) for byte in ("c1", "1e"))


@pytest.mark.parametrize(
    ("current", "legacy", "expected"),
    [
        (CURRENT, LEGACY, CURRENT),
        (CURRENT, None, CURRENT),
        (None, LEGACY, LEGACY),
        (None, None, None),
    ],
)
def test_the_current_manager_getter_wins(
    current: ChecksumAddress | None,
    legacy: ChecksumAddress | None,
    expected: ChecksumAddress | None,
):
    assert _rewards_manager_address(current, legacy) == expected
