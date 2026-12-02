import hashlib
import json
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

from lab import store

from lab import market_suite as market


class MarketSuiteTests(unittest.TestCase):
    def test_original_package_predicts_all_horizons_for_fpt(self):
        root = market.package_path(market.BUNDLED)
        reg = market.verify(root)
        response = market.predict(market.BUNDLED, "FPT")
        models = response["results"][0]["predictions"]
        self.assertEqual(set(models), set(reg["models"]))
        self.assertEqual(len(models), 9)
        self.assertFalse(response["production_eligible"])
        for task, output in models.items():
            artifact = root / "models" / task / "training/selected.pkl"
            self.assertEqual(output["model_sha256"], hashlib.sha256(artifact.read_bytes()).hexdigest())
            report = market.report(market.BUNDLED, task)
            self.assertTrue(report["folds"])
            self.assertIn("FPT", report["eligible_tickers"])
            self.assertEqual(sorted(set(report["eligible_tickers"])), report["eligible_tickers"])

    def test_history_records_actual_calls_for_each_ticker(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(store.settings, "DATA", Path(directory)):
            store.init()
            market.record_prediction(market.BUNDLED, "FPT")
            with self.assertRaises(Exception):
                market.record_prediction(market.BUNDLED, "ZZZUNKNOWN")
            first = market.call_history(0, 1, "")
            self.assertEqual(first["total"], 2)
            self.assertEqual(first["items"][0]["status"], "FAILED")
            second = market.call_history(1, 1, "")["items"][0]
            self.assertEqual(second["status"], "SUCCEEDED")
            self.assertEqual(second["version"], market.BUNDLED)
            self.assertEqual(second["ticker"], "FPT")
            self.assertEqual(len(second["tasks"]), 9)
            self.assertEqual(market.call_history(0, 10, "FPT")["total"], 1)

    def test_training_pages_exclude_ranking_jobs(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(store.settings, "DATA", Path(directory)):
            store.init()
            for jid, kind in (("old", "market_suite"), ("rank", "pipeline"), ("new", "market_suite")):
                store.insert("jobs", id=jid, kind=kind, status="SUCCEEDED", result={"version": jid})
            self.assertEqual(market.training_history(0, 1)["items"][0]["id"], "new")
            page = market.training_history(1, 1)
            self.assertEqual(page["total"], 2)
            self.assertEqual(page["items"][0]["result"]["version"], "old")
