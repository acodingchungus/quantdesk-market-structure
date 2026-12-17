"""Bounded XNYS equity schedule. CI checks every session and close against exchange-calendars."""
from zoneinfo import ZoneInfo

import pandas as pd

ET = ZoneInfo("America/New_York")
START, END = "2016-01-01", "2027-12-31"
# Explicit observed dates, including one-off closures. See docs/RESEARCH_V085.md.
CLOSED = {
    2016: "0101 0118 0215 0325 0530 0704 0905 1124 1226",
    2017: "0102 0116 0220 0414 0529 0704 0904 1123 1225",
    2018: "0101 0115 0219 0330 0528 0704 0903 1122 1205 1225",
    2019: "0101 0121 0218 0419 0527 0704 0902 1128 1225",
    2020: "0101 0120 0217 0410 0525 0703 0907 1126 1225",
    2021: "0101 0118 0215 0402 0531 0705 0906 1125 1224",
    2022: "0117 0221 0415 0530 0620 0704 0905 1124 1226",
    2023: "0102 0116 0220 0407 0529 0619 0704 0904 1123 1225",
    2024: "0101 0115 0219 0329 0527 0619 0704 0902 1128 1225",
    2025: "0101 0109 0120 0217 0418 0526 0619 0704 0901 1127 1225",
    2026: "0101 0119 0216 0403 0525 0619 0703 0907 1126 1225",
    2027: "0101 0118 0215 0326 0531 0618 0705 0906 1125 1224",
}
EARLY = frozenset("""
2016-11-25 2017-07-03 2017-11-24 2018-07-03 2018-11-23 2018-12-24
2019-07-03 2019-11-29 2019-12-24 2020-11-27 2020-12-24 2021-11-26
2022-11-25 2023-07-03 2023-11-24 2024-07-03 2024-11-29 2024-12-24
2025-07-03 2025-11-28 2025-12-24 2026-11-27 2026-12-24 2027-11-26
""".split())


class BundledXNYS:
    name = "XNYS (bundled 2016-2027)"

    def __init__(self):
        dates = [str(y) + md for y, row in CLOSED.items() for md in row.split()]
        self.days = pd.bdate_range(START, END).difference(pd.to_datetime(dates, format="%Y%m%d"))

    def sessions_in_range(self, start, end):
        a, b = pd.Timestamp(start), pd.Timestamp(end)
        if not pd.Timestamp(START) <= a <= b <= pd.Timestamp(END):
            raise ValueError("Outside bundled XNYS 2016-2027 calendar. Install exchange-calendars.")
        return self.days[(self.days >= a) & (self.days <= b)]

    def _index(self, day):
        try:
            return self.days.get_loc(pd.Timestamp(day))
        except KeyError:
            raise ValueError("Expected an XNYS session in 2016-2027") from None

    def next_session(self, day):
        i = self._index(day) + 1
        if i == len(self.days):
            raise ValueError("Next session outside bundled calendar")
        return self.days[i]

    def session_close(self, day):
        d = self.days[self._index(day)]
        hour = 13 if d.strftime("%Y-%m-%d") in EARLY else 16
        return d.replace(hour=hour).tz_localize(ET).tz_convert("UTC")
