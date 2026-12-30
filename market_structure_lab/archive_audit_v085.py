"""Reconcile immutable raw SIP minute partitions against the local daily series."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .calendar_v085 import ET
from .session_dates_v084 import calendar
from .sip_archive import meta_path


def _partition(path, symbol, day):
    raw = path.read_bytes()
    meta = json.loads(meta_path(path).read_bytes())
    expected = dict(provider="Alpaca", symbol=symbol, session=day, feed="sip", kind="bars",
                    price_adjustment="RAW", stored_bar_timestamp="END_PLUS_1_MIN",
                    sha256=sha256(raw).hexdigest())
    if not isinstance(meta, dict) or any(meta.get(k) != v for k, v in expected.items()):
        raise ValueError("Metadata or checksum mismatch")
    end = calendar().session_close(day)
    first = pd.Timestamp(day + " 09:31", tz=ET).tz_convert("UTC")
    expected_times = pd.date_range(first, end, freq="min")
    df = pd.read_csv(BytesIO(raw), compression="gzip")
    if len(df) != meta.get("rows") or len(df) != len(expected_times):
        raise ValueError("Incorrect number of minutes")
    stamps = pd.DatetimeIndex(pd.to_datetime(df.timestamp, errors="raise"))
    if stamps.tz is None or not stamps.tz_convert("UTC").equals(expected_times):
        raise ValueError("Missing, duplicate or off-session minute")
    data = df[["open", "high", "low", "close", "volume"]].to_numpy(dtype=float)
    o, h, low, c, v = data.T
    if (not np.isfinite(data).all() or (low <= 0).any() or (v < 0).any()
            or (h < np.maximum(o, c)).any() or (low > np.minimum(o, c)).any()):
        raise ValueError("Invalid minute OHLCV")
    return {"sha256": expected["sha256"], "minutes": len(df), "close": float(c[-1]),
            "early_close": end.tz_convert(ET).hour < 16}


def basis_shifts(rows):
    """Screen adjacent five-session medians. Flags are prompts for investigation only."""
    dates = sorted(d for d, row in rows.items() if "difference_bp" in row)
    candidates = []
    for i in range(5, len(dates)-4):
        window = dates[i-5:i+5]
        if len(calendar().sessions_in_range(window[0], window[-1])) != 10:
            continue
        x = np.array([rows[d]["difference_bp"] for d in window])
        before, after = np.median(x[:5]), np.median(x[5:])
        noise = np.median(abs(x - np.repeat([before, after], 5)))
        change = abs(after-before)
        if change >= max(5, 4*noise):
            loss = float(abs(x - np.repeat([before, after], 5)).sum())
            candidates.append((loss, i, float(before), float(after)))
    selected = {}
    for _, i, before, after in sorted(candidates):
        if all(abs(i - j) >= 5 for j in selected):
            selected[i] = dict(session=dates[i], before_bp=before, after_bp=after)
    return [selected[j] for j in sorted(selected)]


def reconcile(folder, daily):
    """Checks describe the stored interval only. Never substitute a minute close for a daily bar."""
    result = {}
    for symbol in ("SPY", "QQQ"):
        root = Path(folder) / "archive" / "sip" / "bars" / symbol
        bars = {p.name[:-7]: p for p in root.glob("*.csv.gz")}
        rows, gaps, errors = {}, [], {}
        daily_prices = (dict(zip(daily[symbol].date.dt.strftime("%Y-%m-%d"), daily[symbol].close))
                        if symbol in daily else {})
        for day, path in sorted(bars.items()):
            try:
                record = _partition(path, symbol, day)
                if day in daily_prices:
                    record["difference_bp"] = round(10000 * (record["close"] / daily_prices[day] - 1), 6)
                rows[day] = record
            except (ValueError, KeyError, TypeError, OSError, EOFError, AttributeError) as exc:
                errors[day] = str(exc)
        if rows:
            days = calendar().sessions_in_range(min(rows), max(rows)).strftime("%Y-%m-%d")
            gaps = [d for d in days if d not in bars]
        diffs = [abs(r["difference_bp"]) for r in rows.values() if "difference_bp" in r]
        result[symbol] = {"sessions": rows, "errors": errors, "missing_inside_range": gaps,
                          "basis_review": basis_shifts(rows),
                          "minutes": sum(r["minutes"] for r in rows.values()),
                          "compared": len(diffs), "max_absolute_difference_bp": max(diffs, default=None),
                          "over_30_bp": sum(d > 30 for d in diffs)}
    return result
