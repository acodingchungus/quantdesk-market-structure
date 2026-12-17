# QuantDesk 0.8.4 · Local research preview

## Use the preview

Double-click `start_research.bat` in the existing project. It checks local files, opens a fresh report and leaves the original CSVs alone. The default action makes no provider request. A blocked study returns exit code 2. The two-ETF forecast diagnostic is independent of the six-symbol strategy simulation. Every run writes to a separate folder under `outputs/v084`.

Use the project virtual environment from the repository root. The study needs the merged [v0.8.3 engine](https://github.com/acodingchungus/quantdesk-market-structure/pull/12) and its requirements, including exchange-calendars. The offline inventory is limited to 2024–2026 if that package is missing. Preserve local edits when updating the checkout.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests_market_structure -p "test_v084.py" -v
.\.venv\Scripts\python.exe -m market_structure_lab.readiness_v084
.\.venv\Scripts\python.exe -m market_structure_lab.volatility_v084
```

### Optional historical download

With the merged engine, requirements, feed access and existing credential setup, this explicit command requests only historical daily bars from Alpaca. It never sends an order. Use a new directory under ignored `data/` for each snapshot. A partial download lacks a completed manifest and cannot pass. Reuse the directory without the download option on subsequent runs.

```powershell
.\start_research.bat --download 2025-12-05 2026-12-11 --feed sip --data-dir data/snapshot_20261211
.\start_research.bat --data-dir data/snapshot_20261211
```

The example covers 256 exchange dates. XLK began trading at its post-split price on the first one. With a 180-session KDE warmup this leaves only 76 sessions before any further eligibility checks. Treat this as an engineering check. Longer research needs an audited corporate-action history, separate signal and fill prices, and consistent treatment of splits and distributions.

Each snapshot pins the requested dates, feed and six CSV digests. The check compares those to individual provider records, counts, digests, raw basis and the full calendar. It blocks mismatched endpoints, current days, missing sessions, known split crossings and moves over 25% for review. The two hard-coded split dates and jump screen are incomplete. Hashes catch accidental file changes, they cannot authenticate a provider. The original v0.8.3 CLI still uses its own checks. Use the new launcher for the stricter checks.

## What the math measures

**Question.** Can a model that allows sudden changes predict the next day's variance more accurately than exponentially weighted variance? This says nothing directly about the direction of returns.

**Pilot.** Use daily log returns in percentage points. Predict before observing the target return. The baseline is an exponentially weighted moving average (EWMA) of squared returns with decay 0.94 and initial variance 1. The challenger implements a variance-only version of [Adams and MacKay's Bayesian online changepoint detection](https://www.cs.princeton.edu/~rpa/pubs/adams2007changepoint.pdf). A constant break probability of 1/60 is an assumption. It does not impose a new regime every 60 days.

For each possible segment length n, assume zero-mean Gaussian daily returns conditional on variance. With an inverse-gamma prior of shape 3 and scale 2, posterior shape is a = 3 + n/2 and scale is b = 2 + sum(r²)/2. The predictive distribution is Student-t with 2a degrees of freedom and scale squared b/a. The variance forecast averages b/(a−1) over all possible run lengths, including a fresh segment. Update the weights with each predictive likelihood only after forecasting. Computation is quadratic in history length and linear in working memory. The current limit is 5,000 returns.

**Scoring.** Discard 60 warmup returns. For variance v and realized return r use QLIKE loss log(v) + r²/v up to common terms. Compare Bayesian loss minus EWMA loss on identical dates. Squared daily returns are noisy variance proxies. See [Patton on forecast comparisons](https://scholars.duke.edu/publication/792433). Approximate 95% intervals use a [Newey–West](https://www.nber.org/papers/t0055) variance estimate with five Bartlett-weighted lags. These are individual exploratory intervals. They do not control for model selection or multiple assets. The sensitivity check omits one calendar month of scores at a time without changing the original forecast sequence. Partial months count. This is an influence check, not another holdout.

## Multiple strategies · proposed experiment

1. **Keep separate hypotheses.** Freeze the existing KDE reaction and cross-confirmed variants. They share an entry engine, so treat them as related. Add an independent trend baseline in shadow mode. A candidate rule uses the sign of a trailing 126-session total return at the close, with next-open changes and a cash alternative. Fix the lookback before scoring. [Time-series momentum evidence](https://www.aqr.com/insights/research/journal-article/time-series-momentum) covers diversified futures and forwards. Applicability to two ETFs remains an open question.
2. **Separate risk from direction.** A volatility break can widen uncertainty without implying reversal or continuation. Compare a frozen risk reduction rule with fixed sizing separately from the entry rules. [Moreira and Muir](https://www.nber.org/papers/w22208) motivate the question. [Cederburg et al.](https://www.sciencedirect.com/science/article/abs/pii/S0304405X2030132X) report weaker results for implementable out-of-sample versions. Keep the pilot disconnected from positions.
3. **Test whether switching earns its complexity.** Compare each standalone policy, cash, a static equal-risk-budget mix and a state-dependent mix at identical risk limits and costs. Use filtered probabilities conditioned on the past only. Never use smoothed full-sample state labels in a historical decision. [Ang and Bekaert](https://www.nber.org/papers/w10080) discuss the scope and limits of regime-based allocation.
4. **Avoid double counting.** Mark all sleeves to one cash ledger. Net orders for the same symbol and cap aggregate correlated exposure. If the universe grows, compare a [shrunken covariance estimate](https://ledoit.net/honey.pdf) with a diagonal risk baseline. With two highly related targets, do not count the two ETF tests as independent replications.
5. **Require new evidence.** Record every trial including rejected designs. Freeze the policies, costs, evaluation dates, primary metric, minimum economically useful improvement and risk limits in advance. Purge labels that cross training boundaries. Compare paired daily net portfolio returns including cash days. Resample contiguous dates jointly across sleeves and symbols. If testing many candidates against one benchmark, use [Hansen's superior predictive ability test](https://doi.org/10.1198/073500105000000063). A short or ambiguous comparison stays inconclusive. Preserve a prospective log even if the chosen action is cash.

No strategy switching, sizing changes or broker execution are enabled in this preview.

## Data references

- [NYSE 2024–2026 full closures and early closes](https://ir.theice.com/press/news-details/2023/NYSE-Group-Announces-2024-2025-and-2026-Holiday-and-Early-Closings-Calendar/default.aspx) and [January 9, 2025 special closure](https://ir.theice.com/press/news-details/2024/The-New-York-Stock-Exchange-Will-Close-Markets-on-January-9-to-Honor-the-Passing-of-Former-President-Jimmy-Carter-on-National-Day-of-Mourning/default.aspx). Early closes count as sessions.
- [Alpaca daily bars](https://docs.alpaca.markets/us/reference/stockbarsingle-1), [State Street XLK split](https://www.ssga.com/library-content/products/fund-docs/etfs/us/information-schedules/ap-notice/notice-to-aps-stock-splits-11-21-25.pdf) and [NVIDIA split](https://investor.nvidia.com/news/press-release-details/2024/NVIDIA-Announces-Financial-Results-for-First-Quarter-Fiscal-2025/).
