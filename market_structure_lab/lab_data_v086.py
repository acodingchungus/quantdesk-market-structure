"""Fixed research universes and offline input gates for the multi-strategy lab."""
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .actions_v084 import Action, schedule
from .archive_audit_v085 import reconcile
from .calendar_v085 import ET
from .fetch_alpaca_context import fetch_daily, save
from .readiness_v084 import _read_symbol, sessions

SECTORS = tuple("XLB XLE XLF XLI XLK XLP XLU XLV XLY".split())
UNIVERSE = {"bond": ("SPY", "IEF", "BIL"), "sector": SECTORS, "kde": ("SPY",)}
SPLIT_DAY = "2025-12-05"
SPLIT_FUNDS = ("XLB", "XLE", "XLK", "XLU", "XLY")


class LabAction(Action):
    allowed_symbols = (*SECTORS, *UNIVERSE["bond"])


def collect(root, trial, start, end, credentials, fetcher=fetch_daily):
    """Opt-in CLI only. Leave existing snapshots untouched and never infer a clean ledger."""
    if trial not in UNIVERSE:
        raise ValueError("Unknown research trial")
    folder = Path(root) / "lab_v086" / trial
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if not first < last < datetime.now(ET).date() or not 250 <= len(sessions(start, end)) <= 5000:
        raise ValueError("Choose 250–5,000 completed exchange sessions")
    folder.mkdir(parents=True, exist_ok=False)
    snapshot = dict(schema="quantdesk.snapshot.v1", start=start, end=end, feed="sip", hashes={})
    span = (last-first).days + 1
    parts = (span+899)//900
    for symbol in UNIVERSE[trial]:
        rows = []
        for j in range(parts):
            a = first + timedelta(days=span*j//parts)
            b = first + timedelta(days=span*(j+1)//parts-1)
            rows.extend(fetcher(symbol, str(a), str(b), "sip", *credentials))
        path = folder / (symbol + ".csv")
        save(rows, path, dict(provider="Alpaca", symbol=symbol, feed="sip",
                              start=start, end=end, adjustment="raw"))
        snapshot["hashes"][symbol] = sha256(path.read_bytes()).hexdigest()
    snapshot["retrieved_at_utc"] = datetime.now(timezone.utc).isoformat()
    template = dict(source="", reviewed=False, hashes=snapshot["hashes"], events=[])
    (folder / "actions.template.json").write_text(json.dumps(template, indent=2), encoding="utf8")
    (folder / "snapshot.json").write_text(json.dumps(snapshot, indent=2), encoding="utf8")
    return folder


def _ledger(folder, snapshot, symbols, dates):
    raw = (folder / "actions.json").read_bytes()
    ledger = json.loads(raw)
    if (not isinstance(ledger, dict) or ledger.get("reviewed") is not True or not isinstance(ledger.get("source"), str)
            or not ledger["source"].strip() or ledger.get("hashes") != snapshot["hashes"]
            or not isinstance(ledger.get("events"), list)):
        raise ValueError("Action coverage must be reviewed and tied to this snapshot")
    actions = [LabAction(**e) for e in ledger["events"]]
    if any(e.symbol not in symbols or e.ex_date not in dates or not isinstance(e.action_id, str)
           for e in actions):
        raise ValueError("Event outside study universe or dates")
    events = schedule(actions, dates)
    for s in symbols:
        if len(dates) >= 252 and not any(e.symbol == s and e.kind == "dividend" for e in actions):
            raise ValueError(f"Review missing distributions for {s}")
        if s in SPLIT_FUNDS and dates[0] < SPLIT_DAY <= dates[-1]:
            event = events.get(SPLIT_DAY, {}).get(s)
            if not event or event.kind != "split" or event.value != 2:
                raise ValueError(f"Review the 2:1 split for {s} on {SPLIT_DAY}")
    return events, sha256(raw).hexdigest()


def local_inputs(root, trial):
    """Never splice fallback inventory into a study or replace a failed input with demo data."""
    root = Path(root)
    symbols = UNIVERSE[trial]
    folder = root / "lab_v086" / trial
    manifest = folder / "snapshot.json"
    errors, frames, counts = [], {}, {}
    snapshot = None
    if manifest.is_file():
        manifest_bytes = manifest.read_bytes()
        snapshot = json.loads(manifest_bytes)
        if (snapshot.get("schema") != "quantdesk.snapshot.v1" or snapshot.get("feed") != "sip"
                or set(snapshot.get("hashes", {})) != set(symbols)):
            raise ValueError("Expected one raw SIP snapshot for the exact trial universe")
    else:
        errors.append("No dedicated snapshot. These counts describe local inventory only.")
    for s in symbols:
        item = {"errors": []}
        try:
            frames[s] = _read_symbol(folder if snapshot else root, s, snapshot, item)
        except (ValueError, KeyError, TypeError, OSError, OverflowError):
            item["errors"].append("missing_or_invalid_csv")
        counts[s] = item.get("rows", 0)
        problems = set(item["errors"])
        if snapshot:
            # Check raw discontinuities after applying documented splits below.
            problems -= {"raw_split_crossing_" + SPLIT_DAY, "review_large_price_move"}
        if problems:
            errors.append(s + " · " + ", ".join(sorted(problems)).replace("_", " "))
    audit = dict(rows=counts, blockers=errors, symbols=list(symbols))
    if errors:
        return audit, None, None
    dates = frames[symbols[0]].date.dt.strftime("%Y-%m-%d").tolist()
    if len(dates) > 5000:
        raise ValueError("Maximum history is 5,000 sessions")
    if not (folder / "actions.json").is_file():
        errors.append("Missing reviewed actions.json for this snapshot.")
        return audit, None, None
    events, digest = _ledger(folder, snapshot, symbols, dates)
    if "SPY" in symbols:
        evidence = reconcile(root, frames)["SPY"]
        if evidence["basis_review"] or evidence["over_30_bp"]:
            errors.append("Review raw SPY minute and daily price differences.")
    audit.update(snapshot={k: snapshot[k] for k in ("start", "end", "feed", "hashes")},
                 snapshot_sha256=sha256(manifest_bytes).hexdigest(), actions_sha256=digest)
    return audit, frames, events


def features(frames, events):
    """Forward share factors keep the history prefix stable. No future back-adjustment."""
    first = next(iter(frames.values()))
    dates = pd.DatetimeIndex(first.date)
    if not dates.equals(sessions(dates[0], dates[-1])):
        raise ValueError("Missing exchange session")
    prices, growth, factors = {}, {}, {}
    for symbol, frame in frames.items():
        if not dates.equals(pd.DatetimeIndex(frame.date)):
            raise ValueError("Unmatched dates across arms")
        raw = frame.close.to_numpy(dtype=float)
        ratio, payout = np.ones(len(dates)), np.zeros(len(dates))
        for day, by_symbol in events.items():
            action = by_symbol.get(symbol)
            if action:
                (ratio if action.kind == "split" else payout)[dates.get_loc(day)] = action.value
        factor = np.cumprod(ratio)
        price = raw * factor
        if (not np.isfinite(price).all() or (price <= 0).any()
                or (np.abs(price[1:] / price[:-1] - 1) > .25).any()):
            raise ValueError(f"Review {symbol} price discontinuity after splits")
        prices[symbol], factors[symbol] = price, factor
        growth[symbol] = np.cumprod(np.r_[1., (raw[1:]*ratio[1:] + payout[1:]) / raw[:-1]])
        if not np.isfinite(growth[symbol]).all() or (growth[symbol] <= 0).any():
            raise ValueError(f"Invalid return series for {symbol}")
    return pd.DataFrame(prices, index=dates), pd.DataFrame(growth, index=dates), factors


def synthetic(trial):
    """Seeded fixture, completely independent of user files."""
    dates = sessions("2021-01-04", "2025-12-31")
    rng = np.random.default_rng(860)
    market = rng.normal(.00022, .009, len(dates))
    frames, events = {}, {}
    for i, s in enumerate(UNIVERSE[trial]):
        r = rng.normal(.00008, .00003, len(dates)) if s == "BIL" else (
            rng.normal(.00008, .004, len(dates)) if s == "IEF" else
            market + rng.normal(0, .005, len(dates)))
        close = (90+6*i)*np.exp(np.cumsum(r))
        op = np.r_[close[0], close[:-1]]*np.exp(r*.4)
        if s in SPLIT_FUNDS:
            for values in (op, close):
                values[dates >= SPLIT_DAY] /= 2
            events.setdefault(SPLIT_DAY, {})[s] = LabAction(
                s+"-split", s, SPLIT_DAY, "split", 2, "2025-11-21T16:00Z", "2025-11-21T16:01Z")
        frames[s] = pd.DataFrame(dict(date=dates, open=op, high=np.maximum(op, close)*1.006,
                                      low=np.minimum(op, close)*.994, close=close, volume=1000))
    return dict(rows={s: len(dates) for s in frames}, blockers=[], seed=860), frames, events
