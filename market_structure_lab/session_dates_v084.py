"""NYSE daily dates for offline coverage diagnostics, never session times.

Source: ICE holiday announcement Nov 10 2023 and Carter closure Dec 30 2024.
OfflineDates is a test fixture. Production prefers exchange-calendars, with a bounded XNYS schedule.
"""
from functools import lru_cache

import pandas as pd


class OfflineDates:
    """Limited calendar for local inventory and offline test fixtures."""
    name = "NYSE published dates 2024-2026"

    def __init__(self):
        closed = pd.to_datetime("""
            2024-01-01 2024-01-15 2024-02-19 2024-03-29 2024-05-27
            2024-06-19 2024-07-04 2024-09-02 2024-11-28 2024-12-25
            2025-01-01 2025-01-09 2025-01-20 2025-02-17 2025-04-18
            2025-05-26 2025-06-19 2025-07-04 2025-09-01 2025-11-27 2025-12-25
            2026-01-01 2026-01-19 2026-02-16 2026-04-03 2026-05-25
            2026-06-19 2026-07-03 2026-09-07 2026-11-26 2026-12-25
        """.split())
        self.days = pd.bdate_range("2024-01-01", "2026-12-31").difference(closed)

    def sessions_in_range(self, start, end):
        a, b = pd.Timestamp(start), pd.Timestamp(end)
        if not pd.Timestamp("2024-01-01") <= a <= b <= self.days[-1]:
            raise ValueError("Offline calendar covers only 2024-2026. Install exchange-calendars.")
        return self.days[(self.days >= a) & (self.days <= b)]

    def next_session(self, day):
        i = self.days.get_loc(pd.Timestamp(day)) + 1
        if i >= len(self.days):
            raise ValueError("Next date outside offline calendar")
        return self.days[i]


@lru_cache(maxsize=1)
def calendar():
    try:
        import exchange_calendars
    except ModuleNotFoundError as exc:
        if exc.name != "exchange_calendars":
            raise
        from .calendar_v085 import BundledXNYS
        return BundledXNYS()
    return exchange_calendars.get_calendar("XNYS")
