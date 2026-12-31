"""Temporal split, gates, reproducibility, integrity and rollback on SYNTHETIC panels in temporary stores.

The numbers produced here only prove mechanics; they say nothing about real market accuracy.
"""
import hashlib
import importlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

GRID = dict(Logistic={"model__C": [.1, 1]})


def rank_panel(periods=34, tickers=30, last="2026-09-30", seed=5):
    from lab import engine
    rng = np.random.default_rng(seed)
    cutoffs = pd.date_range(end=last, periods=periods, freq="QE")
    universe = hashlib.sha256("|".join(f"T{i:02}" for i in range(tickers)).encode()).hexdigest()
    rows = []
    for cutoff in cutoffs:
        x = rng.normal(size=(tickers, len(engine.RAW_FEATURES)))
        ret = .05 * x[:, 0] + rng.normal(scale=.1, size=tickers)
        end = cutoff + pd.offsets.QuarterEnd()
        matured = end <= pd.Timestamp(last)
        for i in range(tickers):
            rows.append(dict(sample_id=f"T{i:02}:{cutoff.date()}", ticker=f"T{i:02}", cutoff=cutoff, target_end=end if matured else pd.NaT,
                             label_available_at=end if matured else pd.NaT, actual_return=ret[i] if matured else np.nan,
                             label_relative=float(ret[i] > np.median(ret)) if matured else np.nan,
                             feature_version="synthetic", universe_hash=universe, universe_size=tickers, input_hash="0" * 64,
                             **dict(zip(engine.RAW_FEATURES, x[i]))))
    panel = pd.DataFrame(rows)
    for name in engine.RAW_FEATURES:
        panel[name + "_rk"] = panel.groupby("cutoff")[name].rank(pct=True)
    return panel


class TrainingGuarantees(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        env = mock.patch.dict(os.environ, {"LOCAL_AI_DATA_DIR": self.tmp, "LOCAL_AI_SERVICE_TOKEN": "guarantee-token"})
        env.start()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(env.stop)
        from lab import api, data_pipeline, engine, jobs, lifecycle, maintenance, market_suite, settings, store
        for module in (settings, store, data_pipeline, engine, lifecycle, maintenance, market_suite, jobs, api):
            importlib.reload(module)
        store.init()
        self.store, self.pipeline, self.engine = store, data_pipeline, engine
        self.lifecycle, self.jobs, self.market, self.api = lifecycle, jobs, market_suite, api

    def client(self):
        from fastapi.testclient import TestClient
        return TestClient(self.api.app, headers={"Authorization": "Bearer guarantee-token"}, raise_server_exceptions=False)

    def dataset(self, panel):
        did = self.store.new_id()
        path = Path(self.tmp) / f"{did}.csv"
        panel.to_csv(path, index=False)
        self.store.insert("datasets", id=did, name="synthetic", snapshot_id=None, frequency="quarter", financial=0,
                          business_date="2026-12-31", path=str(path), sha256=self.pipeline.sha(path), summary={},
                          created_at=self.store.now())
        return did

    def experiment(self, did, **config):
        eid = self.lifecycle.run_experiment(did, dict(algorithms=GRID, workers=1, **config), log=lambda *_: None)
        return self.store.get("experiments", eid)

    def model(self, exp, role="challenger"):
        return self.store.get("models", self.lifecycle.train(exp["id"], role, log=lambda *_: None))

    # --- temporal protocol -------------------------------------------------------------------------------------
    def test_every_fit_is_older_than_its_origin_and_holdout_is_disjoint(self):
        exp = self.experiment(self.dataset(rank_panel()))
        self.assertEqual(exp["status"], "COMPLETE_RESEARCH")
        folder = Path(exp["path"])
        audit = pd.read_csv(folder / "fit_audit.csv")
        self.assertTrue((audit.max_label < audit.cutoff).all())
        self.assertTrue((audit.train_end < audit.cutoff).all())
        development, holdout = (pd.read_csv(folder / f"{s}.csv") for s in ("development", "retrospective"))
        self.assertFalse(set(development.sample_id) & set(holdout.sample_id))
        self.assertGreater(holdout.cutoff.min(), exp["config"]["development_end"])
        result = exp["result"]
        self.assertIn(result["baseline"], self.engine.BASELINES)
        # The reported metric is recomputable from the stored predictions.
        rows = holdout[holdout.method == result["baseline"]]
        self.assertAlmostEqual(result["retrospective"][result["baseline"]]["ba"],
                               self.pipeline.vendor.summarize(rows, False)["ba"], places=12)

    def test_holdout_and_future_rows_cannot_change_selection_or_past_predictions(self):
        panel = rank_panel()
        altered = panel.copy()
        future = altered.target_end.isna() | altered.target_end.gt(pd.Timestamp("2024-06-30"))
        altered.loc[future & altered.label_relative.notna(), "label_relative"] = \
            1 - altered.loc[future & altered.label_relative.notna(), "label_relative"]
        for name in self.engine.RAW_FEATURES + self.engine.MARKET_FEATURES:
            altered.loc[future, name] = altered.loc[future, name] * 1000 + 7
        a, b = (self.experiment(self.dataset(p)) for p in (panel, altered))
        for key in ("selected", "baseline", "challenger", "params", "gate", "development"):
            self.assertEqual(a["result"][key], b["result"][key], key)
        pd.testing.assert_frame_equal(*(pd.read_csv(Path(e["path"]) / "development.csv") for e in (a, b)))

    def test_imputer_and_scaler_are_fitted_on_training_rows_only(self):
        panel = rank_panel()
        train = panel[panel.cutoff < "2022-01-01"]
        features = self.engine.MARKET_FEATURES
        pipe = self.engine.fit_model("Logistic", {"model__C": .1}, train, features, "label_relative")
        scaler = pipe.named_steps["features"].named_transformers_["numbers"].named_steps["scale"]
        np.testing.assert_allclose(scaler.mean_[:len(features)], train[features].mean().to_numpy())

    def test_same_config_twice_gives_same_hash_metrics_and_model(self):
        did = self.dataset(rank_panel())
        a, b = self.experiment(did), self.experiment(did)
        self.assertEqual(a["config_sha256"], b["config_sha256"])
        self.assertEqual(a["result"], b["result"])
        ma, mb = self.model(a), self.model(b)
        self.assertEqual(ma["artifact"]["model_sha256"], mb["artifact"]["model_sha256"])
        self.assertEqual(ma["artifact"]["input_sha256"], mb["artifact"]["input_sha256"])

    # --- gates -------------------------------------------------------------------------------------------------
    def test_short_history_or_no_holdout_is_blocked_with_reason_and_no_model(self):
        for periods, last, reason in ((6, "2024-06-30", "BLOCKED_INSUFFICIENT_DEVELOPMENT_ORIGINS"),
                                      (30, "2024-06-30", "BLOCKED_NO_RETROSPECTIVE_ORIGINS")):
            exp = self.experiment(self.dataset(rank_panel(periods, last=last)))
            with self.subTest(reason=reason):
                self.assertEqual(exp["status"], reason)
                self.assertNotIn("development", exp["result"])
                with self.assertRaisesRegex(ValueError, "EXPERIMENT_NOT_COMPLETE"):
                    self.model(exp)
        self.assertEqual(self.store.find("models"), [])

    def test_final_fit_needs_the_same_minimum_history_as_the_folds(self):
        exp = self.experiment(self.dataset(rank_panel()))
        config = exp["config"]
        config["split"]["parameters"]["min_train_rows"] = 5000
        self.store.update("experiments", exp["id"], config=config)
        with self.assertRaisesRegex(ValueError, "INSUFFICIENT_FINAL_TRAIN_ROWS"):
            self.model(self.store.get("experiments", exp["id"]))
        self.assertEqual(self.store.find("models"), [])

    # --- activation / rollback ---------------------------------------------------------------------------------
    def test_publish_rollback_audit_and_damaged_model(self):
        client = self.client()
        exp = self.experiment(self.dataset(rank_panel()))
        a, b = self.model(exp, "baseline"), self.model(exp, "challenger")
        body = dict(reason="Synthetic release check", actor="admin-a")
        for model in (a, b):
            self.assertEqual(client.post(f"/api/models/{model['id']}/publish", json=body).status_code, 200)
        self.assertEqual([m["id"] for m in self.store.find("models", "status='ACTIVE'")], [b["id"]])
        self.assertEqual(client.post("/api/models/rollback", json=dict(body, frequency="quarter")).status_code, 200)
        self.assertEqual([m["id"] for m in self.store.find("models", "status='ACTIVE'")], [a["id"]])
        events = self.store.find("model_events", order="id")
        self.assertEqual([(e["model_id"], e["action"], e["actor"], e["artifact_sha256"]) for e in events],
                         [(m["id"], action, "admin-a", m["artifact"]["model_sha256"]) for m, action in
                          ((a, "PUBLISH"), (a, "SUPERSEDED"), (b, "PUBLISH"), (b, "ROLLED_BACK"), (a, "PUBLISH"))])
        public = client.get("/api/public/rankings/active").json()["items"][0]
        self.assertEqual((public["model_id"], public["research_only"], public["production_eligible"]), (a["id"], True, False))
        for damage in (lambda p: p.write_bytes(b"damaged"), lambda p: p.unlink()):
            damage(Path(b["path"]) / "model.joblib")
            response = client.post(f"/api/models/{b['id']}/publish", json=body)
            self.assertEqual((response.status_code, response.json()["detail"]), (400, "MODEL_INTEGRITY"))
            self.assertEqual([m["id"] for m in self.store.find("models", "status='ACTIVE'")], [a["id"]])

    # --- market suite ------------------------------------------------------------------------------------------
    def suite(self, version):
        """A copy of the bundled package registered as a finished training run."""
        package = Path(self.tmp) / "market-suite" / version / "runtime_package"
        shutil.copytree(self.market.package_path(self.market.BUNDLED), package)
        self.store.insert("jobs", id=version, kind="market_suite", status="SUCCEEDED", finished_at=self.store.now(),
                          result=dict(version=version, package_sha256=self.pipeline.sha(package / "registry.json")))
        return package

    def test_suite_registry_is_pinned_to_the_training_run(self):
        client = self.client()
        good, bad = "a" * 16, "b" * 16
        self.suite(good)
        package = self.suite(bad)
        body = dict(reason="Synthetic release check", actor="admin-a")
        self.assertEqual(client.post(f"/api/market-suite/{good}/publish", json=body).status_code, 200)
        # Rewriting a file together with its registry checksum must not pass as the trained package.
        summary = package / "models/direction_h1/summary.json"
        summary.write_text("{}")
        registry = json.loads((package / "registry.json").read_text(encoding="utf-8"))
        registry["runtime_files"]["models/direction_h1/summary.json"] = self.pipeline.sha(summary)
        (package / "registry.json").write_text(json.dumps(registry), encoding="utf-8")
        response = client.post(f"/api/market-suite/{bad}/publish", json=body)
        self.assertEqual((response.status_code, response.json()["detail"]), (400, "SUITE_PACKAGE_INTEGRITY"))
        self.assertEqual(client.get(f"/api/market-suite/{bad}/prediction/FPT").status_code, 400)
        self.assertEqual(self.store.kv_get("market_suite_active"), good)
        event = client.get(f"/api/market-suite/{good}/events").json()[0]
        self.assertEqual((event["action"], event["actor"]), ("PUBLISH", "admin-a"))
        self.assertEqual(len(event["artifact_sha256"]), 64)

    def test_unknown_symbol_or_missing_feature_gets_a_reason_and_no_score(self):
        client = self.client()
        version = "c" * 16
        package = self.suite(version)
        response = client.get(f"/api/market-suite/{version}/prediction/ZZZ")
        self.assertEqual(response.status_code, 400)
        self.assertRegex(response.json()["detail"], "[A-Z]+_[A-Z]+")
        self.assertNotIn("results", response.json())
        # Same package, re-registered consistently, but one model lost a required feature column.
        name = "models/direction_h1/latest_features.csv"
        contract = json.loads((package / "models/direction_h1/feature_contract.json").read_text(encoding="utf-8"))
        rows = pd.read_csv(package / name)
        ticker = rows.ticker.iloc[0]
        self.assertEqual(client.get(f"/api/market-suite/{version}/prediction/{ticker}").status_code, 200)
        rows.drop(columns=contract["features"][0]).to_csv(package / name, index=False)
        registry = json.loads((package / "registry.json").read_text(encoding="utf-8"))
        registry["runtime_files"][name] = self.pipeline.sha(package / name)
        (package / "registry.json").write_text(json.dumps(registry), encoding="utf-8")
        self.store.update("jobs", version, result=dict(version=version, package_sha256=self.pipeline.sha(package / "registry.json")))
        response = client.get(f"/api/market-suite/{version}/prediction/{ticker}")
        self.assertEqual(response.status_code, 400, response.text)
        self.assertEqual(response.json()["detail"], "SUITE_FEATURE_MISSING: " + contract["features"][0])
        self.assertNotIn("results", response.json())
        self.assertEqual([c["status"] for c in self.store.find("suite_calls", order="id")], ["FAILED", "SUCCEEDED", "FAILED"])

    def test_trainer_failure_keeps_the_reason_and_the_active_package_then_retry_works(self):
        good = "a" * 16
        self.suite(good)
        client = self.client()
        client.post(f"/api/market-suite/{good}/publish", json=dict(reason="Synthetic release check"))
        script = Path(self.tmp) / "trainer.py"
        script.write_text("raise ValueError('INSUFFICIENT_WALK_FORWARD_DATA')")

        def trainer(params, jid, log, cancelled=None, deadline=None):
            self.pipeline.run([sys.executable, script], self.jobs.log_path(jid), cancelled, deadline)
            return dict(version=jid, tasks=[])

        with mock.patch.dict(self.jobs.HANDLERS, {"market_suite": trainer}):
            failed = client.post("/api/market-suite/train", json=dict(reason="First attempt")).json()["job_id"]
            self.jobs.execute_job(failed)
            script.write_text("print('ok')")
            retried = client.post("/api/market-suite/train", json=dict(reason="Second attempt")).json()["job_id"]
            self.jobs.execute_job(retried)
        history = {i["id"]: i for i in client.get("/api/market-suite/training-history").json()["items"]}
        self.assertEqual(history[failed]["status"], "FAILED")
        self.assertIn("INSUFFICIENT_WALK_FORWARD_DATA", history[failed]["error"])
        self.assertEqual(history[failed]["reason"], "First attempt")
        self.assertEqual(history[retried]["status"], "SUCCEEDED")
        self.assertEqual(client.post(f"/api/market-suite/{failed}/publish", json=dict(reason="Try failed run")).status_code, 400)
        self.assertEqual(self.store.kv_get("market_suite_active"), good)

    def test_failure_without_message_still_has_a_reason(self):
        def broken(*_):
            raise AssertionError
        with mock.patch.dict(self.jobs.HANDLERS, {"readiness": broken}):
            jid = self.jobs.submit("readiness")
            self.jobs.execute_job(jid)
        self.assertEqual(self.store.get("jobs", jid)["error"], "AssertionError")

    def test_non_ascii_token_is_unauthorized_not_a_server_error(self):
        response = self.client().get("/api/jobs", headers={"Authorization": "Bearer tokén".encode()})
        self.assertEqual(response.status_code, 401)

    def test_existing_registry_gains_the_event_hash_column(self):
        with self.store._conn() as conn:
            conn.execute("DROP TABLE model_events")
            conn.execute("CREATE TABLE model_events(id INTEGER PRIMARY KEY, model_id TEXT NOT NULL, action TEXT NOT NULL, "
                         "reason TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL)")
            conn.execute("INSERT INTO model_events VALUES(1,'old','PUBLISH','r','a','t')")
        self.store.init()
        self.store.init()
        self.assertIsNone(self.store.find("model_events")[0]["artifact_sha256"])


class SuiteTrainer(unittest.TestCase):
    """The vendored walk-forward trainer on a synthetic quarterly panel."""

    def folder(self, root, name, periods=40):
        from lab import market_suite  # noqa: F401  (adds the vendored source to sys.path)
        from estimators import MARKET
        rng = np.random.default_rng(3)
        rows = []
        for cutoff in pd.date_range(end="2026-09-30", periods=periods, freq="QE"):
            end = cutoff + pd.offsets.QuarterEnd()
            matured = end <= pd.Timestamp("2026-09-30")
            for i in range(20):
                x = rng.normal(size=len(MARKET))
                rows.append(dict(sample_id=f"T{i}:{cutoff.date()}", ticker=f"T{i}", cutoff=str(cutoff.date()),
                                 target_period=str(end.to_period("Q")), target_end=str(end.date()),
                                 label_available_at=str(end.date()), input_hash="0" * 64,
                                 label=float(x[0] + rng.normal() > 0) if matured else np.nan, **dict(zip(MARKET, x))))
        folder = Path(root) / name
        folder.mkdir()
        pd.DataFrame(rows).to_csv(folder / "dataset.csv", index=False)
        (folder / "feature_contract.json").write_text(json.dumps(dict(
            schema="synthetic", task="h3", horizon_quarters=1, feature_version="synthetic", features=MARKET)))
        return folder

    def experiment(self):
        from train import make_experiment
        from estimators import CORE6
        return dict(make_experiment("h3", "2026-09-30"), configs=[
            dict(id="RATE", family="RATE", baseline=True), dict(id="LR", family="LR", features=CORE6, C=.1)])

    def test_reproducible_causal_and_compared_with_baseline(self):
        with tempfile.TemporaryDirectory() as root:
            folders = [self.folder(root, n) for n in ("a", "b")]
            from train import train_one
            a, b = (train_one(f, self.experiment()) for f in folders)
            self.assertEqual({k: v for k, v in a.items() if k != "model_id"}, {k: v for k, v in b.items() if k != "model_id"})
            pd.testing.assert_frame_equal(*(pd.read_csv(f / "training/retrospective_predictions.csv") for f in folders))
            audit = pd.read_csv(folders[0] / "training/fit_maturity_audit.csv")
            self.assertTrue((audit.max_train_label_end < audit.cutoff).all())
            self.assertEqual(set(a["retrospective"]), {"selected", "challenger", "baseline"})
            self.assertFalse(a["production_eligible"])

    def test_short_history_is_rejected_before_any_artifact(self):
        with tempfile.TemporaryDirectory() as root:
            folder = self.folder(root, "short", periods=9)
            from train import train_one
            with self.assertRaisesRegex(ValueError, "INSUFFICIENT_WALK_FORWARD_DATA|NO_RETROSPECTIVE|NO_CAUSAL"):
                train_one(folder, self.experiment())
            self.assertEqual(list(folder.rglob("*.pkl")), [])


if __name__ == "__main__":
    unittest.main()
