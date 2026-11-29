"""Experiment -> train -> publish -> rollback on the rank-v3 V1 dataset, in a temporary store; API auth."""
import importlib
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

import pandas as pd

EVIDENCE = (Path(__file__).resolve().parents[3] / "HE_THONG_DATA_TAI_CHINH_TEST" / "output" / "local-ai-review"
            / "rank-100-v3-clean-trained" / "V1" / "dataset.csv")


class Lifecycle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        os.environ["LOCAL_AI_DATA_DIR"] = cls.tmp
        os.environ["LOCAL_AI_SERVICE_TOKEN"] = "test-token-123"
        from lab import settings
        importlib.reload(settings)
        from lab import store
        importlib.reload(store)
        store.init()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)
        os.environ.pop("LOCAL_AI_DATA_DIR", None)
        os.environ.pop("LOCAL_AI_SERVICE_TOKEN", None)

    def register(self):
        from lab import data_pipeline, store
        path = Path(self.tmp) / "ds.csv"
        shutil.copy(EVIDENCE, path)
        did = store.new_id()
        store.insert("datasets", id=did, name="v1", snapshot_id="x", frequency="quarter", financial=0,
                     business_date="2026-11-19", path=str(path), sha256=data_pipeline.sha(path), summary={},
                     created_at=store.now())
        return did

    @unittest.skipUnless(EVIDENCE.exists(), "rank-v3 evidence not available")
    def test_experiment_train_publish_rollback(self):
        from lab import lifecycle, store
        did = self.register()
        e1 = lifecycle.run_experiment(did, dict(retrospective_end="2026-09-30", workers=3), log=lambda *_: None)
        self.assertEqual(store.get("experiments", e1)["result"]["selected"], "FACTOR_COMPOSITE")
        e2 = lifecycle.run_experiment(did, dict(split=dict(strategy="rolling_window", parameters=dict(window_months=36)),
                                                workers=3), log=lambda *_: None)
        self.assertIn(store.get("experiments", e2)["status"], ("COMPLETE_RESEARCH", "BLOCKED_INSUFFICIENT_DEVELOPMENT_ORIGINS"))
        m1 = lifecycle.train(e1, log=lambda *_: None)
        m2 = lifecycle.train(e1, role="challenger", log=lambda *_: None)
        pred = store.find("predictions", "model_id=?", (m1,))[0]["payload"]
        self.assertEqual(pred["model"], "FACTOR_COMPOSITE")
        self.assertEqual(pred["universe_size"], len(pred["results"]))
        with self.assertRaises(ValueError):
            lifecycle.publish(m1, "")
        lifecycle.publish(m1, "Phát hành thử nghiệm")
        lifecycle.publish(m2, "Phát hành challenger để thử rollback")
        self.assertEqual(store.get("models", m1)["status"], "SUPERSEDED")
        lifecycle.rollback("quarter", "Quay lại composite")
        self.assertEqual(store.get("models", m1)["status"], "ACTIVE")
        self.assertEqual(store.get("models", m2)["status"], "ROLLED_BACK")
        self.assertEqual(len(lifecycle.active_predictions("quarter")), 1)
        from fastapi.testclient import TestClient
        from lab import api
        importlib.reload(api)
        pub = TestClient(api.app).get("/api/public/rankings/active")
        self.assertEqual(pub.status_code, 200)
        body = pub.json()
        self.assertTrue(body["research_only"])
        self.assertEqual(len(body["items"]), 1)
        self.assertFalse(body["items"][0]["production_eligible"])
        self.assertEqual(body["items"][0]["model_id"], m1)

    def test_api_requires_token(self):
        from fastapi.testclient import TestClient
        from lab import api
        importlib.reload(api)
        client = TestClient(api.app)
        self.assertEqual(client.get("/api/health").status_code, 200)
        self.assertEqual(client.get("/api/jobs").status_code, 401)
        self.assertEqual(client.get("/api/jobs", headers={"Authorization": "Bearer wrong"}).status_code, 401)
        ok = client.get("/api/options", headers={"Authorization": "Bearer test-token-123"})
        self.assertEqual(ok.status_code, 200)
        self.assertIn("walk_forward", ok.json()["split_strategies"])
        bad = client.post("/api/experiments", headers={"Authorization": "Bearer test-token-123"},
                          json=dict(dataset_id="missing", config={}))
        self.assertEqual(bad.status_code, 404)

    @unittest.skipUnless(EVIDENCE.exists(), "rank-v3 evidence not available")
    def test_monthly_target_end_estimates_63_sessions_for_issued_and_public_feed(self):
        from lab import data_pipeline, lifecycle, store
        src = pd.read_csv(EVIDENCE)
        latest_cutoff = src["cutoff"].max()
        shifted = src.copy()
        shifted["cutoff"] = shifted["cutoff"].replace(latest_cutoff, "2026-10-31")
        shifted.loc[shifted["cutoff"] == "2026-10-31", "origin_price_date"] = "2026-10-30"
        shifted["sample_id"] = shifted["ticker"] + ":" + shifted["cutoff"]

        path = Path(self.tmp) / "monthly_ds.csv"
        shifted.to_csv(path, index=False)
        did_bday = store.new_id()
        store.insert("datasets", id=did_bday, name="v2-bday", snapshot_id="x", frequency="month", financial=0,
                     business_date="2026-11-27", path=str(path), sha256=data_pipeline.sha(path), summary={},
                     created_at=store.now())

        # Case 1: no snapshot 02_prices.csv -> pure 63rd business day after 2026-10-31 (= 2027-01-27)
        exp_id = lifecycle.run_experiment(
            did_bday, dict(retrospective_end="2026-09-30", workers=2), log=lambda *_: None
        )
        mid = lifecycle.train(exp_id, log=lambda *_: None)
        pred = store.find("predictions", "model_id=?", (mid,))[0]["payload"]
        expected_bday = str(pd.bdate_range(start="2026-11-01", periods=63)[-1].date())
        self.assertEqual(expected_bday, "2027-01-27")
        self.assertEqual(pred["cutoff"], "2026-10-31")
        self.assertEqual(pred["target_end"], expected_bday)
        self.assertTrue(pred["target_end_estimated"])
        self.assertEqual(pred["horizon_sessions"], 63)

        lifecycle.publish(mid, "Test monthly 63 sessions public feed")
        from fastapi.testclient import TestClient
        from lab import api
        importlib.reload(api)
        pub = TestClient(api.app).get("/api/public/rankings/active?frequency=month")
        self.assertEqual(pub.status_code, 200)
        item = pub.json()["items"][0]
        self.assertEqual(item["target_end"], expected_bday)
        self.assertTrue(item["target_end_estimated"])
        self.assertEqual(item["horizon_sessions"], 63)

        # Case 2: snapshot 02_prices.csv provides known post-cutoff dates + bdate_range remainder
        snap_id = store.new_id()
        snap_root = Path(self.tmp) / "snap_sessions"
        (snap_root / "snapshot").mkdir(parents=True)
        known_dates = pd.bdate_range(start="2026-11-02", periods=10)
        # Skip one mid-week date (simulated exchange holiday) to confirm real calendar dates are used
        cal_dates = [d for i, d in enumerate(known_dates) if i != 4]
        pd.DataFrame({"trading_date": [str(d.date()) for d in cal_dates]}).to_csv(
            snap_root / "snapshot" / "02_prices.csv", index=False
        )
        store.insert("snapshots", id=snap_id, path=str(snap_root), snapshot_time="2026-11-16T00:00:00+07:00",
                     manifest_sha256="abc", readiness={}, created_at=store.now())
        did_snap = store.new_id()
        store.insert("datasets", id=did_snap, name="v2-snap", snapshot_id=snap_id, frequency="month", financial=0,
                     business_date="2026-11-27", path=str(path), sha256=data_pipeline.sha(path), summary={},
                     created_at=store.now())
        exp2 = lifecycle.run_experiment(
            did_snap, dict(retrospective_end="2026-09-30", workers=2), log=lambda *_: None
        )
        mid2 = lifecycle.train(exp2, log=lambda *_: None)
        pred2 = store.find("predictions", "model_id=?", (mid2,))[0]["payload"]
        expected_with_holiday = str(pd.bdate_range(start=pd.Timestamp(cal_dates[-1]) + pd.Timedelta(days=1), periods=63 - len(cal_dates))[-1].date())
        self.assertEqual(pred2["target_end"], expected_with_holiday)
        self.assertNotEqual(pred2["target_end"], expected_bday)
        self.assertTrue(pred2["target_end_estimated"])
        self.assertEqual(pred2["horizon_sessions"], 63)

    @unittest.skipUnless((Path(__file__).resolve().parents[1] / "report" / "generate_figures.py").exists(),
                         "report scripts omitted in slim pipeline repo")
    def test_report_generate_figures_cli_args(self):
        import sys
        report_dir = Path(__file__).resolve().parents[1] / "report"
        sys.path.insert(0, str(report_dir))
        try:
            import generate_figures
            ns = generate_figures.parse_args([])
            self.assertEqual(ns.v1, "1a682100bae04703")
            self.assertEqual(ns.v2, "b1bab595843245a9")
            self.assertEqual(ns.v3, "653864c8150e4668")
            custom = generate_figures.parse_args(["--v1", "2e75383d96444cc5", "--v2", "c2aec37cded14cd4", "--v3", "71f1fd22532a4282"])
            self.assertEqual((custom.v1, custom.v2, custom.v3), ("2e75383d96444cc5", "c2aec37cded14cd4", "71f1fd22532a4282"))
        finally:
            if str(report_dir) in sys.path:
                sys.path.remove(str(report_dir))


if __name__ == "__main__":
    unittest.main()
