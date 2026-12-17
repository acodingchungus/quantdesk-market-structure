"""Local inventory and independent daily levels and cross-market studies."""
import argparse
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
from importlib.util import find_spec
import json
from pathlib import Path
import tempfile
from zoneinfo import ZoneInfo

import pandas as pd

from .core import load_bars
from .actions_v084 import Action, schedule
from .archive_audit_v085 import reconcile
from .evidence_v085 import collect_actions, collect_quotes, review_actions, verify_quotes
from .comparison_v084 import TARGETS, capacity
from .fetch_alpaca_context import fetch_daily, save
from .session_dates_v084 import calendar, OfflineDates

SYMBOLS = ("SPY", "QQQ", "NVDA", "SMH", "XLK", "IWM")
MINIMUM = 250
ET = ZoneInfo("America/New_York")
KNOWN_SPLITS = {"XLK": "2025-12-05", "NVDA": "2024-06-10"}


def sessions(start, end):
    return calendar().sessions_in_range(start, end).tz_localize(None)


def _frame_digest(frame):
    return sha256(frame.to_csv(index=False, lineterminator="\n").encode()).hexdigest()


def download(folder, start, end, feed, key, secret, *, fetcher=fetch_daily, levels=False,
             with_actions=False, action_opener=None):
    """One write per snapshot. A partial download cannot pass the audit."""
    symbols = TARGETS if levels else SYMBOLS
    if with_actions and not levels:
        raise ValueError("Corporate action evidence requires the two-target study")
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    limit = 5475 if levels else 900
    if (feed not in ("iex", "sip") or last >= datetime.now(ET).date()
            or not 0 < (last - first).days <= limit):
        raise ValueError(f"Expected historical endpoints at most {limit} days apart and one feed")
    if len(sessions(first, last)) < MINIMUM:
        raise ValueError("Requested range has fewer than 250 sessions")
    for symbol, day in KNOWN_SPLITS.items():
        if symbol in symbols and first < date.fromisoformat(day) <= last:
            raise ValueError(f"{symbol} split on {day}. Choose a window without a raw split crossing.")
    folder.mkdir(parents=True, exist_ok=False)
    manifest = {"schema": "quantdesk.snapshot.v1", "feed": feed, "start": start,
                "end": end, "hashes": {}}
    # Split long target histories into balanced, non-overlapping requests so
    # the final request cannot consist solely of a holiday or weekend.
    count = (last - first).days + 1
    parts = (count + 900) // 901
    for symbol in symbols:
        rows = []
        for i in range(parts):
            a = first + timedelta(days=count * i // parts)
            b = first + timedelta(days=count * (i + 1) // parts - 1)
            rows.extend(fetcher(symbol, a.isoformat(), b.isoformat(), feed, key, secret))
        path = folder / f"{symbol}.csv"
        save(rows, path, {"provider": "Alpaca", "symbol": symbol, "feed": feed,
                          "adjustment": "raw", "start": start, "end": end})
        manifest["hashes"][symbol] = sha256(path.read_bytes()).hexdigest()
    if with_actions:
        manifest["provider_actions_sha256"] = collect_actions(
            folder, start, end, manifest["hashes"], (key, secret), action_opener)
    manifest["retrieved_at_utc"] = datetime.now(timezone.utc).astimezone(timezone.utc).isoformat()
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
    item.update(rows=len(days), start=start, end=end, sha256=digest, frame_sha256=_frame_digest(frame),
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


def inspect_data(folder, *, levels=False):
    """Load once and retain the same in-memory frames for the subsequent study."""
    symbols = TARGETS if levels else SYMBOLS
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
    for sym in symbols:
        item = items[sym] = {"errors": []}
        try:
            frames[sym] = _read_symbol(folder, sym, snapshot, item)
        except (ValueError, OSError, KeyError, TypeError, OverflowError) as exc:
            item["errors"].append(str(exc))
    union = pd.DatetimeIndex([])
    for frame in frames.values():
        union = union.union(pd.DatetimeIndex(frame.date))
    common = union
    for sym in symbols:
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
    actions = None
    if levels and (folder / "actions.json").is_file():
        try:
            raw = (folder / "actions.json").read_bytes()
            supplied = json.loads(raw)
            if (not snapshot or not isinstance(supplied, dict) or not supplied.get("source")
                    or supplied.get("hashes") != {s: snapshot["hashes"][s] for s in TARGETS}
                    or not isinstance(supplied.get("events"), list)):
                raise ValueError("Expected an action ledger bound to both target digests")
            events = [Action(**e) for e in supplied["events"]]
            dates = common.strftime("%Y-%m-%d").tolist()
            if any(e.ex_date not in dates for e in events):
                raise ValueError("Action outside reviewed session range")
            schedule(events, dates)
            if any(e.kind == "split" for e in events):
                blockers.append("split_signal_rebase_required")
            actions = {"sha256": sha256(raw).hexdigest(), "ledger": supplied}
        except (ValueError, TypeError, KeyError, OverflowError, OSError):
            blockers.append("invalid_action_ledger")
    provider = None
    if (folder / "provider_actions.json").exists() or "provider_actions_sha256" in (snapshot or {}):
        try:
            provider = review_actions(folder, snapshot or {})
            if provider["review"]:
                blockers.append("provider_actions_need_review")
            if actions:
                observed = sorted((e["symbol"], e["ex_date"], e["rate"], e["pay_date"])
                                  for e in provider["cash_dividends"])
                supplied_events = sorted((e.symbol, e.ex_date, e.value, e.pay_date)
                                         for e in events if e.kind == "dividend")
                if observed != supplied_events:
                    blockers.append("action_ledger_conflict")
        except (ValueError, TypeError, AttributeError, KeyError, OverflowError, OSError):
            blockers.append("invalid_provider_actions")
    archive = reconcile(folder, frames)
    if any(x["basis_review"] or x["over_30_bp"] for x in archive.values()):
        blockers.append("review_daily_basis")
    report = {"ready": not blockers, "blockers": blockers, "calendar": calendar().name,
              "sip_archive": archive,
              "provider_action_review": provider,
              "experiment": "E01" if levels else "cross_confirmation",
              "snapshot_retrieved_at_utc": (snapshot or {}).get("retrieved_at_utc"),
              "actions": actions,
              "maximum_candidates_per_arm": capacity(len(common)),
              "shared_dates": len(common), "minimum": MINIMUM,
              "shared_range": [str(common[0].date()), str(common[-1].date())] if len(common) else [],
              "symbols": items}
    return report, frames


def study(report, frames, destination):
    if not report["ready"]:
        raise ValueError("Resolve all readiness blockers first")
    if set(frames) != set(report["symbols"]) or any(
            _frame_digest(frame) != report["symbols"][s]["frame_sha256"] for s, frame in frames.items()):
        raise ValueError("Data changed after audit")
    if report["experiment"] == "E01":
        from .comparison_v084 import compare
        return compare(report, frames, destination)
    if report["experiment"] != "cross_confirmation" or set(frames) != set(SYMBOLS):
        raise ValueError("Expected all six symbols for confirmation")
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
    parser.add_argument("--levels", action="store_true", help="E01 paired SPY/QQQ levels study only")
    parser.add_argument("--with-actions", action="store_true", help="Archive provider events with --levels --download")
    parser.add_argument("--quotes", metavar="DAY", help="Request two historical SIP windows for both targets")
    parser.add_argument("--verify-quotes", action="store_true", help="Verify existing quote sample offline")
    parser.add_argument("--open", action="store_true", help="Open the new local HTML report")
    parser.add_argument("--download", nargs=2, metavar=("START", "END"),
                        help="Explicit read-only Alpaca request into a NEW directory")
    parser.add_argument("--feed", choices=("sip", "iex"), default="sip")
    args = parser.parse_args(argv)
    if sum(map(bool, (args.quotes, args.verify_quotes, args.download))) > 1:
        parser.error("Select one collection or verification operation")
    if args.with_actions and not (args.levels and args.download):
        parser.error("Use --with-actions with --levels --download")
    if (args.quotes or args.verify_quotes) and (args.feed != "sip" or args.levels):
        parser.error("Quote samples use SIP in a dedicated directory")
    try:
        if args.quotes or args.verify_quotes:
            if args.quotes:
                if args.data_dir.exists():
                    raise ValueError("Choose a new quote folder")
                from .credentials import get_alpaca_credentials
                collect_quotes(args.data_dir, args.quotes, get_alpaca_credentials())
            result = verify_quotes(args.data_dir)
            print("SIP quote sample:", result["day"], args.data_dir / "quotes.json")
            for symbol, row in result["symbols"].items():
                print(symbol, row["status"], "entry rows", row["entry"]["rows"], "exit rows", row["exit"]["rows"])
            return 0 if all(r["status"] == "paired" for r in result["symbols"].values()) else 2
        if args.download:
            from .credentials import get_alpaca_credentials
            if args.data_dir.exists():
                raise ValueError("Choose a new snapshot folder. Existing data is preserved.")
            download(args.data_dir, *args.download, args.feed, *get_alpaca_credentials(),
                     levels=args.levels, with_actions=args.with_actions)
        report, frames = inspect_data(args.data_dir, levels=args.levels)
        if args.levels and args.study and not report["ready"]:
            from .comparison_v084 import check_replay
            try:
                print("Checking historical cutoff consistency only. The study remains blocked.")
                report["diagnostic"] = check_replay(frames, calendar())
                check = report["diagnostic"]
                print("Cutoffs:", check["cutoffs"], "Mismatches:", len(check["mismatches"]))
            except (ValueError, KeyError, IndexError, TypeError, OverflowError) as exc:
                report["diagnostic_error"] = str(exc)
        root = Path("outputs/v085")
        root.mkdir(parents=True, exist_ok=True)
        out = Path(tempfile.mkdtemp(prefix="check-", dir=root))
        (out / "audit.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        for sym, info in report["symbols"].items():
            print(sym, info.get("rows", 0), info.get("start", "?"), info.get("end", "?"),
                  ", ".join(info["errors"]) or "OK")
        print("Shared dates:", report["shared_dates"], "/", MINIMUM, report["shared_range"])
        if args.levels:
            print("Theoretical maximum signals per arm:", report["maximum_candidates_per_arm"])
        print("Audit:", out / "audit.json")
        from .review_v084 import render
        page = out / "review.html"
        page.write_text(render(report, args.data_dir), encoding="utf-8")
        print("Local review:", page)
        if args.open:
            import webbrowser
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
