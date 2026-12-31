"""Research market packages, separate from cross-sectional ranking models."""
import csv
import json
import os
import re
import shutil
import sys
import tempfile
import uuid
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import data_pipeline, settings, store

VENDOR = settings.VENDOR / "market_suite"
SOURCE = VENDOR / "source"
BUNDLED = "market-v2-20261023"
sys.path.append(str(SOURCE))
from serve import Suite


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def package_path(version):
    if version == BUNDLED:
        return VENDOR / "runtime_package"
    if not re.fullmatch("[a-f0-9]{16}", version):
        raise ValueError("UNKNOWN_SUITE_VERSION")
    job = store.get("jobs", version)
    if not job or job["kind"] != "market_suite" or job["status"] != "SUCCEEDED":
        raise ValueError("SUITE_NOT_READY")
    return settings.DATA / "market-suite" / version / "runtime_package"


def verify(path, version=None):
    """Check every packaged file and, for a trained version, that the registry is the one its job produced."""
    if not (path / "registry.json").is_file():
        raise ValueError("SUITE_PACKAGE_INTEGRITY")
    job = store.get("jobs", version) if version and version != BUNDLED else None
    pinned = ((job or {}).get("result") or {}).get("package_sha256")  # absent for packages trained before pinning
    if pinned and data_pipeline.sha(path / "registry.json") != pinned:
        raise ValueError("SUITE_PACKAGE_INTEGRITY")
    registry = read(path / "registry.json")
    for name, expected in registry["runtime_files"].items():
        file = (path / name).resolve()
        if not file.is_relative_to(path.resolve()) or not file.is_file() or data_pipeline.sha(file) != expected:
            raise ValueError("SUITE_PACKAGE_INTEGRITY")
    return registry


def require_gated_selection(package, registry):
    """A learned model may be served only if it passed its gate; otherwise the task must serve its baseline."""
    for task in registry["models"]:
        folder = package / "models" / task
        selection = read(folder / "summary.json")["selection"]
        served = read(folder / "training/selected.manifest.json")["config"]["id"]
        allowed = selection["challenger"] if selection["gate_pass"] is True else selection["baseline"]
        if served != allowed or selection["selected"] != allowed:
            raise ValueError(f"SUITE_GATE_FAILED: {task}")


def catalog(include_version=None):
    trained = {j["id"]: j["finished_at"] for j in store.find("jobs", "kind='market_suite' AND status='SUCCEEDED'", limit=100)}
    versions = list(trained)
    active = store.kv_get("market_suite_active")
    versions = list(dict.fromkeys([*versions, BUNDLED, *([active] if active else [])]))
    if include_version and include_version not in versions:
        job = store.get("jobs", include_version)
        if job and job["kind"] == "market_suite" and job["status"] == "SUCCEEDED":
            versions.append(include_version)
            trained[include_version] = job["finished_at"]
    result = []
    for version in versions:
        reg = read(package_path(version) / "registry.json")
        result.append(dict(id=version, created_at=trained.get(version) or reg["created_at"], active=version == active, cutoff=reg["fit_as_of"],
                           tasks=reg["models"], snapshot_time=reg["snapshot_time"],
                           backed_up=(settings.DATA / "suite-backups" / version / "registry.json").is_file()))
    return result


def report(version, task):
    package = package_path(version)
    models = read(package / "registry.json")["models"]
    if task not in models:
        raise ValueError("UNKNOWN_SUITE_TASK")
    folder = package / "models" / task
    evidence = (VENDOR / "evidence" if version == BUNDLED else package.parent / "models") / task / "training"
    with (evidence / "fit_maturity_audit.csv").open(encoding="utf-8") as stream:
        folds = list(csv.DictReader(stream))
    # Batch inference requires a feature row in every engine at this frozen origin.
    coverage = []
    for model in models:
        with (package / "models" / model / "latest_features.csv").open(encoding="utf-8-sig", newline="") as stream:
            coverage.append({row["ticker"] for row in csv.DictReader(stream) if row["ticker"]})
    return dict(eligible_tickers=sorted(set.intersection(*coverage)),
                summary=read(folder / "summary.json"), contract=read(folder / "feature_contract.json"),
                plan=read(evidence / "plan.json"), selection_time=read(evidence / "selection_time_audit.json"),
                folds=folds)


def predict(version, ticker):
    package = package_path(version)
    # This result can be shown to users even when the package is not active, so the gate applies here too.
    require_gated_selection(package, verify(package, version))
    return predict_package(package, ticker)


def record_prediction(version, ticker):
    with store._conn() as db:
        call_id = db.execute("INSERT INTO suite_calls(version,ticker,started_at,status) VALUES(?,?,?,'RUNNING')",
                             (version, ticker, store.now())).lastrowid
    try:
        result = predict(version, ticker)
    except Exception as exc:
        store.update("suite_calls", call_id, status="FAILED", finished_at=store.now(), error=str(exc)[:300])
        raise
    tasks = list(result["results"][0]["predictions"])
    store.update("suite_calls", call_id, status="SUCCEEDED", finished_at=store.now(),
                 cutoff=result["cutoff"], tasks=tasks)
    return result


def training_history(page, size):
    with store._conn() as db:
        db.execute("BEGIN")
        total = db.execute("SELECT COUNT(*) FROM jobs WHERE kind='market_suite'").fetchone()[0]
        rows = db.execute("SELECT id, trigger, status, reason, error, created_at, finished_at, result FROM jobs "
                          "WHERE kind='market_suite' ORDER BY rowid DESC LIMIT ? OFFSET ?",
                          (size, page * size)).fetchall()
    return dict(total=total, items=[dict(dict(row), result=json.loads(row["result"] or "null")) for row in rows])


def call_history(page, size, ticker):
    condition, params = (" WHERE ticker=?", (ticker,)) if ticker else ("", ())
    with store._conn() as db:
        db.execute("BEGIN")
        total = db.execute("SELECT count(*) FROM suite_calls" + condition, params).fetchone()[0]
        rows = db.execute("SELECT * FROM suite_calls" + condition + " ORDER BY id DESC LIMIT ? OFFSET ?",
                          (*params, size, page * size)).fetchall()
    return dict(total=total, items=[dict(dict(row), tasks=json.loads(row["tasks"] or "[]")) for row in rows])


def predict_package(package, ticker):
    engine = Suite(package, role="selected")
    try:
        return engine.run(dict(schema="local_ai.suite.batch.v1", request_id=str(uuid.uuid4()),
                               cutoff=engine.registry["fit_as_of"], tickers=[ticker]))
    except KeyError as exc:
        raise ValueError(f"SUITE_FEATURE_MISSING: {exc.args[0]}") from exc


@store.serialized
def operate(version, action, reason, actor):
    package = package_path(version)
    backup = settings.DATA / "suite-backups" / version
    if action == "backup" and not backup.exists():
        backup.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=backup.parent) as tmp:
            copy = Path(tmp) / "package"
            shutil.copytree(package, copy)
            verify(copy, version)
            copy.rename(backup)
    elif action == "restore":
        verify(backup, version)
        if version == BUNDLED or store.kv_get("market_suite_active") == version:
            raise ValueError("ONLY_INACTIVE_TRAINED_PACKAGE_CAN_BE_RESTORED")
        with tempfile.TemporaryDirectory(dir=package.parent) as tmp:
            staged = Path(tmp) / "restored"
            shutil.copytree(backup, staged)
            verify(staged, version)
            previous = Path(tmp) / "previous"
            package.rename(previous)
            try:
                staged.rename(package)
            except OSError:
                previous.rename(package)
                raise
    elif action == "publish":
        require_gated_selection(package, verify(package, version))
        predict_package(package, read(package / "example_request.json")["tickers"][0])
    elif action not in ("disable", "backup"):
        raise ValueError("UNKNOWN_SUITE_ACTION")
    def package_sha(name):
        registry = package_path(name) / "registry.json"
        return data_pipeline.sha(registry) if registry.is_file() else None

    with store._conn() as db:
        db.execute("BEGIN IMMEDIATE")
        current = store.kv_get("market_suite_active")
        if action == "publish" or (action == "disable" and current == version):
            value = version if action == "publish" else None
            db.execute("INSERT OR REPLACE INTO kv(key,value) VALUES(?,?)", ("market_suite_active", json.dumps(value)))
            if current and current != version:
                store.record_action(db, current, "SUPERSEDED", reason, actor, package_sha(current))
        store.record_action(db, version, action.upper(), reason, actor, package_sha(version))
    return dict(version=version, action=action)


def filtered_csv(src, dest, symbols):
    with src.open(encoding="utf-8", newline="") as incoming, dest.open("w", encoding="utf-8", newline="") as out:
        reader = csv.DictReader(incoming)
        writer = csv.DictWriter(out, fieldnames=reader.fieldnames, quoting=csv.QUOTE_ALL)
        writer.writeheader()
        writer.writerows(row for row in reader if row["ticker"] in symbols)


def require_prices(path, symbols):
    """Refuse to train, with a readable reason, when the snapshot holds no price history for the universe."""
    with path.open(encoding="utf-8", newline="") as rows:
        covered = {row["ticker"] for row in csv.DictReader(rows)}
    if not covered:
        raise ValueError(f"Không đủ dữ liệu để huấn luyện: 0/{len(symbols)} mã có lịch sử giá đã kiểm chứng. "
                         "Hãy nạp giá đã điều chỉnh rồi chạy lại.")
    return covered


def require_samples(path, symbols, covered):
    """Each quarter needs the stock itself and at least 12 peers with enough history."""
    with path.open(encoding="utf-8", newline="") as rows:
        quarters = Counter(row["cutoff"] for row in csv.DictReader(rows))
    if not quarters or min(quarters.values()) < 13:
        smallest = min(quarters.values(), default=0)
        raise ValueError(f"Không đủ dữ liệu để huấn luyện: {len(covered)}/{len(symbols)} mã có lịch sử giá, "
                         f"có quý chỉ có {smallest} mã đủ điều kiện (cần ít nhất 13). Hãy nạp thêm giá rồi chạy lại.")


def train(params, jid, log, cancelled=None, deadline=None):
    from .jobs import log_path
    root = settings.DATA / "market-suite" / jid
    snap = root / "data/snapshot"
    snap.mkdir(parents=True, exist_ok=False)
    sid = data_pipeline.snapshot(log=log, cancelled=cancelled, deadline=deadline)
    exported = settings.DATA / "snapshots" / sid
    manifest = data_pipeline.verify_snapshot(exported)
    symbols = set((VENDOR / "universe.txt").read_text().split())
    for name in ("01_securities.csv", "02_prices.csv"):
        filtered_csv(exported / "snapshot" / name, snap / name, symbols)
    covered = require_prices(snap / "02_prices.csv", symbols)
    log(f"Price history found for {len(covered)}/{len(symbols)} symbols")
    for name in ("01_sources.csv", "03_indices.csv", "snapshot_time.txt"):
        shutil.copyfile(exported / "snapshot" / name, snap / name)
    manifest.update(snapshot_id=sid, universe=sorted(symbols),
                    suite_files={p.name: data_pipeline.sha(p) for p in snap.iterdir()})
    (root / "snapshot_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    business = datetime.now(ZoneInfo(settings.TIMEZONE)).date()
    cutoff = business.replace(month=3*((business.month-1)//3)+1, day=1) - timedelta(days=1)
    build = root / "build"
    build.mkdir()
    def run(args):
        data_pipeline.run(args, log_path(jid), cancelled=cancelled, deadline=deadline)
    run([settings.JAVAC, "-encoding", "UTF-8", "-d", build, *sorted((SOURCE / "java").glob("*.java"))])
    java = [settings.JAVA, "-Xmx1500m", "-cp", build]
    for h in range(1, 5):
        log(f"Building quarterly features H{h} through {cutoff}")
        run([*java, "ReturnDataset", snap, root / "data" / ("base-features" if h == 1 else f"h{h}"), business, h])
        if h == 1:
            require_samples(root / "data/base-features/samples.csv", symbols, covered)
    for stage in ("EnrichFeatures", "LongFeatures", "RiskDataset", "VolatilityFeatures", "RegimeFeatures"):
        log(stage)
        run([*java, stage, root, *([business] if stage == "RiskDataset" else [])])
    try:
        run([sys.executable, "-B", Path(__file__).with_name("suite_fit.py"), root, cutoff])
    except RuntimeError as exc:
        if "NO_RETROSPECTIVE_ORIGIN" in str(exc):
            raise ValueError("Không đủ dữ liệu để huấn luyện: lịch sử giá quá ngắn nên chưa có quý nào đủ nhãn "
                             "để huấn luyện và đánh giá. Hãy nạp thêm lịch sử rồi chạy lại.") from exc
        raise
    package = root / "runtime_package"
    registry = verify(package)
    predict_package(package, read(package / "example_request.json")["tickers"][0])
    log(f"Saved and verified {len(registry['models'])} research tasks")
    return dict(version=jid, snapshot_id=sid, cutoff=str(cutoff), tasks=registry["models"],
                package_sha256=data_pipeline.sha(package / "registry.json"))
