# QuantDesk v0.8.6 | Strategy comparisons

Start `start_workstation.bat`, open **Research Lab** and pick a study. Local history is the default. A blocked study shows inventory and the checks that failed. **Try synthetic demo** uses a fixed seed and reads no market files. It demonstrates the calculations only. Each study has its own sample and controls. Compare rows within one study.

## What changes the decision?

| Study | First portfolio | Matched comparison | Reference |
|---|---|---|---|
| QDS07 | Hold SPY when IEF beats BIL over 12 months, otherwise cash | Substitute SPY for IEF in the same test | Hold SPY |
| QDS08 | Equal weights in the three sectors closest to their own 252-session closing high | Top three by 126-session total return | Equal weights in all nine |
| KDE-SPY | Long SPY after a qualifying KDE rejection | Same event logic on prior-day levels | Hold SPY |

QDS07 needs 13 consecutive completed month-ends. The rule compares compounded gross total return factors with strict inequality. Equality means cash. BIL sets the hurdle only. The four joint state counts distinguish agreement from the two directions of disagreement. Consecutive disagreements in one direction count as one episode.

QDS08 requires XLB, XLE, XLF, XLI, XLK, XLP, XLU, XLV and XLY on every date. Divide today's split-consistent close by the maximum of 252 closes including today. Rank descending and break ties alphabetically. Log tied names. Overlap counts compare portfolio membership regardless of rank. A shared name represents one third of each target. Both monthly studies use the final exchange session of each month. The final target stays pending if there is no subsequent bar. Pending rows are excluded from overlap, disagreement and switch counts.

KDE-SPY uses the v0.8.3 daily scanner and cooldown. It enters at the following open and exits at the close of the third holding session. The initial row establishes a shared valuation date. Later rows represent signals from either rule. Empty entries leave scheduled exits intact. This standalone comparison permits up to full allocation, unlike the earlier two-symbol sizing study. The original experiments remain available.

## Interpreting the numbers

All portfolios start in cash. Use the first eligible next-session raw open as a simulation proxy. This does not reconstruct the 09:35 quote, auction or achievable fill. Sell reductions first, reuse proceeds immediately, then scale purchases to available cash including costs. Round purchases down to six share decimals. Skip changes under $1 except for full exits. Charge 3, 6 or 12 basis points on each side. Carry idle cash at zero. No margin, shorts, taxes, settlement restrictions, execution routing or forced liquidation at the end. The $100 scenario measures sensitivity to size and rounding. Actual account rules can differ.

The main statistic is the first portfolio's average daily net return minus the second's on identical dates, in basis points. Include idle sessions. Resample paired differences using 10,000 circular stationary bootstrap draws. Monthly studies resample calendar months with mean block length three and sensitivity lengths two and six. Sum daily differences and session counts before dividing, including partial months. KDE uses daily blocks of ten with five and twenty as checks. Hide intervals with fewer than twice the expected block length in units. Bounds are descriptive 2.5th and 97.5th percentiles. Inspect year, January, post-2021 and omitted-year estimates for concentration.

Drawdown uses closing portfolio values. Exposure is the average closing invested fraction. Beta uses the third portfolio's daily returns. Turnover is total absolute simulated notional divided by mean portfolio value. Rebalancing costs, cash claims and held positions can produce differences even when targets match.

## Repeatable local runs

Use a fresh output directory for each batch. Choose `bond`, `sector` or `kde`. Each successful run writes six JSON files covering both capital levels and all three costs, including target scores, positions, claims, fills and skipped changes. The run digest covers the results, model files and input evidence. A blocked local study returns exit code 2 and writes `blocked.json`.

```powershell
.\.venv\Scripts\python.exe -B -m market_structure_lab.strategy_lab_v086 bond --demo --out outputs/v086-demo-bond
.\.venv\Scripts\python.exe -B -m market_structure_lab.strategy_lab_v086 sector --out outputs/v086-local-sector
```

Only explicit collection contacts Alpaca using existing local credentials and historical SIP access. The workstation never collects data for these studies. For example, to request the three QDS07 histories in a fresh folder, run

```powershell
.\.venv\Scripts\python.exe -B -m market_structure_lab.strategy_lab_v086 bond --collect 2021-01-04 2025-12-31
```

Collection creates `data/lab_v086/<trial>/` and refuses to overwrite it. Use `--root` for a separate batch vintage. Each raw CSV needs its source sidecar and matching snapshot hash. All sessions in the declared range must match the exchange calendar. Supplied legacy files count toward inventory only. The [v0.8.5](RESEARCH_V085.md) SPY archive comparison can block conflicting prices.

Review all actions against independent timestamped evidence before saving a separate `actions.json` from `actions.template.json`. Preserve the snapshot hashes, cite the source in `source`, supply the complete `events` list and set `reviewed` to true only after verification. Each event needs a unique `action_id`, `symbol`, `ex_date`, `kind`, positive `value`, and timezone-aware `published_at` and `received_at` before midnight New York time on the ex-date. A dividend needs a `pay_date` and cash per share. A split uses new shares per old share. Ambiguous same-day combinations or late evidence block the study. Histories of at least 252 sessions require distribution evidence for each ETF. This minimum check cannot establish completeness. Never invent timestamps.

The [State Street notice](https://www.ssga.com/library-content/products/fund-docs/etfs/us/information-schedules/select-sector-spdr-fund-share-splits-faq.pdf) documents five 2-for-1 splits effective December 5, 2025. Crossing that boundary requires matching events for XLB, XLE, XLK, XLU and XLY. Split factors apply going forward. Dividends enter total returns on the ex-date and stay out of the high calculation. Portfolio accounting uses raw prices, adjusts shares and books dividend receivables before trading. They become spendable after the first session close on or after payment, including after sale.

## Evidence boundary

[Cross-asset signals and time series momentum](https://doi.org/10.1016/j.jfineco.2019.02.011) studied multiple countries. [The 52-Week High and Momentum Investing](https://www.bauer.uh.edu/tgeorge/papers/gh4-paper.pdf) studied stocks. These US ETF adaptations need their own evidence. No synthetic result or retrospective return establishes an edge.

Before forward evaluation, freeze the calibration period, exposure-matched benchmark, quote collection and action sources. Track at least 36 subsequent monthly decisions and eight QDS07 switches as research milestones. No forward clock has started. The dashboard cannot promote a model or submit orders. Customer links, opening dislocations, futures carry and meeting effects remain separate proposals pending suitable evidence.
