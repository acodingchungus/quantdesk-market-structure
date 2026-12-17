"""Local research inventory, immutable six-symbol downloads and gated study."""
import argparse
from datetime import date, datetime
from hashlib import sha256
from io import BytesIO
from importlib.util import find_spec
import json
from pathlib import Path
import tempfile
from zoneinfo import ZoneInfo

import pandas as pd

from .core import load_bars
from .fetch_alpaca_context import fetch_daily, save
from .session_dates_v084 import calendar, OfflineDates

SYMBOLS = ("SPY", "QQQ", "NVDA", "SMH", "XLK", "IWM")
MINIMUM = 250
ET = ZoneInfo("America/New_York")
KNOWN_SPLITS = {"XLK": "2025-12-05", "NVDA": "2024-06-10"}


def sessions(start, end):
    return calendar().sessions_in_range(start, end).tz_localize(None)


def download(folder, start, end, feed, key, secret, *, fetcher=fetch_daily):
    """Write once. Publish the hash manifest only when all six downloads finish."""
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if (feed not in ("iex", "sip") or last >= datetime.now(ET).date()
            or not 0 < (last - first).days <= 900):
        raise ValueError("Expected historical endpoints at most 900 days apart and one feed")
    if len(sessions(first, last)) < MINIMUM:
        raise ValueError("Requested range has fewer than 250 sessions")
    for symbol, day in KNOWN_SPLITS.items():
        if first < date.fromisoformat(day) <= last:
            raise ValueError(f"{symbol} split on {day}. Choose a window without a raw split crossing.")
    folder.mkdir(parents=True, exist_ok=False)
    manifest = {"schema": "quantdesk.snapshot.v1", "feed": feed, "start": start,
                "end": end, "hashes": {}}
    for symbol in SYMBOLS:
        rows = fetcher(symbol, start, end, feed, key, secret)
        path = folder / f"{symbol}.csv"
        save(rows, path, {"provider": "Alpaca", "symbol": symbol, "feed": feed,
                          "adjustment": "raw", "start": start, "end": end})
        manifest["hashes"][symbol] = sha256(path.read_bytes()).hexdigest()
    with (folder / "snapshot.json").open("x", encoding="utf-8") as stream:
        json.dump(manifest, stream, indent=2)


def _read_symbol(folder, symbol, snapshot, item):
    path = folder / f"{symbol}.csv"
    if snapshot is None and not path.exists():
        path = folder / "context" / path.name
    if not path.is_file():
        raise ValueError("missing_csv")
    raw = path.read_bytes()
    digest = sha256(raw).hexdigest()
    frame = load_bars(BytesIO(raw))
    days = pd.DatetimeIndex(frame.date)
    if pd.read_csv(BytesIO(raw), dtype=str)["date"].tolist() != days.strftime("%Y-%m-%d").tolist():
        raise ValueError("expected_plain_session_dates")
    meta_path = path.with_suffix(".meta.json")
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    if not isinstance(meta, dict):
        raise ValueError("invalid_metadata")
    start, end = str(days[0].date()), str(days[-1].date())
    expected = sessions(start, end)
    item.update(rows=len(days), start=start, end=end, sha256=digest,
                provider=meta.get("provider"), feed=meta.get("feed"),
                basis=meta.get("adjustment"),
                missing=expected.difference(days).strftime("%Y-%m-%d").tolist(),
                extra=days.difference(expected).strftime("%Y-%m-%d").tolist())
    errors = item["errors"]
    if len(days) < MINIMUM:
        errors.append("short_history")
    if item["missing"] or item["extra"]:
        errors.append("calendar_gap_or_extra")
    if days[-1].date() >= datetime.now(ET).date():
        errors.append("current_or_future_session")
    if (meta.get("provider") != "Alpaca" or meta.get("symbol") != symbol
            or meta.get("feed") not in ("sip", "iex") or meta.get("bars") != len(days)):
        errors.append("unverified_source")
    if item["basis"] != "raw":
        errors.append("raw_basis_required")
    if meta and meta.get("sha256") != digest:
        errors.append("sidecar_hash_mismatch")
    if snapshot is not None:
        if snapshot["hashes"].get(symbol) != digest:
            errors.append("snapshot_hash_mismatch")
        if any(meta.get(k) != snapshot[k] for k in ("start", "end", "feed")):
            errors.append("snapshot_metadata_mismatch")
        if not days.equals(sessions(snapshot["start"], snapshot["end"])):
            errors.append("incomplete_requested_window")
    split = KNOWN_SPLITS.get(symbol)
    if split and start < split <= end and item["basis"] == "raw":
        errors.append("raw_split_crossing_" + split)
    jumps = frame.loc[frame.close.pct_change(fill_method=None).abs() > .25, "date"]
    if len(jumps):
        item["review_dates"] = jumps.dt.strftime("%Y-%m-%d").tolist()
        errors.append("review_large_price_move")
    return frame


def inspect_data(folder):
    """Load once and retain the same in-memory frames for the subsequent study."""
    snapshot_path = folder / "snapshot.json"
    snapshot = None
    blockers = []
    if snapshot_path.is_file():
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        if (not isinstance(snapshot, dict) or snapshot.get("schema") != "quantdesk.snapshot.v1"
                or not isinstance(snapshot.get("hashes"), dict)
                or snapshot.get("feed") not in ("sip", "iex")
                or not all(isinstance(snapshot.get(k), str) for k in ("start", "end"))):
            raise ValueError("Invalid snapshot manifest")
        date.fromisoformat(snapshot["start"])
        date.fromisoformat(snapshot["end"])
    else:
        blockers.append("missing_snapshot_manifest")
    items, frames = {}, {}
    for sym in SYMBOLS:
        item = items[sym] = {"errors": []}
        try:
            frames[sym] = _read_symbol(folder, sym, snapshot, item)
        except (ValueError, OSError, KeyError, TypeError, OverflowError) as exc:
            item["errors"].append(str(exc))
    union = pd.DatetimeIndex([])
    for frame in frames.values():
        union = union.union(pd.DatetimeIndex(frame.date))
    common = union
    for sym in SYMBOLS:
        dates = pd.DatetimeIndex(frames[sym].date) if sym in frames else pd.DatetimeIndex([])
        common = common.intersection(dates)
        absent = union.difference(dates)
        if len(absent):
            items[sym]["first_mismatch"] = str(absent[0].date())
            items[sym]["errors"].append("unequal_session_dates")
    if len(common) < MINIMUM:
        blockers.append("insufficient_overlap")
    if any(s["errors"] for s in items.values()):
        blockers.append("symbol_checks_failed")
    if isinstance(calendar(), OfflineDates):
        blockers.append("install_exchange_calendars_for_study")
    if find_spec("market_structure_lab.research_pipeline_v083") is None:
        blockers.append("update_local_checkout_to_v083")
    report = {"ready": not blockers, "blockers": blockers, "calendar": calendar().name,
              "shared_dates": len(common), "minimum": MINIMUM,
              "shared_range": [str(common[0].date()), str(common[-1].date())] if len(common) else [],
              "symbols": items}
    return report, frames


def study(report, frames, destination):
    if not report["ready"]:
        raise ValueError("Resolve all readiness blockers first")
    from .research_pipeline_v083 import create_study, export_study
    records = {s: {"source": "Alpaca " + x["feed"], "price_basis": x["basis"],
                   "sha256": x["sha256"]} for s, x in report["symbols"].items()}
    result = create_study(records, frames, initial_cash=100.0)
    export_study(result, destination)
    return result["manifest"]["run_id"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--study", action="store_true", help="Run after successful checks")
    parser.add_argument("--open", action="store_true", help="Open the new local HTML report")
    parser.add_argument("--download", nargs=2, metavar=("START", "END"),
                        help="Explicit read-only Alpaca request into a NEW directory")
    parser.add_argument("--feed", choices=("sip", "iex"), default="sip")
    args = parser.parse_args(argv)
    try:
        if args.download:
            from .credentials import get_alpaca_credentials
            if args.data_dir.exists():
                raise ValueError("Choose a new snapshot folder. Existing data is preserved.")
            download(args.data_dir, *args.download, args.feed, *get_alpaca_credentials())
        report, frames = inspect_data(args.data_dir)
        root = Path("outputs/v084")
        root.mkdir(parents=True, exist_ok=True)
        out = Path(tempfile.mkdtemp(prefix="check-", dir=root))
        (out / "audit.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        for sym, info in report["symbols"].items():
            print(sym, info.get("rows", 0), info.get("start", "?"), info.get("end", "?"),
                  ", ".join(info["errors"]) or "OK")
        print("Shared dates:", report["shared_dates"], "/", MINIMUM, report["shared_range"])
        print("Audit:", out / "audit.json")
        if args.open:
            import webbrowser
            from .review_v084 import render
            page = out / "review.html"
            page.write_text(render(report, args.data_dir), encoding="utf-8")
            print("Local review:", page)
            if not report["ready"] or not args.study:
                webbrowser.open(page.resolve().as_uri())
        if not report["ready"]:
            print("BLOCKED:", ", ".join(report["blockers"]))
            return 2
        if args.study:
            print("Research run:", study(report, frames, out / "study"))
            print("Report:", out / "study/report.html")
            if args.open:
                webbrowser.open((out / "study/report.html").resolve().as_uri())
        return 0
    except (ImportError, RuntimeError, OSError, ValueError, KeyError, TypeError) as exc:
        print("BLOCKED:", exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
