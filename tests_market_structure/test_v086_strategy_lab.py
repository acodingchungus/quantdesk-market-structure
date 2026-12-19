"""Offline examples for causal inputs, matched portfolios and the dashboard."""
import json
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
import unittest

import numpy as np
import pandas as pd

from market_structure_lab.lab_data_v086 import (
    LabAction, SECTORS, collect, features, sessions, synthetic)
from market_structure_lab.lab_engine_v086 import _paired, decisions, replay
from market_structure_lab.strategy_lab_v086 import diagnostics, evaluate
from market_structure_lab.workstation import make_handler


def dividend(symbol, ex="2022-01-05", pay="2022-01-07"):
    return LabAction(symbol+"-d", symbol, ex, "dividend", 1, "2021-12-09T18:00Z",
                     "2021-12-10T12:00Z", pay)


def flat_frame(start, end):
    return pd.DataFrame(dict(date=sessions(start, end), open=100., high=101.,
                             low=99., close=100., volume=1200))


class TargetTests(unittest.TestCase):
    def test_bil_strict_hurdle_and_first_month(self):
        f = flat_frame("2021-01-04", "2022-02-01")
        frames = {s: f for s in ("IEF", "BIL", "SPY")}
        signals = decisions("bond", frames, {})
        self.assertEqual(list(signals), [len(f)-2])
        self.assertEqual(signals[len(f)-2]["targets"], [[], [], ["SPY"]])
        action = dividend("IEF")
        signals = decisions("bond", frames, {action.ex_date: {"IEF": action}})
        self.assertEqual(signals[len(f)-2]["targets"][0], ["SPY"])

    def test_full_sector_window_and_ties(self):
        f = flat_frame("2021-01-04", "2021-12-31")
        frames = {s: f for s in SECTORS}
        first = decisions("sector", frames, {})[251]
        self.assertEqual(first["targets"][0], list(SECTORS[:3]))
        self.assertEqual(first["ties"][1], list(SECTORS))
        self.assertFalse(decisions("sector", {s: f.iloc[1:] for s in SECTORS}, {}))
        frames["XLY"] = f.iloc[:-1]
        with self.assertRaises(ValueError):
            decisions("sector", frames, {})
        del frames["XLY"]
        with self.assertRaises(ValueError):
            decisions("sector", frames, {})

    def test_split_and_dividend_are_different_inputs(self):
        frame = flat_frame("2022-01-03", "2022-01-05")
        frame["close"] = [100., 50., 49.]
        split = LabAction("sp", "XLB", "2022-01-04", "split", 2,
                          "2021-12-09T18:00Z", "2021-12-10T12:00Z")
        events = {split.ex_date: {"XLB": split}, "2022-01-05": {"XLB": dividend("XLB")}}
        p, tr, _ = features({"XLB": frame}, events)
        self.assertEqual(list(p.XLB), [100., 100., 98.])
        np.testing.assert_allclose(tr.XLB, 1.)
        with self.assertRaises(ValueError):
            features({"XLB": frame}, {})

    def test_append_future_prices_and_splits(self):
        _, frames, events = synthetic("sector")
        prefix = {s: f.iloc[:800] for s, f in frames.items()}
        old = decisions("sector", prefix, {})
        new = decisions("sector", frames, events)
        self.assertEqual(old, {i: x for i, x in new.items() if i < 800})
        for arm in range(3):
            a = replay("sector", arm, prefix, {}, old, 100, 6)
            b = replay("sector", arm, frames, events, new, 100, 6)
            self.assertEqual(a["ledger"], b["ledger"][:len(a["ledger"])])

    def test_pending_and_holiday(self):
        run = evaluate(".", "bond", "demo")
        last = run["decision_log"][-1]
        self.assertTrue(last["pending"])
        self.assertEqual(last["earliest_date"], "2026-01-02")
        self.assertEqual(run["completed"], run["decisions"]-1)
        self.assertEqual(sum(run["diagnostic"]["states"].values()), run["completed"])
        self.assertFalse(run["promotion_allowed"] or run["orders_enabled"])

    def test_episodes_and_overlap(self):
        records = [dict(pending=False, targets=[a,b,[]]) for a,b in
                   [(["SPY"],[]), (["SPY"],[]), ([],["SPY"]), ([],[])]]
        self.assertEqual(diagnostics("bond", records)["disagreement_episodes"], 2)
        row = dict(pending=False, targets=[["XLB","XLE","XLF"],["XLK","XLF","XLE"],[]])
        self.assertEqual(diagnostics("sector", [row])["common_holdings"], [0,0,1,0])


class PortfolioTests(unittest.TestCase):
    def setUp(self):
        self.frames = {"SPY": flat_frame("2022-01-03", "2022-01-07")}
        self.signals = {0: dict(targets=[["SPY"]]), 1: dict(targets=[[]])}

    def test_cash_receivable_survives_exit(self):
        action = dividend("SPY")
        run = replay("bond", 0, self.frames, {action.ex_date: {"SPY": action}}, self.signals, 100, 0)
        self.assertEqual([x["receivable"] for x in run["ledger"]], [0,0,1,1,0])
        self.assertEqual([x["cash"] for x in run["ledger"]], [100,0,100,100,101])
        self.assertEqual(run["ledger"][-1]["nav"], 101)

    def test_next_open_cost_both_sides(self):
        run = replay("bond", 0, self.frames, {}, self.signals, 100, 12)
        self.assertEqual([f["day"] for f in run["fills"]], ["2022-01-04","2022-01-05"])
        self.assertAlmostEqual(100-run["ledger"][-1]["nav"], sum(f["cost"] for f in run["fills"]))
        self.assertGreaterEqual(min(r["cash"] for r in run["ledger"]), 0.)
        self.assertLess(run["fills"][0]["shares"], 1.)

    def test_split_preserves_value(self):
        action = LabAction("s","SPY","2022-01-05","split",2,"2021-12-09T18:00Z","2021-12-10T12:00Z")
        self.frames["SPY"].loc[2:, ["open","close"]] = 50.
        run = replay("bond", 0, self.frames, {action.ex_date: {"SPY": action}}, self.signals, 100, 0)
        self.assertEqual(run["fills"][-1]["shares"], -2)
        self.assertEqual(run["ledger"][-1]["nav"], 100)

    def test_kde_exit_and_no_forced_liquidation(self):
        run = replay("kde", 0, self.frames, {}, self.signals, 100, 6)
        self.assertEqual(run["fills"][-1]["day"], "2022-01-06")
        self.assertEqual(run["fills"][-1]["clock"], "close")
        cut = replay("kde", 0, {"SPY": self.frames["SPY"][:3]}, {}, self.signals, 100, 6)
        self.assertTrue(cut["open_exit_pending"])
        self.assertEqual(len(cut["fills"]), 1)

    def test_paired_calendar_weighting_and_repeatability(self):
        days = [str(d.date()) for d in sessions("2021-01-04", "2021-12-31")]
        diff = np.array([1. if day[5:7]=="02" else 0. for day in days])
        a = _paired(days, diff, True)
        self.assertEqual(a, _paired(days, diff, True))
        self.assertAlmostEqual(a["mean_bp"], 19/252)
        self.assertEqual(set(a["intervals"]), {"2","3","6"})
        self.assertIsNone(_paired(days[:10], diff[:10], True)["ci"])

    def test_feasibility_and_reproducible_id(self):
        result = evaluate(".", "sector", "demo", 12, 100, detailed=True)
        self.assertEqual(result["run_id"], evaluate(".", "sector", "demo", 12, 100)["run_id"])
        for arm in result["simulations"]:
            self.assertTrue(all(r["cash"] >= -1e-8 for r in arm["ledger"]))
            self.assertTrue(all(x["notional"] >= 1 or x["shares"] < 0 for x in arm["fills"]))
            self.assertTrue(arm["skips"])


class InputTests(unittest.TestCase):
    @staticmethod
    def fetch(symbol, start, end, feed, key, secret):
        f = flat_frame(start, end)
        f["date"] = f.date.dt.strftime("%Y-%m-%d")
        return f.to_dict("records")

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def snapshot(self):
        return collect(self.root, "bond", "2021-01-04", "2022-04-29", ("k","s"), self.fetch)

    def test_snapshot_review_and_tamper(self):
        folder = self.snapshot()
        with self.assertRaises(FileExistsError):
            self.snapshot()
        self.assertEqual(evaluate(self.root)["status"], "blocked")
        content = json.loads((folder/"actions.template.json").read_bytes())
        content.update(reviewed=True, source="offline fixture")
        path = folder/"actions.json"
        path.write_text(json.dumps(content))
        self.assertEqual(evaluate(self.root)["status"], "blocked")
        content["events"] = [vars(dividend(s)) for s in content["hashes"]]
        path.write_text(json.dumps(content))
        self.assertEqual(evaluate(self.root)["status"], "retrospective")
        with (folder/"BIL.csv").open("ab") as f:
            f.write(b"\n")
        self.assertIn("snapshot hash mismatch", " ".join(evaluate(self.root)["audit"]["blockers"]))

    def test_late_action_blocks(self):
        folder = self.snapshot()
        meta = json.loads((folder/"actions.template.json").read_bytes())
        meta.update(reviewed=True, source="fixture", events=[vars(dividend(s)) for s in meta["hashes"]])
        meta["events"][0]["received_at"] = "2022-01-05T14:00Z"
        (folder/"actions.json").write_text(json.dumps(meta))
        self.assertIn("Late", evaluate(self.root)["audit"]["blockers"][0])

    def test_unknown_inputs_do_not_create_files(self):
        with self.assertRaises(ValueError):
            collect(self.root, "../bad", "2021-01-04", "2022-04-29", ("k","s"), self.fetch)
        self.assertFalse(list(self.root.iterdir()))
        for args in (("bond","live",6,100), ("sector","demo",0,100), ("kde","local",6,1000)):
            with self.assertRaises(ValueError):
                evaluate(self.root, *args)

    def test_http_explicit_demo_only(self):
        store = SimpleNamespace(data_dir=self.root)
        with ThreadingHTTPServer(("127.0.0.1", 0), make_handler(store, 0)) as server:
            server.RequestHandlerClass = make_handler(store, server.server_port)
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                for q, expected in [("", "blocked"), ("?source=demo&trial=sector", "synthetic"),
                                    ("?trial=arbitrary", None)]:
                    con = HTTPConnection(*server.server_address, timeout=15)
                    con.request("GET", "/api/strategy-lab"+q)
                    response = con.getresponse()
                    data = json.load(response)
                    con.close()
                    self.assertEqual(response.status, 200 if expected else 400)
                    self.assertEqual(data.get("status"), expected)
                    self.assertNotIn("simulations", data)
                    if expected == "blocked":
                        self.assertNotIn("curves", data)
            finally:
                server.shutdown()
                worker.join()
