"""Operational tests (P1-1 & P1-2): scheduler_tick idempotency, no auto-publish, universal cancellation,
job timeouts, AUTO notifications, retention cleanup protection, and forward evaluation statuses."""
import importlib
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import pandas as pd


class OpsAndMaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._prev_data = os.environ.get("LOCAL_AI_DATA_DIR")
        self._prev_tok = os.environ.get("LOCAL_AI_SERVICE_TOKEN")
        os.environ["LOCAL_AI_DATA_DIR"] = self.tmp
        os.environ["LOCAL_AI_SERVICE_TOKEN"] = "ops-test-token-123"
        from lab import api, data_pipeline, jobs, lifecycle, maintenance, settings, store
        for mod in (settings, store, data_pipeline, lifecycle, maintenance, jobs, api):
            importlib.reload(mod)
        store.init()
        self.settings = settings
        self.store = store
        self.data_pipeline = data_pipeline
        self.lifecycle = lifecycle
        self.maintenance = maintenance
        self.jobs = jobs
        self.api = api

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        for key, prev in (("LOCAL_AI_DATA_DIR", self._prev_data), ("LOCAL_AI_SERVICE_TOKEN", self._prev_tok)):
            if prev is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = prev

    def test_backend_serves_health_without_a_separate_ui(self):
        from fastapi.testclient import TestClient
        client = TestClient(self.api.app)
        self.assertEqual(client.get("/api/health").status_code, 200)
        for path in ("/", "/static/app.js", "/static/styles.css"):
            self.assertEqual(client.get(path).status_code, 404)

    def test_manual_fill_configuration_is_explicit_and_requires_both_credentials(self):
        from fastapi.testclient import TestClient
        client = TestClient(self.api.app)
        headers = {"Authorization": "Bearer ops-test-token-123"}
        for username, password, configured in (
            ("", "", False), ("fixture-user", "", False), ("", "fixture-password", False),
            (" ", "fixture-password", False), ("fixture-user", " ", False),
            ("fixture-user", "fixture-password", True),
        ):
            with self.subTest(configured=configured, username=bool(username.strip()), password=bool(password.strip())):
                with mock.patch.dict(os.environ, {"LOCAL_AI_BACKEND_USERNAME": username,
                                                  "LOCAL_AI_BACKEND_PASSWORD": password}), \
                     mock.patch("lab.backend.Backend.health", return_value={"status": "UP"}), \
                     mock.patch("lab.backend.Backend.login") as login, \
                     mock.patch("lab.jobs.submit", return_value="fixture-job") as submit:
                    result = client.get("/api/overview", headers=headers)
                    self.assertEqual(result.status_code, 200)
                    info = result.json()["backend"]
                    self.assertIs(info["credentials_configured"], configured)
                    self.assertEqual(info["status"], "UP")
                    expected = "CREDENTIALS_CONFIGURED_NOT_VERIFIED" if configured else "DISABLED_MISSING_CREDENTIALS"
                    self.assertEqual(info["manual_fill_status"], expected)
                    result = client.post("/api/fill", headers=headers, json={"apply": True})
                    self.assertEqual(result.status_code, 200 if configured else 503)
                    self.assertEqual(submit.call_count, int(configured))
                    result = client.post("/api/fill", headers=headers, json={"apply": False})
                    self.assertEqual(result.status_code, 200)
                    self.assertEqual(submit.call_count, int(configured) + 1)
                    login.assert_not_called()

    def test_admin_backup_restore_and_model_history(self):
        from fastapi.testclient import TestClient
        client = TestClient(self.api.app)
        mid = self.store.new_id()
        path = Path(self.tmp) / "models" / mid
        path.mkdir(parents=True)
        for name in ("model.joblib", "latest_features.csv", "issued.json"):
            (path / name).write_bytes(name.encode())
        artifact = dict(model_sha256=self.data_pipeline.sha(path / "model.joblib"),
                        input_sha256=self.data_pipeline.sha(path / "latest_features.csv"))
        (path / "artifact.json").write_text(json.dumps(artifact))
        self.store.insert("models", id=mid, path=str(path), method="baseline", status="TRAINED",
                          frequency="month", artifact=artifact)
        self.store.insert("predictions", id=self.store.new_id(), model_id=mid,
                          sha256=self.data_pipeline.sha(path / "issued.json"), payload={})
        url = "/api/models/" + mid
        reason = dict(reason="Review model", actor="operator")
        headers = {"Authorization": "Bearer ops-test-token-123"}
        def act(action):
            return client.post(url + "/" + action, headers=headers, json=reason)
        self.assertEqual(client.post(url + "/backup", json=reason).status_code, 401)
        self.assertEqual(act("backup").status_code, 200)
        self.assertIn(mid, self.maintenance._protected_graph()["prot_models"])
        (path / "model.joblib").write_bytes(b"damaged")
        self.assertEqual(act("restore").status_code, 200)
        self.assertEqual((path / "model.joblib").read_bytes(), b"model.joblib")
        self.assertEqual(self.store.get("models", mid)["status"], "TRAINED")
        with mock.patch.object(self.maintenance, "export_active_rankings"):
            self.assertEqual(act("publish").status_code, 200)
            self.assertEqual(act("restore").status_code, 400)
            self.assertEqual(act("disable").status_code, 200)
            self.assertEqual(act("publish").status_code, 200)
        events = client.get(url + "/details", headers=headers).json()["events"]
        self.assertEqual([e["action"] for e in events], ["PUBLISH","DISABLE","PUBLISH","RESTORE","BACKUP"])
        self.assertTrue(all(e["actor"] == "operator" for e in events))

    def test_canonical_builds_coalesce_and_survive_repeated_polls(self):
        self.store.kv_set("auto", dict(enabled=True, mode="canonical"))
        receipt = {"batches": 2, "latest": date(2026, 12, 1)}
        with mock.patch.object(self.jobs.db, "query", return_value=[receipt]):
            first = self.jobs.scheduler_tick()
            self.assertIsNone(self.jobs.scheduler_tick())
            self.store.update("jobs", first, status="SUCCEEDED")
            self.assertEqual(first, self.jobs.scheduler_tick())
            receipt["batches"] += 1
            self.assertNotEqual(first, self.jobs.scheduler_tick())
        self.assertEqual(len(self.store.find("jobs")), 2)
        self.assertFalse(self.store.find("models"))

    def test_scheduler_tick_idempotency_and_no_auto_publish(self):
        # Disabled by default
        self.assertIsNone(self.jobs.scheduler_tick(date(2026, 12, 5)))
        self.store.kv_set("auto", dict(enabled=True, fill_data=False, train=True, interval_minutes=60))
        # Too early in the month (2026-12-01 < 2026-11-30 + 3 days)
        self.assertIsNone(self.jobs.scheduler_tick(date(2026, 12, 1)))
        self.assertIsNone(self.jobs.scheduler_tick(date(2026, 12, 2)))
        # Eligible day -> queues exactly one AUTO pipeline job
        jid1 = self.jobs.scheduler_tick(date(2026, 12, 3))
        jid2 = self.jobs.scheduler_tick(date(2026, 12, 10))
        self.assertIsNotNone(jid1)
        self.assertEqual(jid1, jid2)
        all_jobs = self.store.find("jobs")
        self.assertEqual(len(all_jobs), 1)
        self.assertEqual(all_jobs[0]["trigger"], "AUTO")
        self.assertEqual(all_jobs[0]["kind"], "market_suite")
        # Seed a dummy ACTIVE model and confirm AUTO job completion notification & no auto-publish
        self.store.insert("models", id="active1", experiment_id="e0", dataset_id="d0", method="FACTOR_COMPOSITE",
                          frequency="quarter", status="ACTIVE", path=str(Path(self.tmp) / "models" / "active1"),
                          artifact={}, created_at=self.store.now(), published_at=self.store.now(), publish_reason="manual")
        with mock.patch.dict(self.jobs.HANDLERS, {"market_suite": lambda p, j, log, c=None, d=None: dict(version=j, tasks=[])}):
            self.jobs.execute_job(jid1)
        self.assertEqual(self.store.get("jobs", jid1)["status"], "SUCCEEDED")
        self.assertEqual(self.store.get("models", "active1")["status"], "ACTIVE")
        notices = self.jobs.auto_notifications(unread_only=True)
        self.assertEqual(len(notices), 1)
        self.assertEqual(notices[0]["job_id"], jid1)
        self.assertEqual(notices[0]["watermark"], "2026-11-30")

    def test_pipeline_missing_labels_is_failed_with_experiment_evidence(self):
        from fastapi.testclient import TestClient
        from lab import engine
        panel = pd.DataFrame([{"ticker": "FIX", "cutoff": pd.Timestamp("2024-03-31"),
                               "target_end": pd.NaT, "label_available_at": pd.NaT, "label_relative": float("nan"),
                               **{name: 1.0 for name in engine.MARKET_FEATURES}}])
        self.store.kv_set("pipeline_config", [dict(name="synthetic-no-labels", frequency="quarter", financial=False,
                                                  config=dict(feature_set="market_rank"))])
        headers = {"Authorization": "Bearer ops-test-token-123"}
        client = TestClient(self.api.app)
        response = client.post("/api/pipeline", headers=headers, json={"reason": "Isolated test", "train": True})
        self.assertEqual(response.status_code, 200)
        jid = response.json()["job_id"]
        with mock.patch.object(self.jobs, "_readiness", return_value=({"ready_to_train": True, "through": "2024-06-30"}, {})), \
             mock.patch.object(self.data_pipeline, "snapshot", return_value="fixture-snapshot"), \
             mock.patch.object(self.data_pipeline, "build_dataset", return_value="fixture-dataset"), \
             mock.patch.object(self.data_pipeline, "load", return_value=({"frequency": "quarter", "name": "fixture", "sha256": "fixture"}, panel)), \
             mock.patch.object(self.lifecycle, "train") as train, \
             mock.patch.object(engine.GridSearchCV, "fit") as grid_fit:
            self.jobs.execute_job(jid)
            train.assert_not_called()
            grid_fit.assert_not_called()
        job = client.get(f"/api/jobs/{jid}", headers=headers).json()
        exp = self.store.find("experiments")[0]
        self.assertEqual(job["status"], "FAILED")
        self.assertEqual(job["error"], "BLOCKED_PIPELINE_EXPERIMENTS")
        self.assertEqual(job["result"]["snapshot_id"], "fixture-snapshot")
        self.assertEqual(job["result"]["runs"], [dict(name="synthetic-no-labels", dataset_id="fixture-dataset",
                                                    experiment_id=exp["id"], experiment_status="BLOCKED_INSUFFICIENT_DEVELOPMENT_ORIGINS",
                                                    reason="BLOCKED_INSUFFICIENT_DEVELOPMENT_ORIGINS")])
        self.assertEqual(exp["result"]["folds"], 0)
        self.assertEqual(self.store.find("models"), [])
        self.assertEqual(self.store.find("predictions"), [])
        self.assertEqual(client.get("/api/public/rankings/active").json()["items"], [])
        # A blocked job does not prevent the following job from finishing.
        following = self.jobs.submit("readiness")
        with mock.patch.dict(self.jobs.HANDLERS, {"readiness": lambda *a: dict(ok=True)}):
            self.jobs.execute_job(following)
        self.assertEqual(self.store.get("jobs", following)["status"], "SUCCEEDED")

    def test_pipeline_mixed_experiments_preserves_ready_result(self):
        self.store.kv_set("pipeline_config", [dict(name="ready", frequency="quarter", financial=False, config={}),
                                              dict(name="blocked", frequency="quarter", financial=False, config={})])
        def experiment(did, *args, **kwargs):
            status = "COMPLETE_RESEARCH" if did == "ready-ds" else "BLOCKED_FEATURES_NOT_IN_DATASET"
            eid = self.store.new_id()
            self.store.insert("experiments", id=eid, dataset_id=did, status=status)
            return eid
        jid = self.jobs.submit("pipeline", dict(train=True))
        with mock.patch.object(self.jobs, "_readiness", return_value=({"ready_to_train": True, "through": "2024-06-30"}, {})), \
             mock.patch.object(self.data_pipeline, "snapshot", return_value="fixture-snapshot"), \
             mock.patch.object(self.data_pipeline, "build_dataset", side_effect=["ready-ds", "blocked-ds"]), \
             mock.patch.object(self.lifecycle, "run_experiment", side_effect=experiment), \
             mock.patch.object(self.lifecycle, "train", return_value="fixture-model") as train:
            self.jobs.execute_job(jid)
            train.assert_called_once()
        job = self.store.get("jobs", jid)
        runs = job["result"]["runs"]
        self.assertEqual(job["status"], "FAILED")
        self.assertEqual(runs[0]["experiment_status"], "COMPLETE_RESEARCH")
        self.assertEqual(runs[0]["model_id"], "fixture-model")
        self.assertEqual(runs[1]["reason"], "BLOCKED_FEATURES_NOT_IN_DATASET")
        self.assertNotIn("model_id", runs[1])
        # Without blocked experiments, the ordinary success contract remains intact.
        self.store.kv_set("pipeline_config", [dict(name="ready", frequency="quarter", financial=False, config={})])
        healthy = self.jobs.submit("pipeline", dict(train=False))
        with mock.patch.object(self.jobs, "_readiness", return_value=({"ready_to_train": True, "through": "2024-06-30"}, {})), \
             mock.patch.object(self.data_pipeline, "snapshot", return_value="fixture-snapshot"), \
             mock.patch.object(self.data_pipeline, "build_dataset", return_value="ready-ds"), \
             mock.patch.object(self.lifecycle, "run_experiment", side_effect=experiment), \
             mock.patch.object(self.lifecycle, "train") as train:
            self.jobs.execute_job(healthy)
            train.assert_not_called()
        self.assertEqual(self.store.get("jobs", healthy)["status"], "SUCCEEDED")

    def test_cancel_queued_running_and_subprocess_and_timeout(self):
        # 1. Cancel while QUEUED -> skipped with CANCELLED status
        ran = dict(called=False)
        jid_q = self.jobs.submit("readiness", {})
        self.store.kv_set(f"cancel:{jid_q}", True)
        with mock.patch.dict(self.jobs.HANDLERS, {"readiness": lambda *a: ran.update(called=True)}):
            self.jobs.execute_job(jid_q)
        self.assertFalse(ran["called"])
        self.assertEqual(self.store.get("jobs", jid_q)["status"], "CANCELLED")

        # 2. Cancel on terminal job via HTTP API returns 409
        from fastapi.testclient import TestClient
        client = TestClient(self.api.app)
        headers = {"Authorization": "Bearer ops-test-token-123"}
        resp = client.post(f"/api/jobs/{jid_q}/cancel", headers=headers)
        self.assertEqual(resp.status_code, 409)

        # 3. Subprocess cancellation terminates child cleanly
        logf = Path(self.tmp) / "sub.log"
        with self.assertRaises(self.store.Cancelled):
            self.data_pipeline.run([sys.executable, "-c", "import time; time.sleep(10)"], logf,
                                   cancelled=lambda: True)

        # 4. Job timeout marks TIMED_OUT
        jid_t = self.jobs.submit("snapshot", dict(timeout_seconds=10))
        with mock.patch.object(self.jobs, "_deadline_for", return_value=time.monotonic() - 1):
            with self.assertRaises(self.store.JobTimeout):
                self.store.check_interrupt(None, time.monotonic() - 1)
            self.jobs.execute_job(jid_t)
        self.assertEqual(self.store.get("jobs", jid_t)["status"], "TIMED_OUT")

    def test_notifications_api_ack(self):
        from fastapi.testclient import TestClient
        jid = self.jobs.submit("readiness", dict(watermark="2026-11-30"), trigger="AUTO", reason="auto test")
        with mock.patch.dict(self.jobs.HANDLERS, {"readiness": lambda *a: dict(ok=True)}):
            self.jobs.execute_job(jid)
        client = TestClient(self.api.app)
        headers = {"Authorization": "Bearer ops-test-token-123"}
        with mock.patch("lab.backend.Backend.health", return_value={"status": "UP"}):
            ov = client.get("/api/overview", headers=headers).json()
        self.assertEqual(ov["unread_notifications"], 1)
        ack = client.post("/api/notifications/ack", headers=headers)
        self.assertEqual(ack.status_code, 200)
        with mock.patch("lab.backend.Backend.health", return_value={"status": "UP"}):
            ov2 = client.get("/api/overview", headers=headers).json()
        self.assertEqual(ov2["unread_notifications"], 0)

    def test_retention_cleanup_protects_active_rollback_and_forward(self):
        base = Path(self.tmp)
        for sid in ("s_old", "s_pub_prev", "s_active", "s_fw", "s_new"):
            p = base / "snapshots" / sid
            p.mkdir(parents=True)
            (p / "data.csv").write_text("x" * 1000, encoding="utf-8")
            self.store.insert("snapshots", id=sid, path=str(p), snapshot_time="2026-11-01",
                              manifest_sha256="sha", readiness={}, created_at=self.store.now())

        for did, sid in (("d_old", "s_old"), ("d_pub_prev", "s_pub_prev"), ("d_active", "s_active"),
                         ("d_fw", "s_fw"), ("d_new", "s_new")):
            p = base / "datasets" / did / "dataset.csv"
            p.parent.mkdir(parents=True)
            p.write_text("y" * 1000, encoding="utf-8")
            self.store.insert("datasets", id=did, name=did, snapshot_id=sid, frequency="quarter", financial=0,
                              business_date="2026-11-01", path=str(p), sha256="sha", summary={}, created_at=self.store.now())

        for eid, did in (("e_old", "d_old"), ("e_pub_prev", "d_pub_prev"), ("e_active", "d_active"), ("e_new", "d_new")):
            p = base / "experiments" / eid
            p.mkdir(parents=True)
            (p / "result.json").write_text("{}", encoding="utf-8")
            self.store.insert("experiments", id=eid, dataset_id=did, config={}, config_sha256="sha",
                              status="COMPLETE_RESEARCH", result={}, path=str(p), created_at=self.store.now())

        for mid, eid, did, st, pub in (
            ("m_old", "e_old", "d_old", "TRAINED", None),
            ("m_pub_prev", "e_pub_prev", "d_pub_prev", "SUPERSEDED", "2026-11-01"),
            ("m_active", "e_active", "d_active", "ACTIVE", "2026-11-02"),
            ("m_new", "e_new", "d_new", "TRAINED", None),
        ):
            p = base / "models" / mid
            p.mkdir(parents=True)
            (p / "model.joblib").write_text("z" * 1000, encoding="utf-8")
            self.store.insert("models", id=mid, experiment_id=eid, dataset_id=did, method="FACTOR_COMPOSITE",
                              frequency="quarter", status=st, path=str(p), artifact={},
                              created_at=self.store.now(), published_at=pub, publish_reason="r" if pub else None)

        self.store.insert("predictions", id="p_active", model_id="m_active", cutoff="2026-09-30",
                          target_end="2026-12-31", timing="PARTIAL", issued_at="2026-10-01", payload={}, sha256="sha")
        self.store.insert("forward_results", id="fw1", prediction_id="p_active", status="REALIZED_RESEARCH",
                          metrics={}, observed_dataset_id="d_fw", created_at=self.store.now())

        for idx, jid in enumerate(("j1", "j2", "j3")):
            self.store.insert("jobs", id=jid, kind="fill_data", status="SUCCEEDED", params={}, trigger="MANUAL",
                              created_at=self.store.now())
            (base / "jobs").mkdir(exist_ok=True)
            (base / "fill").mkdir(exist_ok=True)
            (base / "jobs" / f"{jid}.log").write_text("log" * 100, encoding="utf-8")
            (base / "fill" / f"{jid}.json").write_text("[]", encoding="utf-8")

        dry = self.maintenance.cleanup_data(keep=1, keep_logs=1, dry_run=True)
        self.assertTrue(dry["dry_run"])
        self.assertGreater(dry["reclaim_bytes"], 0)
        self.assertTrue((base / "models" / "m_old").exists())

        res = self.maintenance.cleanup_data(keep=1, keep_logs=1, dry_run=False)
        self.assertFalse(res["dry_run"])
        # Protected forever: m_active, m_pub_prev (rollback), d_fw (forward observed), plus newest 1 (m_new/s_new)
        for keep_mid in ("m_active", "m_pub_prev", "m_new"):
            self.assertIsNotNone(self.store.get("models", keep_mid))
            self.assertTrue((base / "models" / keep_mid).exists())
        self.assertIsNotNone(self.store.get("datasets", "d_fw"))
        self.assertIsNotNone(self.store.get("snapshots", "s_fw"))
        # Unprotected old items are gone
        self.assertIsNone(self.store.get("models", "m_old"))
        self.assertFalse((base / "models" / "m_old").exists())
        self.assertIsNone(self.store.get("snapshots", "s_old"))
        self.assertFalse((base / "snapshots" / "s_old").exists())
        self.assertFalse((base / "jobs" / "j1.log").exists())
        self.assertTrue((base / "jobs" / "j3.log").exists())

    def test_forward_statuses_and_guards(self):
        # Create frozen model & prediction with matured cutoff 2025-03-31 -> target_end 2025-06-30
        tickers = [f"T{i:02d}" for i in range(10)]
        import hashlib
        uhash = hashlib.sha256("|".join(sorted(tickers)).encode()).hexdigest()
        mpath = Path(self.tmp) / "models" / "m_fw"
        mpath.mkdir(parents=True)
        pd.DataFrame([dict(ticker=t, provider="VNDIRECT") for t in tickers]).to_csv(
            mpath / "latest_features.csv", index=False
        )
        self.store.insert("models", id="m_fw", experiment_id="e1", dataset_id="d1", method="FACTOR_COMPOSITE",
                          frequency="quarter", status="ACTIVE", path=str(mpath), artifact={}, created_at=self.store.now())
        results = [dict(ticker=t, score=(i + 1) / 10.0, rank_percentile=(i + 1) / 10.0, bucket="MIDDLE")
                   for i, t in enumerate(tickers)]
        self.store.insert("predictions", id="pred_matured", model_id="m_fw", cutoff="2025-03-31",
                          target_end="2025-06-30", timing="FULL_HORIZON_RESEARCH", issued_at="2025-04-01",
                          payload=dict(cutoff="2025-03-31", target_end="2025-06-30", model="FACTOR_COMPOSITE",
                                       universe_hash=uhash, universe_size=10, results=results),
                          sha256="sha")
        self.store.insert("predictions", id="pred_future", model_id="m_fw", cutoff="2027-03-31",
                          target_end="2027-06-30", timing="FULL_HORIZON_RESEARCH", issued_at="2027-04-01",
                          payload=dict(cutoff="2027-03-31", target_end="2027-06-30", model="FACTOR_COMPOSITE",
                                       universe_hash=uhash, universe_size=10, results=results),
                          sha256="sha")

        # 1. Frequency mismatch rejected
        ds_m = Path(self.tmp) / "ds_month.csv"
        pd.DataFrame([dict(sample_id="x", cutoff="2025-03-31", target_end="2025-06-30",
                           label_available_at="2025-06-30", ticker="T00", provider="VNDIRECT",
                           universe_hash=uhash, label_relative=1, actual_return=0.1)]).to_csv(ds_m, index=False)
        self.store.insert("datasets", id="ds_month", name="m", snapshot_id="s", frequency="month", financial=0,
                          business_date="2026-11-01", path=str(ds_m), sha256=self.data_pipeline.sha(ds_m),
                          summary={}, created_at=self.store.now())
        with self.assertRaises(ValueError):
            self.lifecycle.forward("pred_matured", "ds_month")

        # 2. One-class realized cohort handled gracefully (REALIZED_ONE_CLASS, not roc_auc_score crash)
        ds_one = Path(self.tmp) / "ds_one.csv"
        pd.DataFrame([dict(sample_id=f"{t}:2025-03-31", cutoff="2025-03-31", target_end="2025-06-30",
                           label_available_at="2025-06-30", ticker=t, provider="VNDIRECT",
                           universe_hash=uhash, label_relative=1, actual_return=0.05)
                      for t in tickers]).to_csv(ds_one, index=False)
        self.store.insert("datasets", id="ds_one", name="q1", snapshot_id="s", frequency="quarter", financial=0,
                          business_date="2026-11-01", path=str(ds_one), sha256=self.data_pipeline.sha(ds_one),
                          summary={}, created_at=self.store.now())
        self.assertEqual(self.lifecycle.forward("pred_matured", "ds_one")["status"], "REALIZED_ONE_CLASS")

        # 3. Normal REALIZED_RESEARCH returns metrics
        ds_ok = Path(self.tmp) / "ds_ok.csv"
        pd.DataFrame([dict(sample_id=f"{t}:2025-03-31", cutoff="2025-03-31", target_end="2025-06-30",
                           label_available_at="2025-06-30", ticker=t, provider="VNDIRECT",
                           universe_hash=uhash, label_relative=1 if i >= 5 else 0, actual_return=(i - 4.5) * 0.02)
                      for i, t in enumerate(tickers)]).to_csv(ds_ok, index=False)
        self.store.insert("datasets", id="ds_ok", name="q_ok", snapshot_id="s", frequency="quarter", financial=0,
                          business_date="2026-11-01", path=str(ds_ok), sha256=self.data_pipeline.sha(ds_ok),
                          summary={}, created_at=self.store.now())
        fw_ok = self.lifecycle.forward("pred_matured", "ds_ok")
        self.assertEqual(fw_ok["status"], "REALIZED_RESEARCH")
        self.assertGreater(fw_ok["metrics"]["rank_ic"], 0.9)
        self.assertGreater(fw_ok["metrics"]["auc"], 0.9)

        # 4. Future target_end stays PENDING_TARGET_MATURITY
        self.assertEqual(self.lifecycle.forward("pred_future", "ds_ok")["status"], "PENDING_TARGET_MATURITY")


if __name__ == "__main__":
    unittest.main()
