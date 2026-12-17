"""Static, self-contained review for the local launcher."""
from html import escape
from .volatility_v084 import run


def render(report, folder):
    levels = report.get("experiment") == "E01"
    universe = "SPY and QQQ" if levels else "all six symbols"
    study = "Daily level comparison" if levels else "Cross-market confirmation"
    labels = {
        "missing_snapshot_manifest": f"A snapshot with matching file hashes is required for {universe}.",
        "insufficient_overlap": "At least 250 shared dates are required.",
        "symbol_checks_failed": "Resolve the file issues in the table below.",
        "install_exchange_calendars_for_study": "Install exchange-calendars for study verification.",
        "update_local_checkout_to_v083": "Update this checkout to the merged v0.8.3 source.",
        "invalid_action_ledger": "Check distribution dates, sources, duplicate events and target file hashes.",
        "review_daily_basis": "Review differences between raw SIP minute closes and daily prices before scoring.",
        "provider_actions_need_review": "Review unsupported events or missing distribution coverage.",
        "invalid_provider_actions": "Check provider event dates, amounts, duplicate IDs and file hashes.",
        "action_ledger_conflict": "The supplied dividend ledger disagrees with the historical provider records.",
        "split_signal_rebase_required": "The level scanner requires a split-free window until prior levels can be rebased.",
    }
    guidance = ""
    if levels:
        guidance = (f'<p>The warmup and cooldown allow at most {report["maximum_candidates_per_arm"]} '
                    'candidates per strategy. Each needs 100 events on at least 30 distinct dates. '
                    'A smaller sample stays inconclusive.</p>')
    diagnostic = ""
    if "diagnostic_error" in report:
        diagnostic = f'<p>Replay check unavailable. {escape(report["diagnostic_error"])}</p>'
    if "diagnostic" in report:
        test = report["diagnostic"]
        names = {"kde_long_only": "KDE", "prior_day": "Prior session", "trailing_20": "Trailing 20"}
        sample = "".join(f'<tr><td>{names[arm]}</td><td>{x["events"]}</td><td>{x["distinct_dates"]}</td>'
                         f'<td>{x["events_needed"]}</td></tr>' for arm, x in test["sample"].items())
        diagnostic = f"""<section><h2>Replay consistency</h2>
        <strong>{len(test["mismatches"])} mismatches across {test["cutoffs"]} cutoffs</strong>
        <p>Using the same KDE signals, the check compares each truncated history to the full replay through
        that date. It checks cash, shares, equity, fills, pending entries and closed trades.
        The final replay had {test["closed"]} closed, {test["open"]} open and {test["pending"]} pending.</p>
        <div><table><tr><th>Level source</th><th>Signals</th><th>Distinct dates</th><th>Signals short of 100</th></tr>
        {sample}</table></div><p>These are diagnostic counts on unverified files. No returns are scored.</p></section>"""
    blockers = "".join(f"<li>{escape(labels[k])}</li>" for k in report["blockers"])
    archive = ""
    for sym, detail in report.get("sip_archive", {}).items():
        if not detail["sessions"] and not detail["errors"]:
            continue
        shifts = "".join(f'<li>Near {s["session"]} the median gap moved from {s["before_bp"]:+.2f} '
                         f'to {s["after_bp"]:+.2f} bp.</li>' for s in detail["basis_review"])
        archive += (f'<h3>{escape(sym)} &middot; {detail["minutes"]:,} verified minutes</h3>'
                    f'<p>{detail["compared"]} comparable sessions &middot; {len(detail["errors"])} failed files '
                    f'&middot; {len(detail["missing_inside_range"])} gaps within coverage</p><ul>{shifts}</ul>')
    if archive:
        archive = ('<section><h2>Daily price reconciliation</h2><p>Raw SIP last-minute close relative to '
                   'the daily file. A persistent shift can reflect adjustments or pricing conventions. '
                   'Each side uses five completed sessions. Prices are unchanged.</p>' + archive + '</section>')
    provider = report.get("provider_action_review")
    if provider:
        archive += (f'<section><h2>Corporate actions</h2><p>{len(provider["cash_dividends"])} historical '
                    'cash distributions. Download time cannot establish original availability. '
                    'Only a separate timestamped ledger credits the replay.</p></section>')
    status = "Inputs ready" if report["ready"] else "Study blocked"
    rows = []
    for sym, item in report["symbols"].items():
        period = " – ".join(item.get(k, "?") for k in ("start", "end"))
        source = " / ".join(str(item.get(k) or "?") for k in ("provider", "feed", "basis"))
        details = ", ".join(item["errors"]).replace("_", " ") or "Passed"
        cells = [sym, str(item.get("rows", 0)), period, source, details]
        rows.append("<tr>" + "".join(f"<td>{escape(v)}</td>" for v in cells) + "</tr>")
    try:
        pilot = run(folder)["symbols"]
        lines = []
        sensitivity = []
        for sym, obs in pilot.items():
            if obs["sha256"] != report["symbols"][sym].get("sha256"):
                raise ValueError("File changed since inventory. Run the review again.")
            low, high = obs["hac_95"]
            check = obs["leave_one_month_out"]
            sensitivity.append(f'<li>{sym} · {obs["start"]} – {obs["end"]}. '
                               f'Bayesian loss was lower in {check["negative_months"]} of '
                               f'{check["months"]} months. Omitting one month of scores at a time '
                               f'gave mean differences from {check["lowest_delta"]:+.4f} to '
                               f'{check["highest_delta"]:+.4f}. The highest came from omitting '
                               f'{check["month_omitted_at_highest"]}.</li>')
            verdict = "Inconclusive" if low <= 0 <= high else ("Bayesian lower" if high < 0 else "EWMA lower")
            lines.append(f'<tr><td>{sym}</td><td>{obs["evaluated_sessions"]}</td>'
                         f'<td>{obs["mean_qlike_delta"]:+.4f}</td><td>[{low:+.4f}, {high:+.4f}]</td>'
                         f'<td>{verdict}</td></tr>')
        results = f"""<div><table><thead><tr><th>ETF</th><th>Forecasts</th><th>Loss difference</th>
        <th>Approx. 95% interval</th><th>Reading</th></tr></thead><tbody>{''.join(lines)}</tbody></table></div>
        <ul>{''.join(sensitivity)}</ul>"""
    except (OSError, ValueError, KeyError, TypeError, OverflowError, IndexError) as exc:
        results = f"<p>Diagnostic unavailable. {escape(str(exc))}</p>"
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>QuantDesk | Research review</title>
<style>
*{{box-sizing:border-box}}body{{background:#080b09;color:#e5ebe6;font:16px/1.55 system-ui;margin:0}}
main{{margin:auto;max-width:1100px;padding:4vw}}header{{letter-spacing:.16em;color:#4bd880;font-weight:700}}
h1,h2{{line-height:1.2}}h1{{font-size:clamp(28px,4vw,46px);margin-bottom:8px}}
p,li{{color:#b7c5d7;max-width:80ch}}strong{{color:#f5cc7b}}
section{{border-top:1px solid #3e4857;margin-top:32px}}div{{overflow:auto}}
table{{font-size:14px;background:#101511;width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}}
td,th{{padding:12px;text-align:left;border-bottom:1px solid #324052}}td:first-child{{font-weight:700}}
th{{color:#91a5be}}td:nth-child(3){{white-space:nowrap}}a{{color:#79e1c4}}
</style><main><header>QUANTDESK &nbsp; / &nbsp; RESEARCH &nbsp; 0.8.5</header>
<h1>{status}</h1><strong>{study} &nbsp; / &nbsp; {report['shared_dates']} shared dates &nbsp; / &nbsp; {report['minimum']} minimum</strong>
{guidance}
<p>{escape(report['calendar'])} &nbsp; · &nbsp; <a href="audit.json">Full audit</a></p>
<ul>{blockers}</ul><div><table><thead><tr><th>Symbol</th><th>Rows</th><th>Coverage</th>
<th>Source / feed / basis</th><th>Checks</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>
{archive}{diagnostic}
<section><h2>Does detecting change improve volatility forecasts?</h2>
<p>This separate diagnostic compares daily close returns from each ETF after 60 warmup returns.
It uses exploratory data even when the study is blocked. Source and price adjustments may be unverified.</p>
{results}
<p>Negative values favor Bayesian change detection over exponentially weighted variance (EWMA).
The score is a difference in QLIKE forecast loss. An interval spanning zero leaves the comparison unresolved.
Neither a lower loss nor a narrower interval establishes trading profitability.</p></section>
<section><p>Local research only &nbsp; · &nbsp; No orders &nbsp; · &nbsp; No automatic strategy changes</p></section></main></html>"""
