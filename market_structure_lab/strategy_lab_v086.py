"""Offline paired strategy runner. Only the explicit CLI collection path can contact a provider."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from .lab_data_v086 import UNIVERSE, collect, local_inputs, synthetic
from .lab_engine_v086 import decisions, replay, summarize
from .session_dates_v084 import calendar

TRIALS = {"bond": "QDS07", "sector": "QDS08", "kde": "KDE-SPY"}


def diagnostics(trial, records):
    """Only count target comparisons whose next open is already in the sample."""
    completed = [r for r in records if not r["pending"]]
    if trial == "bond":
        counts = dict(both_spy=0, both_cash=0, treasury_only=0, own_only=0)
        episodes = 0
        last = None
        for row in completed:
            a, b, _ = row["targets"]
            state = ("both_spy" if b else "treasury_only") if a else ("own_only" if b else "both_cash")
            counts[state] += 1
            episodes += int(bool(a) != bool(b) and state != last)
            last = state
        return dict(states=counts, disagreement_episodes=episodes)
    if trial == "sector":
        counts = [0]*4
        for row in completed:
            a, b, _ = row["targets"]
            counts[len(set(a) & set(b))] += 1
        return dict(common_holdings=counts)
    return {}


def _dump(data):
    return json.dumps(data, sort_keys=True, allow_nan=False, separators=(",", ":"))


def evaluate(root, trial="bond", source="local", bp=6, cash=10000, *, detailed=False):
    if (trial not in TRIALS or source not in ("local","demo")
            or bp not in (3,6,12) or cash not in (100,10000)):
        raise ValueError("Invalid strategy, dataset, cost or capital")
    result = dict(version="0.8.6", trial=TRIALS[trial], source=source, bp=bp, cash=cash,
                  status="blocked", orders_enabled=False, promotion_allowed=False,
                  calendar=calendar().name, proxy="next session open", research_only=True)
    try:
        audit, frames, events = synthetic(trial) if source == "demo" else local_inputs(root, trial)
        result["audit"] = audit
        if audit["blockers"]:
            return result
        signals = decisions(trial, frames, events)
        day = next(iter(frames.values())).date
        if not signals or min(signals) >= len(day)-1:
            audit["blockers"].append("Need a full warmup and at least one session after the first decision.")
            return result
    except (ValueError, TypeError, KeyError, AttributeError, OSError, OverflowError) as exc:
        if source == "demo":
            raise
        result.setdefault("audit", dict(rows={}, blockers=[]))["blockers"].append(
            str(exc) if isinstance(exc, ValueError) else "Incomplete or malformed local research files.")
        return result
    runs = [replay(trial, arm, frames, events, signals, cash, bp) for arm in range(3)]
    stats = summarize(trial, runs, cash)
    records = []
    for i, signal in signals.items():
        d = day.iloc[i]
        records.append(dict(signal_date=str(d.date()), earliest_date=str(calendar().next_session(d).date()),
                            pending=i == len(day)-1, **signal))
    targets = [r["targets"] for r in records if not r["pending"]]
    switches = sum(set(b[0]) != set(a[0]) for a,b in zip(targets, targets[1:]))
    different = sum(set(a) != set(b) for a,b,_ in targets)
    sources = ("lab_data_v086", "lab_engine_v086", "strategy_lab_v086", "strategy_v083",
               "core", "actions_v084", "calendar_v085", "session_dates_v084", "readiness_v084",
               "archive_audit_v085")
    code = {s: sha256(Path(__file__).with_name(s+".py").read_bytes()).hexdigest() for s in sources}
    result.update(status="synthetic" if source=="demo" else "retrospective", **stats,
                  decisions=len(records), completed=len(targets), different=different,
                  diagnostic=diagnostics(trial, records), switches=switches, code=code,
                  decision_log=records, simulations=runs)
    result["run_id"] = sha256(_dump(result).encode()).hexdigest()
    if not detailed:
        result.pop("simulations")
        result["decision_log"] = records[-12:]
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("trial", choices=UNIVERSE)
    p.add_argument("--root", type=Path, default=Path("data"))
    p.add_argument("--out", type=Path)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true")
    mode.add_argument("--collect", nargs=2, metavar=("START", "END"))
    args = p.parse_args(argv)
    if args.collect:
        from .credentials import get_alpaca_credentials
        path = collect(args.root, args.trial, *args.collect, get_alpaca_credentials())
        print("Snapshot saved. Review corporate actions before scoring.", path)
        return 0
    if not args.out:
        p.error("Choose a fresh --out folder")
    args.out.mkdir(parents=True, exist_ok=False)
    baseline = None
    for cash in (10000, 100):
        for bp in (6, 3, 12):
            run = evaluate(args.root, args.trial, "demo" if args.demo else "local", bp, cash, detailed=True)
            if run["status"] == "blocked":
                (args.out/"blocked.json").write_text(_dump(run), encoding="utf8")
                print(*run["audit"]["blockers"], sep="\n")
                return 2
            identity = _dump([run["audit"], run["code"], run["calendar"], run["decision_log"]])
            if baseline is not None and identity != baseline:
                raise ValueError("Inputs changed during comparison. Discard this batch.")
            baseline = identity
            with (args.out/f"{cash}-{bp}bp.json").open("x", encoding="utf8") as target:
                target.write(_dump(run))
            print(run["status"], cash, bp, run["run_id"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
