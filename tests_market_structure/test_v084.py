"""Deterministic tests without broker credentials, orders or external services."""
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from datetime import datetime
from unittest.mock import patch

import numpy as np
import pandas as pd

from market_structure_lab import readiness_v084 as ready
from market_structure_lab import volatility_v084 as vol
from market_structure_lab.fetch_alpaca_context import fetch_daily, fetch
from market_structure_lab.session_dates_v084 import OfflineDates


class ForecastTests(unittest.TestCase):
    def test_mixture_after_one_observation(self):
        f = vol.forecasts([2., 0.])
        self.assertEqual(tuple(f[0]), (1., 1., 1.))
        self.assertAlmostEqual(f[1, 0], vol.HAZARD + (1 - vol.HAZARD) * 4 / 2.5)
        self.assertAlmostEqual(f[1, 1], .94 + .06 * 4)

    def test_future_mutation_and_current_target_invariance(self):
        x = np.random.default_rng(456).normal(size=300)
        before = vol.forecasts(x)
        x[101:] *= 5
        after = vol.forecasts(x)
        np.testing.assert_array_equal(before[:101], after[:101])
        np.testing.assert_array_equal(before[101, :2], after[101, :2])
        self.assertNotEqual(before[102, 0], after[102, 0])

    def test_extremes_and_flat_history(self):
        f = vol.forecasts([0.] * 300 + [20.] * 3)
        self.assertTrue(np.isfinite(f).all())
        self.assertTrue((f[:, :2] > 0).all())
        self.assertTrue(((0 <= f[:, 2]) & (f[:, 2] <= 1)).all())
        self.assertGreater(f[300, 2], f[299, 2])

    def test_hac_known_bartlett_weights(self):
        # Centered [1,-1,1,-1]. Lag-one cross product -3, weight 1/2.
        np.testing.assert_allclose(vol.hac_interval([1, -1, 1, -1], 1), [-.49, .49])
        self.assertEqual(vol.hac_interval([3] * 20), [3, 3])

    def test_month_omission_weights_by_day(self):
        dates = pd.to_datetime(["2025-01-31", "2025-02-03", "2025-02-04", "2025-03-03"])
        result = vol.month_sensitivity(dates, [-8., 1., 2., 3.])
        self.assertEqual(result["highest_delta"], 2.)
        self.assertEqual(result["month_omitted_at_highest"], "2025-01")
        self.assertEqual(result["negative_months"], 1)
        self.assertEqual(result["lowest_delta"], -2.5)

    def test_bad_input(self):
        for x in ([], [np.nan], [np.inf], [[1]], [1.] * 5001):
            with self.assertRaises(ValueError):
                vol.forecasts(x)

    def test_gap_is_not_a_daily_return(self):
        dates = OfflineDates().days[:180].delete(17)
        with self.assertRaisesRegex(ValueError, "Missing"):
            vol.compare(pd.DataFrame({"date": dates, "close": 10.}))


class InventoryTests(unittest.TestCase):
    def setUp(self):
        clock = patch.object(ready, "datetime")
        clock.start().now.return_value = datetime(2026, 12, 13, tzinfo=ready.ET)
        self.addCleanup(clock.stop)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "fixture"
        self.start, self.end = "2025-12-05", "2026-12-11"

    @staticmethod
    def fixture(symbol, start, end, feed, key, secret):
        return [dict(date=str(d.date()), open=100, high=101, low=99, close=100, volume=5)
                for d in OfflineDates().sessions_in_range(start, end)]

    def build(self, fetcher=None):
        ready.download(self.folder, self.start, self.end, "sip", "test", "test",
                       fetcher=fetcher or self.fixture)

    def test_dates(self):
        cal = OfflineDates()
        self.assertEqual(len(cal.sessions_in_range(self.start, self.end)), 256)
        self.assertEqual(cal.next_session("2025-01-08"), pd.Timestamp("2025-01-10"))
        with self.assertRaises(ValueError):
            cal.sessions_in_range("2023-12-31", "2024-01-01")

    def test_fixture_and_no_replace(self):
        self.build()
        report, frames = ready.inspect_data(self.folder)
        self.assertEqual(report["shared_dates"], 256)
        self.assertEqual(len(frames), 6)
        expected = not isinstance(ready.calendar(), OfflineDates) and ready.find_spec(
            "market_structure_lab.research_pipeline_v083") is not None
        self.assertEqual(report["ready"], expected)
        self.assertTrue(all(not i["errors"] for i in report["symbols"].values()))
        with self.assertRaises(FileExistsError):
            self.build()

    def test_changed_bytes(self):
        self.build()
        with (self.folder / "SPY.csv").open("ab") as stream:
            stream.write(b"\n")
        report, frames = ready.inspect_data(self.folder)
        self.assertIn("snapshot_hash_mismatch", report["symbols"]["SPY"]["errors"])
        with self.assertRaises(ValueError):
            ready.study(report, frames, self.folder / "result")
        self.assertFalse((self.folder / "result").exists())

    def test_endpoint_mismatch_despite_sufficient_overlap(self):
        def short(sym, *args):
            data = self.fixture(sym, *args)
            return data[1:] if sym == "SMH" else data
        self.build(short)
        report, _ = ready.inspect_data(self.folder)
        self.assertEqual(report["shared_dates"], 255)
        self.assertIn("unequal_session_dates", report["symbols"]["SMH"]["errors"])
        self.assertIn("incomplete_requested_window", report["symbols"]["SMH"]["errors"])

    def test_matching_truncation_of_all_symbols(self):
        self.build(lambda *a: self.fixture(*a)[:-1])
        report, _ = ready.inspect_data(self.folder)
        self.assertIn("incomplete_requested_window", report["symbols"]["QQQ"]["errors"])

    def test_internal_hole(self):
        def gap(*args):
            data = self.fixture(*args)
            del data[50]
            return data
        self.build(gap)
        report, _ = ready.inspect_data(self.folder)
        self.assertIn("calendar_gap_or_extra", report["symbols"]["SPY"]["errors"])

    def test_wrong_source_and_basis(self):
        self.build()
        path = self.folder / "QQQ.meta.json"
        meta = json.loads(path.read_text())
        meta.update(provider="UNKNOWN", adjustment="adjusted", feed="iex")
        path.write_text(json.dumps(meta))
        report, _ = ready.inspect_data(self.folder)
        errors = report["symbols"]["QQQ"]["errors"]
        for error in ("unverified_source", "raw_basis_required", "snapshot_metadata_mismatch"):
            self.assertIn(error, errors)

    def test_partial_download_cannot_pass(self):
        def interrupted(sym, *args):
            if sym == "NVDA":
                raise RuntimeError("feed offline")
            return self.fixture(sym, *args)
        with self.assertRaises(RuntimeError):
            self.build(interrupted)
        report, _ = ready.inspect_data(self.folder)
        self.assertEqual(report["shared_dates"], 0)
        self.assertIn("missing_snapshot_manifest", report["blockers"])

    def test_blocked_review_is_self_contained_and_escapes_data(self):
        from market_structure_lab.review_v084 import render
        self.build()
        report, _ = ready.inspect_data(self.folder)
        report["ready"] = False
        report["symbols"]["NVDA"]["provider"] = "<script>broken</script>"
        page = render(report, self.folder)
        self.assertNotIn("<script>", page)
        self.assertIn("Study blocked", page)
        self.assertIn("Loss difference", page)
        self.assertNotIn("https://", page)

    def test_missing_calendar_blocks_even_complete_data(self):
        self.build()
        with patch.object(ready, "calendar", return_value=OfflineDates()):
            report, _ = ready.inspect_data(self.folder)
        self.assertIn("install_exchange_calendars_for_study", report["blockers"])
        self.assertFalse(report["ready"])

    def test_split_crossing(self):
        self.start = "2025-12-04"
        with self.assertRaisesRegex(ValueError, "XLK split"):
            self.build()
        with patch.dict(ready.KNOWN_SPLITS, clear=True):
            self.build()
        report, _ = ready.inspect_data(self.folder)
        self.assertIn("raw_split_crossing_2025-12-05", report["symbols"]["XLK"]["errors"])

    def test_no_incomplete_or_short_request(self):
        with self.assertRaises(ValueError):
            ready.download(self.folder, self.start, "2025-12-15", "sip", "t", "t")
        with self.assertRaises(ValueError):
            ready.download(self.folder, self.start, "2099-12-15", "sip", "t", "t")
        self.assertFalse(self.folder.exists())

    def test_read_only_daily_endpoint(self):
        def opener(req, timeout):
            self.assertTrue(req.full_url.startswith("https://data.alpaca.markets/v2/stocks/SPY/bars?"))
            self.assertIn("adjustment=raw", req.full_url)
            self.assertEqual(req.get_method(), "GET")
            return io.BytesIO(json.dumps({"symbol": "SPY", "bars": [
                dict(t="2025-12-05T05:00:00Z", o=1, h=2, l=1, c=2, v=3)]}).encode())
        args = ("SPY", self.start, self.start, "sip", "test", "test", opener)
        self.assertEqual(fetch_daily(*args)[0]["date"], self.start)
        with self.assertRaises(ValueError):
            fetch(*args)


if __name__ == "__main__":
    unittest.main()
