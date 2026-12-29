"""The one rendering of a Unix time as text."""

from __future__ import annotations

from datetime import UTC, datetime


def unix_to_iso(timestamp: int) -> str | None:
    """Unix seconds as the ISO-8601 UTC string every ``*_utc`` key carries.

    ``None`` for a time past the year 9999: a contract or a node chooses the
    integer, and no datetime holds such a one. Renders 0 as the epoch; callers
    for which 0 means "never" guard and emit null themselves.
    """
    try:
        moment = datetime.fromtimestamp(timestamp, tz=UTC)
    except (ValueError, OverflowError, OSError):
        return None
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")
