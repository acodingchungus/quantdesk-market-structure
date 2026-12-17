"""Retrospective, paired SPY/QQQ level study. No provider or broker access."""
from dataclasses import asdict
from hashlib import sha256
from html import escape
import json
from pathlib import Path

import numpy as np

from .core import Config
from .actions_v084 import Action
from .strategy_v083 import (CostAssumptions, LEVEL_SOURCES, StrategyPolicy,
                            _hash, decisions_for_target, simulate_portfolio)


TARGETS = ("SPY", "QQQ")
KDE = "kde_long_only"
CONTROLS = ("prior_day", "trailing_20")
PER_SIDE = (3, 6, 12)
BLOCKS = (5, 10, 20)
DRAWS = 10_000
SEED = 2026
MIN_EVENTS = 100
MIN_DATES = 30


def capacity(n):
    """Upper bound even if every available opportunity produced a long event."""
    config = Config()
    days = max(0, n - config.lookback)
    return len(TARGETS) * ((days + config.cooldown_bars) // (1 + config.cooldown_bars))


def _stationary_intervals(differences, block):
    """Resample the whole vector of paired daily differences in common circular blocks."""
    x = np.asarray(differences, dtype=float)
    if x.ndim != 2 or not len(x) or not np.isfinite(x).all() or block < 1:
        raise ValueError("Expected finite daily pairs and a positive mean block length")
    n, k = x.shape
    rng = np.random.default_rng(SEED)
    means = np.empty((DRAWS, k))
    clock = np.arange(n)
    for left in range(0, DRAWS, 128):
        rows = means[left:left + 128]
        starts = rng.integers(n, size=(len(rows), n))
        restart = rng.random(starts.shape) < 1 / block
        restart[:, 0] = True
        anchor = np.maximum.accumulate(np.where(restart, clock, 0), axis=1)
        indices = (np.take_along_axis(starts, anchor, axis=1) + clock - anchor) % n
        rows[:] = x[indices].mean(axis=1)
    return np.quantile(means, [.025, .975], axis=0).T.tolist()


def _monthly(days, values):
    """Drop a calendar month of scored dates, retaining original decisions and NAV."""
    months = np.array([d[:7] for d in days])
    result = {}
    for month in np.unique(months):
        mask = months == month
        result[str(month)] = {
            "sessions": int(mask.sum()), "sum_daily_difference_bp": float(values[mask].sum()),
            "mean_without_month_bp": None if mask.all() else float(values[~mask].mean())}
    return result


def _scores(sim, days):
    nav = sim["equity"]
    start = Config().lookback
    scored = nav[start:]
    if [r["session"] for r in scored] != days or not days:
        raise ValueError("Daily return comparison requires matching eligible sessions")
    values = np.array([r["equity"] for r in nav[start - 1:]], dtype=float)
    if not np.isfinite(values).all() or (values <= 0).any():
        raise ValueError("Missing or invalid portfolio mark")
    filled = {f["session"] for f in sim["fills"]}
    return 10_000 * np.diff(values) / values[:-1], {
        "mean_close_exposure_pct": float(100 * np.mean([r["market_value"] / r["equity"] for r in scored])),
        "idle_sessions": sum(not r["open_positions"] and r["session"] not in filled for r in scored),
        "closed": sim["completed_trades"], "open": sim["unclosed_positions"],
        "pending": len(sim["pending_entries"]), "skipped": len(sim["skipped"]),
        "marked_return_pct": sim["net_return_pct"], "drawdown_pct": sim["max_drawdown_pct"]}


def _sample(decisions):
    selected = [d for d in decisions if d["action"] == "BUY_CANDIDATE"]
    dates = {d["asof_completed_session"] for d in selected}
    return {"events": len(selected), "distinct_dates": len(dates),
            "events_needed": max(0, MIN_EVENTS - len(selected)),
            "dates_needed": max(0, MIN_DATES - len(dates))}


def _decisions(frames, calendar=None):
    decisions = {arm: [] for arm in LEVEL_SOURCES}
    for symbol in TARGETS:
        by_arm = decisions_for_target(frames[symbol], symbol, None, StrategyPolicy(), calendar=calendar)
        for arm, rows in by_arm.items():
            decisions[arm].extend(rows)
    for rows in decisions.values():
        rows.sort(key=lambda d: (d["asof_completed_session"], d["symbol"]))
    return decisions


def check_replay(frames, calendar):
    """Reproduce the accounting regression on fixed intents. Never return performance."""
    if set(frames) != set(TARGETS) or not Config().lookback < len(frames["SPY"]) <= 1200:
        raise ValueError("The exhaustive diagnostic needs 181 to 1,200 aligned observations per target")
    decisions = _decisions(frames, calendar)
    signals = [r for r in decisions[KDE] if r["action"] == "BUY_CANDIDATE"]
    reference = simulate_portfolio(frames, signals, calendar=calendar)
    dates = [row["session"] for row in reference["equity"]]
    bad = []
    for i in range(Config().lookback, len(dates)):
        end = dates[i]
        part = simulate_portfolio({s: f.iloc[:i+1] for s, f in frames.items()},
                                  [d for d in signals if d["asof_completed_session"] <= end],
                                  calendar=calendar)
        if (part["equity"] != reference["equity"][:i+1]
                or part["fills"] != [f for f in reference["fills"] if f["session"] <= end]
                or part["trades"] != [t for t in reference["trades"] if t["exit_date"] <= end]
                or {d["decision_id"] for d in part["pending_entries"]} !=
                   {d["decision_id"] for d in signals if d["asof_completed_session"] == end}):
            bad.append(end)
    return {"cutoffs": len(dates)-Config().lookback, "mismatches": bad,
            "sample": {arm: _sample(rows) for arm, rows in decisions.items()},
            "closed": reference["completed_trades"], "open": reference["unclosed_positions"],
            "pending": len(reference["pending_entries"]),
            "scope": "Fixed KDE intents, accounting only. Local prices and corporate actions unverified."}


def _diagnosis(sample, scores, control):
    reasons = []
    for arm in (KDE, control):
        if sample[arm]["events_needed"] or sample[arm]["dates_needed"]:
            reasons.append(arm + "_insufficient_sample")
    primary = scores["6"]
    if primary["daily_mean_bp"] <= 0 or primary["ci95_bp"]["10"][0] <= 0:
        reasons.append("positive_primary_increment_unresolved")
    if scores["12"]["daily_mean_bp"] < 0:
        reasons.append("negative_at_12_bp")
    if any(m["mean_without_month_bp"] is None or m["mean_without_month_bp"] <= 0
           for m in primary["months"].values()):
        reasons.append("month_omission_unstable_or_unavailable")
    if abs(primary["exposure_difference_pp"]) > 5:
        reasons.append("exposure_matched_comparison_required")
    return reasons


def _protocol(report):
    names = ("core", "strategy_v083", "actions_v084", "comparison_v084", "data_quality_v083",
             "readiness_v084", "session_dates_v084", "calendar_v085", "archive_audit_v085", "sip_archive")
    return {"experiment": "E01", "schema": "quantdesk.paired_levels.v1",
            "reference_commit": "df3c8ee3314ede640d99c0643f73ee3f1b2e771e",
            "code_sha256": {n: sha256(Path(__file__).with_name(n + ".py").read_bytes()).hexdigest()
                            for n in names},
            "input_audit": report, "policy": asdict(StrategyPolicy()), "scanner": asdict(Config()),
            "level_sources": LEVEL_SOURCES, "costs_per_side_bp": PER_SIDE,
            "primary": "KDE minus prior day, mean daily net bp at 6 bp per side, block 10",
            "primary_cash": 10_000, "feasibility_cash": 100, "expected_block_lengths": BLOCKS,
            "draws": DRAWS, "seed": SEED, "minimum_events": MIN_EVENTS, "minimum_dates": MIN_DATES,
            "eligibility": "Every session after warmup, including idle dates. No terminal liquidation.",
            "timing": "Completed session signal, next open, signal plus three close. Daily proxies.",
            "gates": "Positive primary lower limit and all month omissions, nonnegative at 12 bp, "
                     "additional exposure matching required above 5 percentage points.",
            "evaluation": "Retrospective raw price sensitivity. No verified publication or action ledger.",
            "orders_enabled": False, "promotion_allowed": False}


def compare(report, frames, out):
    """Called by the two-target readiness path with the exact in-memory audited frames."""
    if not report["ready"] or set(report["symbols"]) != set(TARGETS) or set(frames) != set(TARGETS):
        raise ValueError("Expected an audited two-target snapshot")
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)

    def save(name, value):
        with (out / name).open("x", encoding="utf8") as f:
            json.dump(value, f, sort_keys=True, allow_nan=False, separators=(",", ":"))
            f.write("\n")

    protocol = _protocol(report)
    save("protocol.json", protocol)
    actions = tuple(Action(**row) for row in report["actions"]["ledger"]["events"]) if report["actions"] else ()
    days = frames["SPY"].date.dt.strftime("%Y-%m-%d").tolist()[Config().lookback:]
    decisions = _decisions(frames)
    save("decisions.json", decisions)
    sample = {arm: _sample(rows) for arm, rows in decisions.items()}
    summaries, deltas, pairs = {}, {}, {control: {} for control in CONTROLS}
    for cash in (10_000, 100):
        summaries[str(cash)] = {}
        for bp in PER_SIDE:
            # Total per side, including half the two bp assumed full spread.
            costs = CostAssumptions(full_spread_bps=2, slippage_per_side_bps=bp - 1)
            runs = summaries[str(cash)][str(bp)] = {}
            returns = {}
            for arm, rows in decisions.items():
                sim = simulate_portfolio(frames, rows, costs=costs, initial_cash=cash, actions=actions)
                returns[arm], runs[arm] = _scores(sim, days)
                save(f"{arm}_{cash}_{bp}bp.json", sim)
            if cash == 10_000:
                for control in CONTROLS:
                    diff = deltas[control, str(bp)] = returns[KDE] - returns[control]
                    pairs[control][str(bp)] = {
                        "daily_mean_bp": float(diff.mean()), "months": _monthly(days, diff),
                        "exposure_difference_pp": runs[KDE]["mean_close_exposure_pct"]
                                                  - runs[control]["mean_close_exposure_pct"],
                        "ci95_bp": {}}
    differences = np.column_stack(list(deltas.values()))
    save("daily_differences.json", {"sessions": days, "columns": list(deltas),
                                    "kde_minus_control_bp": differences.tolist()})
    for length in BLOCKS:
        for (arm, bp), bounds in zip(deltas, _stationary_intervals(differences, length)):
            pairs[arm][bp]["ci95_bp"][str(length)] = bounds
    summary = {"protocol_id": _hash(protocol), "sessions": len(days), "sample": sample,
               "portfolios": summaries, "paired": pairs, "promotion_allowed": False,
               "unresolved": {c: _diagnosis(sample, pairs[c], c) for c in CONTROLS}}
    summary["run_id"] = _hash(summary)
    save("report.json", summary)
    (out / "report.html").write_text(_html(summary), encoding="utf8")
    return summary["run_id"]


def _html(result):
    names = {KDE: "KDE", "prior_day": "Prior session", "trailing_20": "Trailing 20"}
    counts = []
    for arm, info in result["sample"].items():
        sim = result["portfolios"]["10000"]["6"][arm]
        counts.append(f'<tr><th>{names[arm]}</th><td>{info["events"]} / {MIN_EVENTS}</td>'
                      f'<td>{info["distinct_dates"]} / {MIN_DATES}</td>'
                      f'<td>{sim["mean_close_exposure_pct"]:.2f}%</td><td>{sim["idle_sessions"]}</td>'
                      f'<td>{sim["closed"]} / {sim["open"]} / {sim["pending"]}</td></tr>')
    rows, reasons = [], []
    for control, estimates in result["paired"].items():
        flags = ", ".join(result["unresolved"][control]).replace("_", " ")
        reasons.append(f'<p>{names[control]} &middot; {escape(flags or "Retrospective checks passed")}</p>')
        for bp, estimate in estimates.items():
            lo, hi = estimate["ci95_bp"]["10"]
            rows.append(f'<tr><th>{names[control]}</th><td>{bp}</td><td>{estimate["daily_mean_bp"]:+.4f}</td>'
                        f'<td>[{lo:+.4f}, {hi:+.4f}]</td><td>{estimate["exposure_difference_pp"]:+.2f} pp</td></tr>')
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>QuantDesk | Daily pairs</title>
<style>body{{max-width:1040px;margin:4vw auto;padding:0 20px;background:#080b09;color:#efefef;font:16px/1.5 system-ui}}
p{{color:#b9c2ba}}b,a{{color:#4bd880}}strong{{color:#f0c269}}div{{overflow:auto}}
table{{width:100%;border-collapse:collapse;background:#101511;font-variant-numeric:tabular-nums}}
td,th{{border-bottom:1px solid #304035;padding:12px;text-align:left}}</style>
<b>QuantDesk / E01 &middot; {result['sessions']} eligible sessions</b><h1>Do KDE levels improve daily returns?</h1>
<strong>Exploratory only &middot; No promotion</strong><p>Raw price changes with assumed fills and costs.
Historical revisions and cash distributions remain unverified. These observations have already been examined.</p>
<h2>Coverage at 6 bp per side</h2><p>Each simulation starts with $10,000. Open holdings use the last eligible close.</p>
<div><table><tr><th>Levels</th><th>Events</th><th>Event days</th><th>Mean exposure</th><th>Idle days</th>
<th>Closed / open / pending</th></tr>{''.join(counts)}</table></div>
<h2>KDE minus each baseline</h2><p>Positive values favor KDE. The primary comparison uses prior-session levels
at 6 bp per side. Paired 95% intervals use 10,000 draws with a mean block length of 10 sessions.</p>
<div><table><tr><th>Baseline</th><th>bp per side</th><th>Mean bp/day</th><th>95% interval</th>
<th>Exposure gap</th></tr>{''.join(rows)}</table></div>{''.join(reasons)}
<p><a href="report.json">Full results including $100 sizing and monthly sensitivity</a> &middot;
<a href="protocol.json">Protocol and source hashes</a></p></html>"""
