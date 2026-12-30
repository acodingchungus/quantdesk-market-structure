"""Exploratory one-step variance forecasts. No signals, position sizes or orders."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from .core import load_bars
from .session_dates_v084 import calendar

# Fixed choices for the pilot. Returns in percentage points.
HAZARD = 1.0 / 60
DECAY = 0.94
SHAPE, SCALE = 3.0, 2.0
WARMUP = 60
HAC_LAGS = 5


def forecasts(returns):
    """Exact run-length filtering for zero-mean Gaussian returns and IG variance.

    At t, predict from data through t-1, allowing a break BEFORE observing t.
    Column three is the posterior probability of a new segment AFTER observing t.
    """
    x = np.asarray(returns, dtype=float)
    if x.ndim != 1 or not 1 <= len(x) <= 5000 or not np.isfinite(x).all():
        raise ValueError("Expected 1 to 5000 finite daily log returns")
    # Run length n determines the posterior shape. Cache log normalizers.
    a = SHAPE + np.arange(len(x)) / 2
    normalizer = np.array([math.lgamma(k + .5) - math.lgamma(k)
                           - .5 * math.log(2 * math.pi) for k in a])
    b = np.empty(0)
    weights = np.empty(0)
    ewma = SCALE / (SHAPE - 1)
    result = np.empty((len(x), 3))
    for i, value in enumerate(x):
        b = np.append(SCALE, b)
        prior = np.append(HAZARD if i else 1.0, (1 - HAZARD) * weights)
        shape = a[:i+1]
        predicted = prior @ (b / (shape - 1))
        half_sq = .5 * value**2
        log_pdf = (normalizer[:i+1] - .5 * np.log(b)
                   - (shape + .5) * np.log1p(half_sq / b))
        with np.errstate(divide="ignore"):
            joint = np.log(prior) + log_pdf
        weights = np.exp(joint - joint.max())
        weights /= weights.sum()
        result[i] = predicted, ewma, weights[0]
        b += half_sq
        ewma = DECAY * ewma + (1 - DECAY) * value**2
    return result


def hac_interval(differences, lags=HAC_LAGS):
    """Approximate 95% Newey-West interval for a paired mean loss difference."""
    d = np.asarray(differences, dtype=float)
    if d.ndim != 1 or not np.isfinite(d).all() or not 0 <= lags < len(d):
        raise ValueError("Need more paired observations than lags")
    mean = float(d.mean())
    u = d - mean
    total = u @ u
    for k in range(1, lags + 1):
        total += 2 * (1 - k / (lags + 1)) * (u[k:] @ u[:-k])
    radius = 1.96 * math.sqrt(max(0, total)) / len(d)
    return [mean - radius, mean + radius]


def month_sensitivity(dates, differences):
    """Omit each month of scores in turn, keeping the original forecasts fixed."""
    losses = pd.Series(differences, index=dates)
    months = losses.groupby(dates.to_period("M"))
    if len(months) < 2:
        raise ValueError("Need multiple scoring months")
    omitted = (losses.sum() - months.sum()) / (len(losses) - months.size())
    return {"months": len(months), "negative_months": int((months.mean() < 0).sum()),
            "lowest_delta": float(omitted.min()), "highest_delta": float(omitted.max()),
            "month_omitted_at_highest": str(omitted.idxmax())}


def compare(frame):
    dates = pd.DatetimeIndex(frame.date)
    if len(dates) < WARMUP + 61:
        raise ValueError("Need 60 warmup and at least 60 evaluation returns")
    expected = calendar().sessions_in_range(dates[0], dates[-1]).tz_localize(None)
    if not dates.equals(expected):
        raise ValueError("Missing or non-session dates in volatility diagnostic")
    if dates[-1].date() >= pd.Timestamp.now(tz="America/New_York").date():
        raise ValueError("Only prior completed dates are accepted")
    returns = 100 * np.diff(np.log(frame.close.to_numpy(dtype=float)))
    if np.any(np.abs(returns) > 25):
        raise ValueError("Review large return for price errors or corporate actions")
    predicted, baseline, _ = forecasts(returns).T
    # QLIKE difference. Common terms cancel, including for zero returns.
    delta = (np.log(predicted / baseline)
             + returns**2 * (1 / predicted - 1 / baseline))[WARMUP:]
    return {"start": str(dates[WARMUP+1].date()), "end": str(dates[-1].date()),
            "evaluated_sessions": len(delta), "mean_qlike_delta": float(delta.mean()),
            "hac_95": hac_interval(delta),
            "leave_one_month_out": month_sensitivity(dates[WARMUP+1:], delta)}


def run(root):
    report = {"status": "Exploratory only. Source and adjustments unverified. No trades.",
              "comparison": "BOCPD minus EWMA. Negative favors BOCPD.",
              "hazard": HAZARD, "decay": DECAY, "prior_shape": SHAPE, "prior_scale": SCALE,
              "warmup_returns": WARMUP, "hac_lags": HAC_LAGS, "symbols": {}}
    for symbol in ("SPY", "QQQ"):
        raw = (root / (symbol + ".csv")).read_bytes()
        report["symbols"][symbol] = {"sha256": sha256(raw).hexdigest(),
                                     **compare(load_bars(BytesIO(raw)))}
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    encoded = json.dumps(run(args.data_dir), indent=2, allow_nan=False)
    print(encoded)
    if args.out:
        args.out.parent.mkdir(exist_ok=True, parents=True)
        with args.out.open("x", encoding="utf-8") as stream:
            stream.write(encoded + "\n")
