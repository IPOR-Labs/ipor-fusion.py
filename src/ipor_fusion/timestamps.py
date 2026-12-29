"""The one rendering of a Unix time as text."""

from __future__ import annotations

from datetime import UTC, datetime

# 9999-12-31T23:59:59Z. Past it `datetime.fromtimestamp` raises ValueError,
# OSError or OverflowError, by the size of the number.
_LAST_SECOND = 253_402_300_799


def unix_to_iso(timestamp: int) -> str | None:
    """Unix seconds as the ISO-8601 UTC string every ``*_utc`` key carries.

    ``None`` for a time past the year 9999: a contract or a node chooses the
    integer, and no datetime holds such a one. Renders 0 as the epoch; callers
    for which 0 means "never" guard and emit null themselves.
    """
    if timestamp > _LAST_SECOND:
        return None
    moment = datetime.fromtimestamp(timestamp, tz=UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")
