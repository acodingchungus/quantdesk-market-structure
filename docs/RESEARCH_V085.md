# QuantDesk v0.8.5 — Historical data checks

This release builds on the [v0.8.4 research workflow](RESEARCH_V084.md). The research launcher runs offline by default. It writes a fresh report and audit under `outputs/v085` and leaves prior runs alone. The dashboard, local journal and order-free research boundary remain unchanged.

## Run the checks

```powershell
.\start_research.bat --levels
.\start_research.bat
```

The first checks SPY and QQQ. The second adds four confirmation symbols. A blocked study returns 2, opens its own review and does not produce new performance estimates. The two-target workflow can still check replay consistency on local files. The daily studies require matching raw bars from a source snapshot. A matching checksum establishes file integrity only.

### Exchange dates

Use the installed exchange-calendars XNYS schedule when available. The bundled schedule covers January 2016 through December 2027 and rejects requests beyond those bounds. Both the study audit and the simulator use the same calendar. CI compares all sessions and closing timestamps against the installed package. The older 2024–2026 inventory fixture remains test-only. Update the bundle for any new unscheduled closure before using the affected dates. Future dates reflect the published schedule.

Historical minute requests skip exchange holidays. Early closes end at 1 pm New York time, with 210 expected bars. Full sessions have 390. The older weekday inventory field names remain for compatibility and now count exchange sessions. An early close does not qualify for the last-half-hour quote study.

### Daily price reconciliation

For each SPY or QQQ raw SIP minute partition in the selected data directory, recheck the file hash, symbol, feed, session, adjustment, timestamps, OHLC ranges and volume. Require every one-minute end time from 9:31 am through the exchange close. Files with errors appear separately. Coverage only describes the stored window.

For comparable dates, compute 10,000 × (last regular-minute close / daily close − 1). Flag absolute gaps above 30 bp. Also compare five sessions immediately before each candidate boundary with five starting at the boundary. Require ten consecutive observations and a median change of at least five bp and at least four times the pooled median absolute residual about the two medians. Within four sessions of competing boundaries, prefer smaller absolute residual sums. This is a retrospective diagnostic that uses later dates. It cannot be a strategy input. Differences may reflect auction conventions, distributions or provider revisions. A flag blocks scoring. Never automatically reprice the original observations.

## Optional provider evidence

The following commands explicitly request historical Alpaca data using the existing local credentials. Each download requires a fresh destination. The SIP feed requires access from the provider. Both examples are illustrative past dates. Use a different directory for every new vintage.

```powershell
.\start_research.bat --levels --download 2016-01-04 2026-12-11 --with-actions --feed sip --data-dir data/levels_085
.\start_research.bat --levels --data-dir data/levels_085
.\start_research.bat --quotes 2026-09-30 --data-dir data/quotes_085_20260930
.\start_research.bat --verify-quotes --data-dir data/quotes_085_20260930
```

**Corporate actions.** The first command stores raw daily prices and a separate provider_actions.json with the provider response groups, request window, retrieval time and price digests. The snapshot manifest pins the event file and is published last. A missing or altered event file, duplicate, missing target distributions, unsupported event type or disagreement with a supplied action ledger blocks the study. Process-date queries cannot prove complete ex-date coverage. Provider ingestion may lag. No historical receipt time is inferred. Without an independently timestamped actions.json the daily comparison remains a price-only sensitivity study. It does not credit these distributions or estimate total returns. A split still requires a reviewed point-in-time level reconstruction.

**Quote samples.** The two SIP windows cover 15:30:00–15:30:05 and 15:59:30–16:00:00 Eastern. The entry proxy uses the first eligible quote strictly after a modeled 200 ms data delay and 50 ms decision delay. The exit uses the first eligible quote strictly after 15:59:30. Both windows exclude their end. Equal-time groups, locked or crossed markets and nonpositive prices or sizes are excluded. Invalid chronology blocks the sample. The buy proxy adds one bp of midpoint to ask, and the sell proxy subtracts one bp of midpoint from bid. The spread is already in the quotes. A missed exit stays missing. A terminal summary requires both symbols and the offline verifier checks the files and recomputes both summaries. The verifier returns 2 for an incomplete pair.

These windows do not establish complete bid/ask coverage, quote-condition eligibility, actual latency, executable size or fills. Neither the price study nor the live monitor consumes these samples. The next research step is to reconcile timestamped distributions and collect more sessions before evaluating additional strategies.

## References

- NYSE schedules for [2017](https://ir.theice.com/press/news-details/2016/NYSE-Group-Announces-2017-Holiday-and-Early-Closings-Calendar/default.aspx), [2018–2020](https://ir.theice.com/press/news-details/2017/NYSE-Group-Announces-2018-2019-and-2020-Holiday-and-Early-Closings-Calendar/default.aspx), [2019–2021](https://ir.theice.com/press/news-details/2018/NYSE-Group-Announces-2019-2020-and-2021-Holiday-and-Early-Closings-Calendar/default.aspx), [2022–2024](https://ir.theice.com/press/news-details/2021/NYSE-Group-Announces-2022-2023-and-2024-Holiday-and-Early-Closings-Calendar/default.aspx), [2024–2026](https://ir.theice.com/press/news-details/2023/NYSE-Group-Announces-2024-2025-and-2026-Holiday-and-Early-Closings-Calendar/default.aspx) and [2026–2028](https://ir.theice.com/press/news-details/2025/NYSE-Group-Announces-2026-2027-and-2028-Holiday-and-Early-Closings-Calendar/).
- [Bush closure](https://ir.theice.com/press/news-details/2018/New-York-Stock-Exchange-to-Honor-President-George-H-W-Bush/default.aspx) and [Carter closure](https://ir.theice.com/press/news-details/2024/The-New-York-Stock-Exchange-Will-Close-Markets-on-January-9-to-Honor-the-Passing-of-Former-President-Jimmy-Carter-on-National-Day-of-Mourning/default.aspx).
- Alpaca [corporate actions](https://docs.alpaca.markets/us/reference/corporateactions-1) and [single-symbol historical quotes](https://docs.alpaca.markets/us/reference/stockquotesingle-1).
