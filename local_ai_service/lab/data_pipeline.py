"""Read-only snapshot export (Java CanonicalReadOnly, REPEATABLE READ) and dataset building (Java RankDataset).

The Java feature code and SQL are vendored byte-for-byte from the rank-v3 run (see vendor/VENDOR_SHA256.txt),
so datasets are reproducible against the evidence produced earlier.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd

from . import settings, store

sys.path.insert(0, str(settings.VENDOR))
import train_rank as vendor  # noqa: E402

FREQUENCIES = ("quarter", "month")


def sha(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def failure_reason(output):
    """Last error type of a failed command, with its message only when it is one of our UPPER_CASE reason codes."""
    found = re.findall(r'^(?:Exception in thread "main" )?([\w.]*(?:Error|Exception))(?:: ([A-Z][A-Z0-9]*_[A-Z0-9_]+.*))?',
                       output, re.MULTILINE)
    return ": ".join(filter(None, found[-1]))[:200].strip() if found else ""


def run(cmd, log, cancelled=None, deadline=None):
    with open(log, "ab") as out:
        start = out.seek(0, os.SEEK_END)
        proc = subprocess.Popen([str(c) for c in cmd], stdout=out, stderr=subprocess.STDOUT,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        while proc.poll() is None:
            try:
                store.check_interrupt(cancelled, deadline)
            except (store.Cancelled, store.JobTimeout):
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
                raise
            time.sleep(0.25)
    if proc.returncode != 0:
        with open(log, "rb") as written:
            written.seek(start)
            reason = failure_reason(written.read().decode("utf-8", "replace").replace("\r", ""))
        raise RuntimeError(f"COMMAND_FAILED rc={proc.returncode}: {reason + '; ' if reason else ''}see {Path(log).name}")


def java_build(cancelled=None, deadline=None):
    """Compile vendored Java once per source hash."""
    sources = sorted((settings.VENDOR / "java").glob("*.java"))
    digest = hashlib.sha256(b"".join(p.read_bytes() for p in sources)).hexdigest()[:16]
    build = settings.DATA / "build" / digest
    if not (build / ".ok").exists():
        build.mkdir(parents=True, exist_ok=True)
        run([settings.JAVAC, "-encoding", "UTF-8", "-d", build, *sources], build / "javac.log",
            cancelled=cancelled, deadline=deadline)
        (build / ".ok").write_text(digest)
    return build


def snapshot(readiness=None, log=print, cancelled=None, deadline=None):
    store.check_interrupt(cancelled, deadline)
    sid = store.new_id()
    root = settings.DATA / "snapshots" / sid
    out = root / "snapshot"
    out.mkdir(parents=True)
    build = java_build(cancelled=cancelled, deadline=deadline)
    cp = os.pathsep.join([str(build), str(settings.JDBC_JAR)])
    log("Exporting read-only snapshot ...")
    run([settings.JAVA, "-Xmx1500m", "-cp", cp, "CanonicalReadOnly", settings.DB_PROPERTIES,
         settings.VENDOR / "queries", out], root / "snapshot.log", cancelled=cancelled, deadline=deadline)
    if "READ_ONLY_EXPORT_COMPLETED" not in (root / "snapshot.log").read_text(encoding="utf-8", errors="replace"):
        raise RuntimeError("INCOMPLETE_EXPORT")
    quality = pd.read_csv(out / "16_key_quality.csv")
    if quality.empty or quality.duplicate_groups.ne(0).any():
        raise RuntimeError("CANONICAL_DUPLICATE_KEYS")
    manifest = dict(read_only=True, snapshot_time=(out / "snapshot_time.txt").read_text().strip(),
                    files={p.name: sha(p) for p in sorted(out.iterdir())},
                    vendor=(settings.VENDOR / "VENDOR_SHA256.txt").read_text())
    if readiness is not None:
        (root / "readiness.json").write_text(json.dumps(readiness, default=str), encoding="utf-8")
        (root / "universe.txt").write_text("\n".join(readiness["eligible"]) + "\n", encoding="utf-8")
    (root / "snapshot_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    store.insert("snapshots", id=sid, path=str(root), snapshot_time=manifest["snapshot_time"],
                 manifest_sha256=sha(root / "snapshot_manifest.json"),
                 readiness=None if readiness is None else {k: readiness[k] for k in
                                                           ("through", "eligible_stocks", "ready_to_train")},
                 created_at=store.now())
    log(f"Snapshot {sid} at {manifest['snapshot_time']}")
    return sid


def verify_snapshot(root):
    manifest = json.loads((root / "snapshot_manifest.json").read_text())
    for name, digest in manifest["files"].items():
        if sha(root / "snapshot" / name) != digest:
            raise RuntimeError("SNAPSHOT_HASH_MISMATCH " + name)
    return manifest


def build_dataset(snapshot_id, frequency, financial, business_date, name=None, log=print,
                  cancelled=None, deadline=None):
    store.check_interrupt(cancelled, deadline)
    if frequency not in FREQUENCIES:
        raise ValueError("FREQUENCY")
    snap = store.get("snapshots", snapshot_id)
    if snap is None:
        raise ValueError("UNKNOWN_SNAPSHOT")
    root = Path(snap["path"])
    manifest = verify_snapshot(root)
    if pd.Timestamp(business_date).date() > pd.Timestamp(manifest["snapshot_time"]).tz_convert(settings.TIMEZONE).date():
        raise ValueError("BUSINESS_DATE_AFTER_SNAPSHOT")
    roster = root / "universe.txt"
    did = store.new_id()
    folder = settings.DATA / "datasets" / did
    folder.mkdir(parents=True)
    log(f"Building {frequency} features (Java RankDataset) ...")
    run([settings.JAVA, "-Xmx1500m", "-cp", java_build(cancelled=cancelled, deadline=deadline), "RankDataset",
         root / "snapshot", folder / "java", business_date, frequency, *([roster] if roster.exists() else [])],
        folder / "rank.log", cancelled=cancelled, deadline=deadline)
    store.check_interrupt(cancelled, deadline)
    panel = pd.read_csv(folder / "java" / "samples.csv", parse_dates=["cutoff", "target_end", "label_available_at"])
    vendor.verify_panel(panel)
    if financial:
        log("Adding Case B financial features (45/90-day availability proxy) ...")
        panel = vendor.case_b(panel, root / "snapshot" / "17_rank_financial.csv")
    store.check_interrupt(cancelled, deadline)
    path = folder / "dataset.csv"
    panel.to_csv(path, index=False)
    summary = describe(panel)
    store.insert("datasets", id=did, name=name or f"{frequency}{'-fin' if financial else ''}-{business_date}",
                 snapshot_id=snapshot_id, frequency=frequency, financial=int(bool(financial)),
                 business_date=str(business_date), path=str(path), sha256=sha(path), summary=summary,
                 created_at=store.now())
    log(f"Dataset {did}: {summary['rows']} rows, {summary['origins']} origins, {summary['tickers']} tickers")
    return did


def describe(panel):
    feats = [c for c in panel.columns if c.endswith("_rk")]
    sizes = panel.groupby("cutoff").ticker.nunique()
    return dict(rows=len(panel), labeled_relative=int(panel.label_relative.notna().sum()),
                origins=int(panel.cutoff.nunique()), tickers=int(panel.ticker.nunique()),
                first_cutoff=str(panel.cutoff.min().date()), last_cutoff=str(panel.cutoff.max().date()),
                latest_cohort=int(sizes.iloc[-1]), features=feats,
                missing={f: round(float(panel[f].isna().mean()), 4) for f in feats},
                cohort_by_year={str(k): int(v) for k, v in sizes.groupby(sizes.index.year).median().items()})


def load(dataset_id):
    ds = store.get("datasets", dataset_id)
    if ds is None:
        raise ValueError("UNKNOWN_DATASET")
    if sha(ds["path"]) != ds["sha256"]:
        raise RuntimeError("DATASET_HASH_MISMATCH")
    return ds, pd.read_csv(ds["path"], parse_dates=["cutoff", "target_end", "label_available_at"])
