import hashlib
import json
import shutil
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

    def test_a_model_that_failed_its_gate_cannot_be_activated(self):
        source = market.package_path(market.BUNDLED)
        market.require_gated_selection(source, market.verify(source))
        with tempfile.TemporaryDirectory() as directory, patch.object(store.settings, "DATA", Path(directory)):
            store.init()
            version = "a" * 16
            package = Path(directory) / "market-suite" / version / "runtime_package"
            shutil.copytree(source, package)
            challenger = package / "models/direction_h1/training"
            for name in ("pkl", "manifest.json"):
                shutil.copyfile(challenger / f"challenger.{name}", challenger / f"selected.{name}")
            registry = market.read(package / "registry.json")
            registry["runtime_files"] = {name: market.data_pipeline.sha(package / name) for name in registry["runtime_files"]}
            (package / "registry.json").write_text(json.dumps(registry), encoding="utf-8")
            store.insert("jobs", id=version, kind="market_suite", status="SUCCEEDED", result={"version": version})
            with self.assertRaisesRegex(ValueError, "SUITE_GATE_FAILED: direction_h1"):
                market.operate(version, "publish", "Kích hoạt thử", "admin")
            self.assertNotEqual(store.kv_get("market_suite_active"), version)
            with self.assertRaisesRegex(ValueError, "SUITE_GATE_FAILED: direction_h1"):
                market.record_prediction(version, "FPT")
            from lab import api
            with self.assertRaisesRegex(ValueError, "SUITE_GATE_FAILED: direction_h1"):
                api.market_gate(version)
            self.assertEqual(api.market_gate(market.BUNDLED), {"status": "PASSED"})

    def test_training_with_too_few_stocks_states_the_reason(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "samples.csv"
            for rows, smallest in ((0, 0), (12, 12)):
                path.write_text("ticker,cutoff\n" + "".join(f"T{i},2026-09-30\n" for i in range(rows)), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, f"1/2 mã có lịch sử giá, có quý chỉ có {smallest} mã"):
                    market.require_samples(path, {"AAA", "BBB"}, {"AAA"})
            path.write_text("ticker,cutoff\n" + "".join(f"T{i},2026-09-30\n" for i in range(13)), encoding="utf-8")
            market.require_samples(path, {"AAA", "BBB"}, {"AAA"})

    def test_job_log_keeps_file_names_but_not_server_folders(self):
        from lab import api
        text = "at D:\\lab\\data\\jobs\\ab.log and /srv/lab/data/x.csv ratio 1/2 https://cafef.vn/a/b/c.chn"
        self.assertEqual(api.SERVER_FOLDER.sub("", text), "at ab.log and x.csv ratio 1/2 https://cafef.vn/a/b/c.chn")

    def test_training_without_prices_states_the_reason(self):
        with tempfile.TemporaryDirectory() as directory:
            prices = Path(directory) / "02_prices.csv"
            prices.write_text("ticker,close\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Không đủ dữ liệu để huấn luyện: 0/2 mã"):
                market.require_prices(prices, {"FPT", "VNM"})
            prices.write_text("ticker,close\nFPT,1\n", encoding="utf-8")
            self.assertEqual(market.require_prices(prices, {"FPT", "VNM"}), {"FPT"})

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
