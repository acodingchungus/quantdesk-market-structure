"""Calendar cross-check, price reconciliation and historical evidence contracts."""
from datetime import date
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import urlparse, parse_qs

import pandas as pd

from market_structure_lab import evidence_v085 as evidence, readiness_v084 as ready
from market_structure_lab.archive_audit_v085 import basis_shifts, reconcile
from market_structure_lab.calendar_v085 import BundledXNYS
from market_structure_lab.sip_archive import normalize, session_days, meta_path, file_sha256


class CalendarTests(unittest.TestCase):
    def test_entire_bundled_schedule_against_installed_exchange_calendar(self):
        try:
            import exchange_calendars
        except ModuleNotFoundError as exc:
            if exc.name != "exchange_calendars":
                raise
            self.skipTest("Native schedule comparison runs in CI")
        ref = exchange_calendars.get_calendar("XNYS", start="2015-12-28", end="2028-01-05")
        days = ref.sessions_in_range("2016-01-01", "2027-12-31")
        offline = BundledXNYS()
        self.assertTrue(days.tz_localize(None).equals(offline.days))
        differences = [str(d.date()) for d in days if ref.session_close(d) != offline.session_close(d)]
        self.assertEqual(differences, [])

    def test_closures_and_early_close(self):
        c = BundledXNYS()
        self.assertEqual(str(c.next_session("2018-12-04").date()), "2018-12-06")
        self.assertEqual(str(c.next_session("2025-01-08").date()), "2025-01-10")
        self.assertEqual(list(session_days(date(2024, 7, 3), date(2024, 7, 5))),
                         [date(2024, 7, 3), date(2024, 7, 5)])
        self.assertEqual(c.session_close("2024-07-03").hour, 17)
        self.assertEqual(c.session_close("2024-11-29").hour, 18)
        self.assertIsNone(normalize("bars", {"t": "2024-07-03T17:00:00Z"}, date(2024, 7, 3), "sip"))
        with self.assertRaises(ValueError):
            c.sessions_in_range("2015-12-31", "2016-01-10")
        with self.assertRaises(ValueError):
            c.next_session("2027-12-31")

    def test_persistent_shift_requires_two_contiguous_windows(self):
        days = BundledXNYS().days[:12].strftime("%Y-%m-%d")
        rows = {day: {"difference_bp": 10 if i < 6 else 0} for i, day in enumerate(days)}
        self.assertEqual([d["session"] for d in basis_shifts(rows)], [days[6]])
        del rows[days[5]]
        self.assertFalse(basis_shifts(rows))
        self.assertFalse(basis_shifts({d: {"difference_bp": 20 if i == 5 else 0} for i,d in enumerate(days)}))

    def test_actual_minute_grid_required_even_if_hash_and_count_match(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            root = folder / "archive/sip/bars/SPY"
            root.mkdir(parents=True)
            f = root / "2024-07-03.csv.gz"
            times = pd.date_range("2024-07-03T13:31Z", periods=210, freq="min")
            frame = pd.DataFrame(dict(timestamp=times, open=100, high=101, low=99, close=100, volume=20))
            def save():
                frame.to_csv(f, index=False)
                info = dict(provider="Alpaca", symbol="SPY", session="2024-07-03", feed="sip", kind="bars",
                            price_adjustment="RAW", stored_bar_timestamp="END_PLUS_1_MIN",
                            sha256=file_sha256(f), rows=210)
                meta_path(f).write_text(json.dumps(info))
            save()
            self.assertEqual(reconcile(folder, {})["SPY"]["minutes"], 210)
            frame.loc[12, "timestamp"] = times[11]
            save()
            self.assertIn("2024-07-03", reconcile(folder, {})["SPY"]["errors"])


def quote(time, bid=99.98, ask=100.02):
    return {"t": "2024-09-03T" + time + "Z", "bp": bid, "ap": ask, "bs": 1, "as": 1}


def response(data):
    return BytesIO(json.dumps(data).encode())


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "fresh"
        self.day = "2024-09-03"

    def test_arrival_and_costs_no_double_spread(self):
        result = evidence.quote_review(self.day, {
            "entry": [quote("19:30:00.100"), quote("19:30:00.250"), quote("19:30:00.300")],
            "exit": [quote("19:59:30.100")]})
        self.assertEqual(result["entry"]["excluded"], 2)
        self.assertAlmostEqual(result["buy_proxy"], 100.03)
        self.assertAlmostEqual(result["sell_proxy"], 99.97)
        self.assertAlmostEqual(result["buy_proxy"]-result["sell_proxy"], .06)

    def test_ambiguous_ties_crossed_quotes_and_missed_exit(self):
        dup = quote("19:30:00.300")
        result = evidence.quote_review(self.day, {
            "entry": [dup, dup, quote("19:30:01", 101), quote("19:30:02")],
            "exit": [quote("20:00:00")]})
        self.assertEqual(result["entry"]["excluded"], 3)
        self.assertEqual(result["status"], "missed_exit")
        self.assertIsNone(result["sell_proxy"])
        with self.assertRaises(ValueError):
            evidence.quote_review(self.day, {"entry": [quote("19:30:01"), dup], "exit": []})
        with self.assertRaises(ValueError):
            evidence.collect_quotes(self.path, "2024-07-03", ("fake", "fake"))
        self.assertFalse(self.path.exists())

    def test_read_only_quote_archive_and_recheck(self):
        def feed(req, timeout):
            url = urlparse(req.full_url)
            self.assertEqual(req.get_method(), "GET")
            self.assertEqual(url.hostname, "data.alpaca.markets")
            self.assertIn(url.path, evidence.QUOTES.values())
            args = parse_qs(url.query)
            self.assertEqual(args["feed"], ["sip"])
            if "19:30" in args["start"][0]:
                if "page_token" not in args:
                    return response({"quotes": [quote("19:30:00.100")], "next_page_token": "second"})
                return response({"quotes": [quote("19:30:00.300")]})
            return response({"quotes": None})
        evidence.collect_quotes(self.path, self.day, ("test-key", "test-secret"), feed)
        summary = evidence.verify_quotes(self.path)
        self.assertEqual(summary["symbols"]["SPY"]["entry"]["rows"], 2)
        self.assertEqual(summary["symbols"]["QQQ"]["status"], "missed_exit")
        with self.assertRaises(FileExistsError):
            evidence.collect_quotes(self.path, self.day, ("x", "y"), feed)
        with (self.path / "QQQ.quotes.json").open("ab") as f:
            f.write(b" ")
        with self.assertRaises(ValueError):
            evidence.verify_quotes(self.path)

    def test_pagination_fault_leaves_no_success_manifest(self):
        def stuck(req, timeout):
            return response({"quotes": [], "next_page_token": "again"})
        with self.assertRaises(ValueError):
            evidence.collect_quotes(self.path, self.day, ("x", "y"), stuck)
        self.assertFalse((self.path / "quotes.json").exists())

    def _history(self, extra=None):
        def fixture(sym, start, end, *args):
            return [dict(date=str(d.date()), open=100, high=101, low=99, close=100, volume=1000)
                    for d in BundledXNYS().sessions_in_range(start, end)]
        def feed(req, timeout):
            self.assertEqual(urlparse(req.full_url).path, "/v1/corporate-actions")
            self.assertEqual(req.get_method(), "GET")
            events = [dict(symbol=s, id=s+"1", rate=.50, ex_date=self.day, currency="USD",
                           payable_date="2024-09-30") for s in evidence.SYMBOLS]
            return response({"corporate_actions": {"cash_dividends": events, **(extra or {})}})
        ready.download(self.path, "2024-01-02", "2024-12-31", "sip", "x", "y", levels=True,
                       with_actions=True, fetcher=fixture, action_opener=feed)
        return ready.inspect_data(self.path, levels=True)[0]

    def test_historical_distribution_is_never_backdated(self):
        report = self._history()
        self.assertTrue(report["ready"], report["blockers"])
        self.assertIsNone(report["actions"])
        self.assertEqual(len(report["provider_action_review"]["cash_dividends"]), 2)
        self.assertFalse(report["provider_action_review"]["verified_first_receipt"])
        with (self.path / "provider_actions.json").open("ab") as f:
            f.write(b" ")
        self.assertIn("invalid_provider_actions", ready.inspect_data(self.path, levels=True)[0]["blockers"])

    def test_unsupported_action_blocks_scoring(self):
        report = self._history({"forward_splits": [{"symbol": "QQQ"}]})
        self.assertIn("provider_actions_need_review", report["blockers"])
