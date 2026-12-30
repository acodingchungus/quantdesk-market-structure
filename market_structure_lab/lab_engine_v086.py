"""Causal strategy targets and shared long-only cash accounting for local research."""
import math

import numpy as np
import pandas as pd

from .core import Config
from .lab_data_v086 import SECTORS, UNIVERSE, features
from .session_dates_v084 import calendar
from .strategy_v083 import _level_events

NAMES = {
    "bond": ("Treasury momentum", "SPY momentum", "Hold SPY"),
    "sector": ("52-week high", "126-session return", "Equal nine"),
    "kde": ("KDE rejection", "Prior-day levels", "Hold SPY"),
}


def _rank(values):
    order = sorted(values, key=lambda s: (-values[s], s))
    ties = [s for s in order if list(values.values()).count(values[s]) > 1]
    return order[:3], ties


def decisions(trial, frames, events):
    """Keys are signal indices. Targets are known after the close and eligible next open."""
    if set(frames) != set(UNIVERSE[trial]):
        raise ValueError("Incomplete or unexpected study universe")
    price, tr, factors = features(frames, events)
    dates = price.index
    cal = calendar()
    result = {}
    if trial == "kde":
        bars = frames["SPY"].copy()
        for col in ("open", "high", "low", "close"):
            bars[col] = bars[col].to_numpy() * factors["SPY"]
        scans = [_level_events(bars, "SPY", Config(), mode)
                 for mode in ("kde_long_only", "prior_day")]
        for i in range(Config().lookback, len(dates)):
            day = str(dates[i].date())
            picks = [["SPY"] if scan.get(day, {}).get("direction") == 1 else [] for scan in scans]
            if any(picks) or i == Config().lookback:
                result[i] = dict(targets=picks + [["SPY"]], ties=[])
        return result
    ends = []
    for i, d in enumerate(dates):
        nxt = dates[i+1] if i+1 < len(dates) else cal.next_session(d)
        if d.month == nxt.month:
            continue
        ends.append(i)
        if trial == "bond" and len(ends) >= 13:
            growth = tr.iloc[i] / tr.iloc[ends[-13]]
            excess = growth / growth["BIL"] - 1
            targets = [["SPY"] if excess[s] > 0 else [] for s in ("IEF", "SPY")]
            result[i] = dict(targets=targets + [["SPY"]], ties=[], scores=excess.to_dict())
        if trial == "sector" and i >= 251:
            anchor = price.iloc[i] / price.iloc[i-251:i+1].max()
            momentum = tr.iloc[i] / tr.iloc[i-126] - 1
            a, ta = _rank(anchor.to_dict())
            b, tb = _rank(momentum.to_dict())
            result[i] = dict(targets=[a, b, list(SECTORS)], ties=[ta, tb],
                             scores=[anchor.to_dict(), momentum.to_dict()])
    return result


def replay(trial, arm, frames, events, signals, initial, bp):
    """Raw prices, target deltas, immediate sale proceeds, fractional shares, zero cash yield."""
    symbols = SECTORS if trial == "sector" else ("SPY",)
    opens = np.column_stack([frames[s].open for s in symbols])
    closes = np.column_stack([frames[s].close for s in symbols])
    dates = frames[symbols[0]].date.dt.strftime("%Y-%m-%d").tolist()
    shares = np.zeros(len(symbols))
    cash, fee = float(initial), bp / 10000
    claims, fills, ledger, skips = [], [], [], []
    start = min(signals)
    trade_exit = None

    def fill(j, delta, px, when):
        nonlocal cash
        if not delta:
            return
        amount = delta*px
        # Permit a complete exit of a residual lot below the modeled minimum.
        if abs(amount) < 1 and delta != -shares[j]:
            skips.append(dict(day=day, symbol=symbols[j], reason="minimum_notional"))
            return
        cost = abs(amount)*fee
        shares[j] += delta
        cash -= amount + cost
        if shares[j] < -1e-9 or cash < -1e-8:
            raise AssertionError("Unfunded position")
        fills.append(dict(day=day, clock=when, symbol=symbols[j], shares=float(delta),
                          price=float(px), cost=float(cost), notional=float(abs(amount))))

    for i in range(start, len(dates)):
        day = dates[i]
        for j, s in enumerate(symbols):
            action = events.get(day, {}).get(s)
            if action and shares[j]:
                if action.kind == "split":
                    shares[j] *= action.value
                else:
                    claims.append((action.pay_date, shares[j]*action.value))
        signal = signals.get(i-1)
        if signal and (arm != 2 or trial == "sector" or i == start+1):
            selected = signal["targets"][arm]
            # A missing KDE event means no instruction. Its existing position exits on schedule.
            if trial != "kde" or selected:
                nav = cash + shares @ opens[i] + sum(x for _, x in claims)
                weights = np.array([1/len(selected) if s in selected else 0 for s in symbols])
                delta = nav*weights/opens[i] - shares
                for j in np.flatnonzero(delta < 0):
                    fill(j, delta[j], opens[i, j], "open")
                need = np.maximum(delta, 0) @ opens[i] * (1+fee)
                scale = min(1., max(0., cash)/need) if need else 0.
                for j in np.flatnonzero(delta > 0):
                    qty = math.floor(delta[j]*scale*1e6)/1e6
                    fill(j, qty, opens[i, j], "open")
                if trial == "kde" and arm < 2 and shares[0]:
                    trade_exit = i + Config().forward_bars - 1
        if i == trade_exit:
            fill(0, -shares[0], closes[i, 0], "close")
            trade_exit = None
        cash += sum(v for due, v in claims if due <= day)
        claims = [(due, v) for due, v in claims if due > day]
        market = float(shares @ closes[i])
        accrued = float(sum(v for _, v in claims))
        nav = float(cash + market + accrued)
        if not math.isfinite(nav) or nav <= 0:
            raise ValueError("Invalid portfolio valuation")
        ledger.append(dict(day=day, nav=nav, cash=float(cash), receivable=accrued,
                           exposure=market/nav, holdings={s: float(q) for s,q in zip(symbols,shares) if q}))
    return dict(ledger=ledger, fills=fills, skips=skips, open_exit_pending=trade_exit is not None)


def _paired(dates, diff, monthly):
    """Resample calendar-month sums and counts together, preserving daily weighting."""
    labels = np.array([d[:7] if monthly else d for d in dates])
    unique, keys = np.unique(labels, return_inverse=True)
    totals = np.bincount(keys, weights=diff)
    sizes = np.bincount(keys)
    means = {}
    n = len(unique)
    primary = 3 if monthly else 10
    for length in ((2, 3, 6) if monthly else (5, 10, 20)):
        if n < 2*length:
            continue
        rng = np.random.default_rng(860 + length)
        draws = np.empty(10000)
        clock = np.arange(n)
        for i in range(0, len(draws), 128):
            chunk = draws[i:i+128]
            random_start = rng.integers(n, size=(len(chunk), n))
            restart = rng.random(random_start.shape) < 1/length
            anchor = np.maximum.accumulate(np.where(restart, clock, 0), axis=1)
            idx = (np.take_along_axis(random_start, anchor, axis=1) + clock - anchor) % n
            chunk[:] = totals[idx].sum(axis=1) / sizes[idx].sum(axis=1)
        means[str(length)] = np.quantile(draws, [.025,.975]).tolist()
    years = np.array([d[:4] for d in dates])
    loo = {y: float(diff[years != y].mean()) for y in sorted(set(years)) if (years != y).any()}
    return dict(mean_bp=float(diff.mean()), ci=means.get(str(primary)), intervals=means,
                block=primary, unit="months" if monthly else "sessions", leave_year_out=loo,
                post_2021_bp=float(diff[years >= "2022"].mean()) if (years >= "2022").any() else None)


def summarize(trial, runs, initial):
    days = [r["day"] for r in runs[0]["ledger"]]
    if any([r["day"] for r in x["ledger"]] != days for x in runs):
        raise ValueError("Unmatched portfolio dates")
    nav = np.array([[r["nav"] for r in x["ledger"]] for x in runs])
    returns = np.diff(nav, axis=1) / nav[:, :-1]
    reference = returns[-1] - returns[-1].mean()
    denom = reference @ reference
    stats = []
    for k, run in enumerate(runs):
        stats.append(dict(name=NAMES[trial][k], net_pct=float(100*(nav[k,-1]/initial-1)),
                          drawdown_pct=float(100*(nav[k]/np.maximum.accumulate(nav[k])-1).min()),
                          exposure_pct=float(100*np.mean([r["exposure"] for r in run["ledger"][1:]])),
                          beta=float(returns[k] @ reference / denom) if denom > 1e-15 else None,
                          turnover=float(sum(x["notional"] for x in run["fills"])/nav[k].mean()),
                          fills=len(run["fills"]), skipped=len(run["skips"]),
                          costs=sum(x["cost"] for x in run["fills"])))
    diff = 10000*(returns[0]-returns[1])
    pair = _paired(days[1:], diff, trial != "kde")
    years = np.array([d[:4] for d in days[1:]])
    pair["by_year_bp"] = {y: float(diff[years == y].mean()) for y in sorted(set(years))}
    months = np.array([d[5:7] for d in days[1:]])
    pair["january_bp"] = float(diff[months == "01"].mean()) if (months == "01").any() else None
    return dict(stats=stats, pair=pair, days=days, curves=nav.tolist())
