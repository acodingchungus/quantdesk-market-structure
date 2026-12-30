# QuantDesk 0.8.4 · Local research preview

## Use the preview

Double-click `start_research.bat` for the six-symbol study. Use `start_research.bat --levels` for the separate SPY and QQQ comparison. Each checks local files, opens a fresh report and leaves the original CSVs alone. The default action makes no provider request. A blocked study returns exit code 2. Every run writes to a separate folder under `outputs/v084`.

Use the project virtual environment from the repository root. The study needs the merged [v0.8.3 engine](https://github.com/acodingchungus/quantdesk-market-structure/pull/12) and its requirements, including exchange-calendars. The offline inventory is limited to 2024–2026 if that package is missing. Preserve local edits when updating the checkout.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests_market_structure -p "test_v08*.py" -v
.\.venv\Scripts\python.exe -m market_structure_lab.readiness_v084
.\.venv\Scripts\python.exe -m market_structure_lab.readiness_v084 --levels --study
.\.venv\Scripts\python.exe -m market_structure_lab.volatility_v084
```

## E00 — Replay and data integrity

An entry is pending until the next exchange open. At that open the ledger checks cash and position limits, debits the purchase and retains the shares through the scheduled sale. It uses the last observed eligible close even when the file ends before the sale. Every required mark must exist. Missing sessions, conflicting decisions and invalid prices stop replay. Morning buys cannot spend the proceeds of that day's close. When two buys compete for a slot, sort by symbol then decision ID.

**Regression example.** With $1,000 starting cash, a test allocation of 20% and no fees, a $100 purchase buys two shares. At the $104 close cash is $800 and equity is $1,008. Appending a later $106 exit leaves that row untouched. Only the completed trade shows $12 realized profit. The default allocation remains 10%.

Each six-symbol run exports daily equity, executed hypothetical fills, closed trades, pending intents and marked holdings. Each retrospective split starts flat. A label whose exit falls on or after the first day of the next split is unavailable to the earlier split. The full-history ledger runs continuously. The legacy exit-month intervals still describe individual closed trades only. Use [the v0.8.3 snapshot](https://github.com/acodingchungus/quantdesk-market-structure/tree/df3c8ee3314ede640d99c0643f73ee3f1b2e771e) to reproduce the prior completed-only convention.

When an E01 study is blocked, the launcher can still check accounting on 181–1,200 aligned target rows. It freezes the KDE intents, replays every post-warmup cutoff, and checks pending IDs, shares, cash, receivables, marked equity, fills and closed outcomes against the full run. The report exposes counts and disagreement dates without scoring returns. This quadratic check uses the bounded calendar if necessary and omits optional actions. Separate tests cover action timing, signal prefix consistency and mutations to future bars.

**Data limits.** The snapshot records retrieval time. A snapshot digest cannot establish when a historical correction first became observable. The vintage helper requires explicit publication and receipt times, uses the later timestamp and rejects ambiguous ties. It cannot recover missing versions from a final CSV. The legacy manifest generator now pins the CSV digests as well. Neither path provides a signed prospective start.

## E01 — Do KDE levels improve daily portfolio returns?

The paired comparison uses only SPY and QQQ. Both must have matching audited, raw sessions. The separate confirmation study still requires six symbols. Both studies need at least 250 sessions for engineering checks. With 256 sessions, the 180-session warmup and three-session cooldown allow at most 38 bullish signals per arm across the two ETFs. A minimum of 377 sessions is necessary even at maximum signal density. Collect substantially more history to measure actual event counts.

1. **Freeze the comparison.** The launcher writes `protocol.json` before scoring. It includes input and code hashes, the reference commit, settings, costs, thresholds, seed and calendar. This is a retrospective protocol. It does not convert previously examined prices into an untouched holdout.
2. **Vary only the level source.** Compare KDE with the previous session's high and low (primary) and the trailing 20 sessions' extremes (secondary), ending at t−1. The same ATR radius, rejection test, stable nearest-level rule and cooldown apply. A bearish choice starts cooldown even though the portfolio cannot short. The next-session open and signal-plus-three close are daily fill proxies.
3. **Pair all eligible days.** Use a $10,000 fractional account for the primary comparison and a separate $100 feasibility account. At 3, 6 and 12 basis points per side the two-basis-point full spread contributes one basis point per side. The remainder is slippage. These costs supersede the older event scanner's round-trip proxy. Record positions, six-decimal share rounding, skipped orders, idle days and mean close exposure for each arm.
4. **Measure uncertainty.** Subtract each baseline's daily net portfolio return from KDE on identical dates, including valid cash days. Resample all differences together in 10,000 circular stationary bootstrap draws. Restart at a random date with probability 1/L, otherwise advance one session. Report percentile intervals for L = 5, 10 and 20. Calendar-month contributions are sums of daily differences in basis points. Month omissions drop scores without retraining.
5. **Interpret conservatively.** The primary estimate uses 6 bp per side and L = 10. Require a positive 95% lower bound, a nonnegative mean at 12 bp, positive leave-one-month-out means and at least 100 candidates on 30 distinct dates in each compared arm. An absolute mean exposure gap above five percentage points requires an exposure-matched study. All outputs remain exploratory. No automatic promotion or orders are possible.

### Optional corporate actions

The raw replay supports explicit dividends and splits. Only previous holders receive entitlements. A dividend becomes a receivable on its ex-date and cash at the first session close on or after payment, even after sale. Before the split-session open the ratio changes existing shares and leaves their basis intact. Fractional cash-in-lieu, ambiguous same-day actions and information received after the start of the ex-date require review. Adjusted fills are rejected.

To supply E01 dividends, place a local `actions.json` in the snapshot directory. Use a declared `source`, `hashes` keyed by SPY and QQQ from the snapshot, and an `events` array. Each event needs a unique `action_id`, `symbol`, `kind` of `dividend`, plain `ex_date` and `pay_date`, positive `value` per share, and timezone-aware `published_at` and `received_at`. The ledger and digest are recorded in the protocol. The level study blocks a declared split until earlier signal prices can be rebased point in time. With no supplied ledger, the study measures raw price changes only. No completeness claim applies to either case.

### Optional historical download

With the merged engine, requirements, feed access and existing credential setup, this explicit command requests only historical daily bars from Alpaca. It never sends an order. Use a new directory under ignored `data/` for each snapshot. A partial download lacks a completed manifest and cannot pass. Reuse the directory without the download option on subsequent runs.

```powershell
.\start_research.bat --download 2025-12-05 2026-12-11 --feed sip --data-dir data/snapshot_20261211
.\start_research.bat --data-dir data/snapshot_20261211
.\start_research.bat --levels --download 2017-01-03 2026-12-11 --feed sip --data-dir data/levels_20261211
```

The six-symbol example covers 256 exchange dates. XLK began trading at its post-split price on the first one. The two-target example uses separate, non-overlapping requests of at most 901 calendar dates each. Availability depends on the provider, feed and entitlements.

Each snapshot pins the requested dates, feed and requested CSV digests. The check compares those to individual provider records, counts, digests, raw basis and the full calendar. It blocks mismatched endpoints, current days, missing sessions, known split crossings and moves over 25% for review. The two hard-coded split dates and jump screen are incomplete. Hashes detect accidental file changes but cannot authenticate a provider. The original v0.8.3 CLI still uses its own checks. Use the new launcher for the stricter checks.

## What the math measures

**Question.** Can a model that allows sudden changes predict the next day's variance more accurately than exponentially weighted variance? This says nothing directly about the direction of returns.

**Pilot.** Use daily log returns in percentage points. Predict before observing the target return. The baseline is an exponentially weighted moving average (EWMA) of squared returns with decay 0.94 and initial variance 1. The challenger implements a variance-only version of [Adams and MacKay's Bayesian online changepoint detection](https://www.cs.princeton.edu/~rpa/pubs/adams2007changepoint.pdf). A constant break probability of 1/60 is an assumption. It does not impose a new regime every 60 days.

For each possible segment length n, assume zero-mean Gaussian daily returns conditional on variance. With an inverse-gamma prior of shape 3 and scale 2, posterior shape is a = 3 + n/2 and scale is b = 2 + sum(r²)/2. The predictive distribution is Student-t with 2a degrees of freedom and scale squared b/a. The variance forecast averages b/(a−1) over all possible run lengths, including a fresh segment. Update the weights with each predictive likelihood only after forecasting. Computation is quadratic in history length and linear in working memory. The current limit is 5,000 returns.

**Scoring.** Discard 60 warmup returns. For variance v and realized return r use QLIKE loss log(v) + r²/v up to common terms. Compare Bayesian loss minus EWMA loss on identical dates. Squared daily returns are noisy variance proxies. See [Patton on forecast comparisons](https://scholars.duke.edu/publication/792433). Approximate 95% intervals use a [Newey–West](https://www.nber.org/papers/t0055) variance estimate with five Bartlett-weighted lags. These are individual exploratory intervals. They do not control for model selection or multiple assets. The sensitivity check omits one calendar month of scores at a time without changing the original forecast sequence. Partial months count. This is an influence check, not another holdout.

## Multiple strategies · proposed experiment

1. **Keep separate hypotheses.** The existing KDE and cross-confirmed variants share an entry engine. For E02, propose a separate long/flat rule with two equal sleeves at month-end. Use the sign of each ETF's 63-session total return for the primary trial. Keep 126 sessions as a separate secondary trial. Apply next-open changes and zero cash return, then compare cash, always-invested and calibration-only fixed exposure. Require a verified total-return feature series, raw fills, distributions, a recorded calibration window and 36 forward decisions after a prospective freeze. No forward clock has started. [Time-series momentum evidence](https://www.aqr.com/insights/research/journal-article/time-series-momentum) covers diversified futures and forwards. Applicability to two ETFs remains open.
2. **Separate risk from direction.** A volatility break can widen uncertainty without implying reversal or continuation. Compare a frozen risk reduction rule with fixed sizing separately from the entry rules. [Moreira and Muir](https://www.nber.org/papers/w22208) motivate the question. [Cederburg et al.](https://www.sciencedirect.com/science/article/abs/pii/S0304405X2030132X) report weaker results for implementable out-of-sample versions. Keep the pilot disconnected from positions.
3. **Test whether switching earns its complexity.** Compare each standalone policy, cash, a static equal-risk-budget mix and a state-dependent mix at identical risk limits and costs. Use filtered probabilities conditioned on the past only. Never use smoothed full-sample state labels in a historical decision. [Ang and Bekaert](https://www.nber.org/papers/w10080) discuss the scope and limits of regime-based allocation.
4. **Avoid double counting.** Mark all sleeves to one cash ledger. Net orders for the same symbol and cap aggregate correlated exposure. If the universe grows, compare a [shrunken covariance estimate](https://ledoit.net/honey.pdf) with a diagonal risk baseline. With two highly related targets, do not count the two ETF tests as independent replications.
5. **Require new evidence.** Record every trial including rejected designs. Freeze the policies, costs, evaluation dates, primary metric, minimum economically useful improvement and risk limits in advance. Purge labels that cross training boundaries. Compare paired daily net portfolio returns including cash days. Resample contiguous dates jointly across sleeves and symbols. If testing many candidates against one benchmark, use [Hansen's superior predictive ability test](https://doi.org/10.1198/073500105000000063). A short or ambiguous comparison stays inconclusive. Preserve a prospective log even if the chosen action is cash.

No strategy switching, sizing changes or broker execution are enabled in this preview.

## Data references

- [NYSE 2024–2026 full closures and early closes](https://ir.theice.com/press/news-details/2023/NYSE-Group-Announces-2024-2025-and-2026-Holiday-and-Early-Closings-Calendar/default.aspx) and [January 9, 2025 special closure](https://ir.theice.com/press/news-details/2024/The-New-York-Stock-Exchange-Will-Close-Markets-on-January-9-to-Honor-the-Passing-of-Former-President-Jimmy-Carter-on-National-Day-of-Mourning/default.aspx). Early closes count as sessions.
- [Alpaca daily bars](https://docs.alpaca.markets/us/reference/stockbarsingle-1), [State Street XLK split](https://www.ssga.com/library-content/products/fund-docs/etfs/us/information-schedules/ap-notice/notice-to-aps-stock-splits-11-21-25.pdf) and [NVIDIA split](https://investor.nvidia.com/news/press-release-details/2024/NVIDIA-Announces-Financial-Results-for-First-Quarter-Fiscal-2025/).
