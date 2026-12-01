import hashlib
import json
import unittest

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
