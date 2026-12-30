"""Explicit raw-price corporate actions. No assumptions about missing vendor history."""
from dataclasses import dataclass
from datetime import date
import math

import pandas as pd


@dataclass(frozen=True)
class Action:
    allowed_symbols = ("SPY", "QQQ")
    action_id: str
    symbol: str
    ex_date: str
    kind: str
    value: float
    published_at: str
    received_at: str
    pay_date: str | None = None

    def __post_init__(self):
        if not self.action_id or self.symbol not in self.allowed_symbols:
            raise ValueError("Invalid action identity")
        if not math.isfinite(self.value) or self.value <= 0 or isinstance(self.value, bool):
            raise ValueError("Invalid amount per share or split ratio")
        if self.kind not in ("split", "dividend") or (self.kind == "dividend") != (self.pay_date is not None):
            raise ValueError("Only dividends have payable dates")
        for day in (self.ex_date, self.pay_date):
            if day is not None and date.fromisoformat(day).isoformat() != day:
                raise ValueError("Expected a plain date")
        if self.pay_date and self.pay_date < self.ex_date:
            raise ValueError("Payment precedes entitlement")
        available_at(self.published_at, self.received_at)


def available_at(published_at, received_at):
    times = [pd.Timestamp(stamp) for stamp in (published_at, received_at)]
    if any(t.tzinfo is None for t in times):
        raise ValueError("Publication and receipt need explicit time zones")
    return max(t.tz_convert("UTC") for t in times)


def asof_vintages(records, cutoff):
    """Resolve explicitly timestamped revisions without using a file's latest value."""
    at = pd.Timestamp(cutoff)
    if at.tzinfo is None:
        raise ValueError("Cutoff needs an explicit time zone")
    selected = {}
    seen = set()
    for row in records:
        known = available_at(row["published_at"], row["received_at"])
        if known > at:
            continue
        key = row["observation_id"]
        if (key, known) in seen:
            raise ValueError("Ambiguous revision order")
        seen.add((key, known))
        if key not in selected or selected[key][0] < known:
            selected[key] = (known, row)
    return {k: v[1] for k, v in sorted(selected.items())}


def schedule(actions, sessions):
    """Require events known before the ex-session. Ambiguous combinations block."""
    by_date = {}
    ids = set()
    for event in actions:
        if not sessions[0] <= event.ex_date <= sessions[-1]:
            continue
        if event.ex_date not in sessions:
            raise ValueError("Action on a non-session")
        known = available_at(event.published_at, event.received_at)
        if known >= pd.Timestamp(event.ex_date, tz="America/New_York"):
            raise ValueError("Late or revised action requires vintage reconciliation")
        bucket = by_date.setdefault(event.ex_date, {})
        if event.action_id in ids or event.symbol in bucket:
            raise ValueError("Duplicate or ambiguous corporate action")
        ids.add(event.action_id)
        bucket[event.symbol] = event
    return by_date
