# QuantDesk research roadmap

**Merged baseline** is [v0.8.3 in PR #12](https://github.com/acodingchungus/quantdesk-market-structure/pull/12). Each later version builds on the preceding branch until reviewed.

## v0.8.6 - Compare independent hypotheses

The [Research Lab comparisons](RESEARCH_V086.md) build on [v0.8.5 data checks](RESEARCH_V085.md). Compare Treasury momentum with SPY's own trend, sector highs with six-month returns, and SPY KDE with prior-day levels. Keep the studies independent. Next, obtain full histories with reviewed actions and timestamped quotes, freeze a calibration period and test whether different exposure explains the results before considering any strategy selection rule.

The first research question is whether KDE adds value over ordinary price levels on identical SPY and QQQ dates. Measure cross-asset confirmation separately on synchronized six-symbol history. A reliable run with a negative or inconclusive result still counts as a successful engineering release.

## v0.8.4 — Make the real-data study repeatable

The [local research preview](RESEARCH_V084.md) includes E00 replay integrity checks, the E01 paired level comparison, a six-symbol readiness report and an independent volatility forecast comparison. Keep forecast research disconnected from orders and strategy selection. The next independent strategy candidate is trend continuation, evaluated against the frozen KDE policies and a static mix before testing conditional switching.

1. **Establish the baseline.** Bring the local checkout up to merged main without discarding local work. Use a feature branch in the existing folder. Install the declared dependencies, run the full suite (162 tests reported for v0.8.3) and reproduce the synthetic demo, audit and study.
2. **Explain failures before scoring returns.** Show each symbol's provider, feed, price basis, date range, row count, gaps and file hash. Report the shared range and the first mismatched dates. Require identical date sequences in both the audit and the study.
3. **Prepare a separate research dataset.** Preserve the original CSVs. Verify source records or fetch fresh raw daily bars for SPY, QQQ, NVDA, SMH, XLK and IWM over one explicit window of completed NYSE sessions. Target the full available common history with a minimum of 250 aligned sessions. Record source evidence and hashes in a local manifest. Reject unknown or adjusted prices, missing sessions and silent fills. Never shorten the window silently to get a pass.
4. **Provide one local entry point.** Run the readiness check and, on success, the existing study with $100 simulated cash. Open the HTML report or show the specific blockers. Keep synthetic mode separate. Updates run in the same folder without release ZIPs. Keep credentials, manifests, market data, journals and reports out of Git.

**Acceptance tests**

- [x] The check rejects short history, mismatched endpoints even with 250 shared dates, internal gaps, unknown source, adjusted prices and changed files. A failed check cannot launch a study or display a stale success.
- [x] An observed entry stays in the ledger when the data ends before its exit. Check fixed-intent prefixes, future price mutations, holiday gaps, payment after sale, splits, revision cutoffs and fold boundaries.
- [x] Run the paired daily comparison independently of peer coverage. Verify matched days, cost units, sample limits, exposure diagnostics, resampling and reproducibility on synthetic data.
- [ ] Six verified series pass the default audit and the study on the same dates. Two independent runs with identical inputs and code produce the same run ID, decisions and equity ledgers in separate output folders.
- [ ] The existing tests and new regressions pass. Local review covers both a blocked run and a successful report. If provider access is missing, record the blocker and leave real-data readiness open.

## v0.8.5 - Historical data checks

The [v0.8.5 data workflow](RESEARCH_V085.md) adds a bounded exchange schedule, reconciliation of raw SIP archives against daily prices, historical action evidence and quote samples. First verify the provider workflow with actual data. Keep incomplete or revised records separate from information observable at a decision. Establish distribution coverage and validate quote conditions before any claim about performance.

## Following research - Compare the frozen policies and start forward observation

- Show KDE alone and KDE with confirmation side by side in Research Lab. Hold dates, starting cash, sizing and cost assumptions constant. Report net return, drawdown, completed trades, time invested and skips by reason. Separate missing peer data from rejected signals. Include a higher-cost sensitivity run.
- Label previously examined history as retrospective. A sparse sample stays inconclusive. Record the policy versions, evaluation window, metrics and review date before observing new sessions.
- After each completed session, save both decisions, including no-trade reasons, input hashes and timestamps before the next eligible open. Append outcomes separately after they mature. Flag missed runs and data revisions. Never recreate missed decisions as prospective evidence.

**Exit test** — Replaying a saved snapshot reproduces its decisions. Changing later bars cannot alter earlier decisions. A restart cannot duplicate a record. New observations remain separate from historical simulations.

## v0.9 — Alpaca paper execution only

Keep the research engine order-free. Build a separate, disabled-by-default paper adapter. Start with a simulated broker and failure tests before connecting a paper account.

- Require a verified paper account, fresh inputs and an eligible session. Restrict orders to long-only SPY/QQQ, available cash, at most two positions and the frozen 10% initial-cash allocation per position. Enforce a configured loss limit and an emergency stop.
- Persist intent before submission. Use a stable client order ID. Reconcile open orders, fills, positions and cash before resuming after interruption. Pause on ambiguous broker state.
- Test crashes before and after submission, timeouts, duplicate events, partial fills, rejections, disconnects and stale feeds. Confirm zero duplicate submissions and reconcile the local ledger to the paper account.

**Activation gate** — Require the real-data replay checks, working forward log, passing failure tests and explicit approval for a supervised paper run. Compare intended and observed paper fills. Keep unattended operation off until the host and recovery behavior prove reliable. Live capital requires a separate decision.

## Release workflow

Develop and test locally. Publish each version on a fresh branch with its own pull request, test results, known limitations and an exact commit link. Add fixes as new commits and preserve prior versions. The maintainer chooses when to merge into main. See the [version history and restore instructions](VERSIONS.md).

## Shipped work and deferred research

- **v0.1–v0.4** — KDE/ATR zones, causal daily and intraday replay, session audits, first-touch studies, local dashboard and SQLite journal.
- **v0.5–v0.6.x** — Trade-print volume profile, read-only market monitoring, historical archives and workstation redesigns.
- **v0.7.x** — Daily event studies, baseline comparisons, multi-asset backfill and replay performance improvements.
- **v0.8.0–v0.8.3** — Synchronized cross-market comparisons, adaptive watchlists, causal confirmation factors and [reproducible daily research](https://github.com/acodingchungus/quantdesk-market-structure/blob/df3c8ee3314ede640d99c0643f73ee3f1b2e771e/README_V083_RESEARCH_FOUNDATION.md).

Revisit intraday matched controls, trade corrections, corporate actions, licensed VIX/futures and macro data, options quotes and ML after the daily workflow is measurable. Paper execution alone establishes no trading edge.
