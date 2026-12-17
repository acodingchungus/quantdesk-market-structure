"""Daily replay, snapshot and paired uncertainty checks. Entirely synthetic."""
from datetime import datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from market_structure_lab import comparison_v084 as comparison, readiness_v084 as ready
from market_structure_lab.actions_v084 import Action, asof_vintages, schedule
from market_structure_lab.cross_signals_v082 import CrossSignalResearch
from market_structure_lab.session_dates_v084 import OfflineDates
from market_structure_lab.strategy_v083 import decisions_for_target, StrategyPolicy, simulate_portfolio


class TimingTests(unittest.TestCase):
    def test_f10_revision_uses_publication_and_receipt(self):
        first = dict(observation_id="obs", published_at="2026-01-02T21:00Z",
                     received_at="2026-01-03T11:00Z", value=10)
        later = dict(first, published_at="2026-02-05T12:00Z", received_at="2026-02-05T12:05Z", value=12)
        for rows in ([first], [first, later], [later, first]):
            self.assertEqual(asof_vintages(rows, "2026-01-15T11:00Z")["obs"]["value"], 10)
            self.assertFalse(asof_vintages(rows, "2026-01-02T22:00Z"))
        self.assertEqual(asof_vintages([first, later], "2026-02-05T12:04Z")["obs"], first)
        self.assertEqual(asof_vintages([later, first], "2026-02-05T12:06Z")["obs"], later)
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            asof_vintages([first, first], "2026-02-05T12:06Z")
        with self.assertRaises(ValueError):
            asof_vintages([first], "2026-01-16")

    def test_late_action_requires_reconciliation(self):
        event = Action("x", "SPY", "2026-01-02", "split", 2,
                       "2025-12-15T20:00Z", "2026-01-02T20:00Z")
        with self.assertRaisesRegex(ValueError, "Late"):
            schedule((event,), ["2026-01-02"])


class ComparisonTests(unittest.TestCase):
    def test_attainable_candidate_limit(self):
        self.assertEqual([comparison.capacity(n) for n in (180, 181, 256, 376, 377)], [0, 2, 38, 98, 100])

    def test_bootstrap_keeps_paired_days_together(self):
        x = np.array([-8., 0., 12., -4., 0., 1., 3.])
        values = np.column_stack((x, -x, 2*x, x*0))
        bounds = np.array(comparison._stationary_intervals(values, 5))
        np.testing.assert_allclose(bounds[0], -bounds[1, ::-1])
        np.testing.assert_allclose(2*bounds[0], bounds[2])
        np.testing.assert_array_equal(bounds[3], [0, 0])
        self.assertLess(bounds[0, 0], 0)
        self.assertGreater(bounds[0, 1], 0)
        with self.assertRaises(ValueError):
            comparison._stationary_intervals([[1, np.nan]], 5)

    def test_months_weight_dates_and_gate_large_exposure_gaps(self):
        months = comparison._monthly(["2025-01-31", "2025-02-03", "2025-02-04", "2025-03-03"],
                                     np.array([-8., 1., 2., 3.]))
        self.assertEqual(months["2025-01"]["mean_without_month_bp"], 2)
        self.assertEqual(months["2025-02"]["mean_without_month_bp"], -2.5)
        samples = {k: {"events_needed": 0, "dates_needed": 0} for k in comparison.LEVEL_SOURCES}
        scores = {"6": {"months": months, "daily_mean_bp": 1, "ci95_bp": {"10": [.5, 3]},
                        "exposure_difference_pp": -6}, "12": {"daily_mean_bp": -1}}
        flags = comparison._diagnosis(samples, scores, "prior_day")
        self.assertEqual(set(flags), {"negative_at_12_bp", "month_omission_unstable_or_unavailable",
                                      "exposure_matched_comparison_required"})


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "snapshot"
        clock = patch.object(ready, "datetime")
        clock.start().now.return_value = datetime(2026, 12, 16, tzinfo=ready.ET)
        self.addCleanup(clock.stop)
        self.calendar = OfflineDates()
        self.calls = []

    def feed(self, symbol, start, end, *args):
        self.calls.append((symbol, start, end))
        rows = []
        for i, day in enumerate(self.calendar.sessions_in_range(start, end)):
            price = 90 + 5 * np.sin(.3 * i)
            rows.append(dict(date=str(day.date()), open=price, high=price + 2,
                             low=price - 2, close=price + np.sin(i), volume=100))
        return rows

    def build(self, start="2025-12-05"):
        ready.download(self.data, start, "2026-12-11", "sip", "fixture", "fixture",
                       fetcher=self.feed, levels=True)
        return ready.inspect_data(self.data, levels=True)

    def test_long_history_uses_only_targets_without_peer_split_exclusions(self):
        report, frames = self.build("2024-01-02")
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(set(frames), {"SPY", "QQQ"})
        self.assertTrue(all(not s["errors"] for s in report["symbols"].values()))
        self.assertEqual(report["shared_dates"], len(self.calendar.sessions_in_range("2024-01-02", "2026-12-11")))
        six, _ = ready.inspect_data(self.data)
        self.assertFalse(six["ready"])
        self.assertIn("missing_csv", six["symbols"]["XLK"]["errors"])

    def test_action_metadata_cannot_silently_move_between_snapshots(self):
        report, _ = self.build()
        path = self.data / "actions.json"
        ledger = {"source": "fixture", "hashes": {}, "events": []}
        path.write_text(json.dumps(ledger))
        self.assertIn("invalid_action_ledger", ready.inspect_data(self.data, levels=True)[0]["blockers"])
        ledger["hashes"] = {s: i["sha256"] for s, i in report["symbols"].items()}
        ledger["events"].append(dict(action_id="split", symbol="SPY", ex_date="2026-02-03", kind="split",
                                     value=2., published_at="2025-12-03T10:00Z", received_at="2025-12-04T10:00Z"))
        path.write_text(json.dumps(ledger))
        self.assertIn("split_signal_rebase_required", ready.inspect_data(self.data, levels=True)[0]["blockers"])
        ledger["events"][0].update(kind="dividend", value=.25, pay_date="2026-02-10")
        path.write_text(json.dumps(ledger))
        audited, _ = ready.inspect_data(self.data, levels=True)
        self.assertEqual(audited["actions"]["ledger"], ledger)

    def test_same_kde_decisions_and_each_arm_respects_prefix(self):
        _, frames = self.build()
        policy = StrategyPolicy()
        base = decisions_for_target(frames["SPY"], "SPY", CrossSignalResearch(frames), policy)
        arms = decisions_for_target(frames["SPY"], "SPY", None, policy)
        self.assertEqual(base["kde_long_only"], arms["kde_long_only"])
        short = {s: f.iloc[:-12] for s, f in frames.items()}
        prior = decisions_for_target(short["SPY"], "SPY", None, policy)
        for arm, rows in arms.items():
            self.assertEqual(prior[arm], rows[:-12])
            self.assertEqual(simulate_portfolio(short, prior[arm])["equity"],
                             simulate_portfolio(frames, rows)["equity"][:-12])
            selected = [i for i, r in enumerate(rows) if r["direction"] is not None]
            self.assertTrue(all(b-a >= 4 for a, b in zip(selected, selected[1:])))

    def test_local_diagnostic_checks_all_prefixes_without_scoring_performance(self):
        _, frames = self.build()
        check = comparison.check_replay(frames, self.calendar)
        self.assertEqual(check["cutoffs"], 76)
        self.assertEqual(check["mismatches"], [])
        self.assertGreater(check["closed"], 0)
        self.assertNotIn("return", json.dumps(check))

    def test_paired_run_keeps_idle_days_logs_costs_and_refuses_overwrite(self):
        # A test-only calendar substitute if the native package is absent locally.
        class FixtureDates:
            name = "test fixture"
            sessions_in_range = self.calendar.sessions_in_range
        with patch.object(ready, "calendar", return_value=FixtureDates()):
            report, frames = self.build()
        out = self.root / "out"
        run = ready.study(report, frames, out)
        rerun = self.root / "rerun"
        self.assertEqual(run, ready.study(report, frames, rerun))
        self.assertEqual({f.name: f.read_bytes() for f in out.iterdir()},
                         {f.name: f.read_bytes() for f in rerun.iterdir()})
        with self.assertRaises(FileExistsError):
            ready.study(report, frames, out)
        summary = json.loads((out / "report.json").read_text())
        self.assertEqual(run, summary["run_id"])
        self.assertFalse(summary["promotion_allowed"])
        self.assertIn("kde_long_only_insufficient_sample", summary["unresolved"]["prior_day"])
        self.assertEqual(summary["sessions"], 76)
        self.assertEqual(set(summary["portfolios"]), {"10000", "100"})
        self.assertEqual(set(summary["paired"]["prior_day"]["6"]["ci95_bp"]), {"5", "10", "20"})
        scores = json.loads((out / "daily_differences.json").read_text())
        self.assertEqual(len(scores["sessions"]), 76)
        self.assertEqual(len(scores["columns"]), 6)
        for bp in (3, 6, 12):
            sim = json.loads((out / f"kde_long_only_10000_{bp}bp.json").read_text())
            costs = sim["costs"]
            self.assertEqual(costs["slippage_per_side_bps"] + costs["full_spread_bps"]/2, bp)
        self.assertIn("No promotion", (out / "report.html").read_text())
        frames["SPY"].loc[0, "close"] += 1
        with self.assertRaisesRegex(ValueError, "changed after audit"):
            ready.study(report, frames, self.root / "changed")
