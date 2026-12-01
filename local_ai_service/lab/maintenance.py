"""Retention cleanup for old local artifacts/logs and active ranking export helpers."""
import csv
import json
import shutil
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from . import lifecycle, settings, store


def _dir_size(path):
    p = Path(path)
    if not p.exists():
        return 0
    if p.is_file():
        return p.stat().st_size
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def _protected_graph():
    """Return IDs of models, predictions, experiments, datasets, snapshots and jobs that must be kept."""
    models = store.find("models", order="rowid DESC", limit=10000)
    exps = store.find("experiments", order="rowid DESC", limit=10000)
    dsets = store.find("datasets", order="rowid DESC", limit=10000)
    snaps = store.find("snapshots", order="rowid DESC", limit=10000)
    preds = store.find("predictions", order="rowid DESC", limit=10000)
    forwards = store.find("forward_results", order="rowid DESC", limit=10000)

    prot_models = {m["id"] for m in models if m["status"] == "ACTIVE" or m.get("published_at") or backup_path(m["id"]).is_file()}
    prot_preds = {f["prediction_id"] for f in forwards} | {p["id"] for p in preds if p["model_id"] in prot_models}
    for p in preds:
        if p["id"] in prot_preds:
            prot_models.add(p["model_id"])

    prot_exps = {m["experiment_id"] for m in models if m["id"] in prot_models}
    prot_dsets = (
        {m["dataset_id"] for m in models if m["id"] in prot_models}
        | {e["dataset_id"] for e in exps if e["id"] in prot_exps}
        | {f["observed_dataset_id"] for f in forwards if f.get("observed_dataset_id")}
    )
    prot_snaps = {d["snapshot_id"] for d in dsets if d["id"] in prot_dsets}
    return dict(models=models, exps=exps, dsets=dsets, snaps=snaps, preds=preds,
                prot_models=prot_models, prot_exps=prot_exps, prot_dsets=prot_dsets,
                prot_snaps=prot_snaps, prot_preds=prot_preds)


def _keep_newest_grouped(rows, key_fn, keep):
    if keep <= 0:
        return set()
    counts, kept = {}, set()
    for r in rows:
        k = key_fn(r)
        counts[k] = counts.get(k, 0) + 1
        if counts[k] <= keep:
            kept.add(r["id"])
    return kept


@store.serialized
def cleanup_data(keep=None, keep_logs=None, dry_run=True):
    """Prune old unreferenced snapshots/datasets/experiments/models and old job logs/fill receipts."""
    keep = settings.RETENTION_KEEP_RELEASES if keep is None else max(0, int(keep))
    keep_logs = settings.RETENTION_KEEP_LOGS if keep_logs is None else max(0, int(keep_logs))
    g = _protected_graph()

    keep_models = g["prot_models"] | _keep_newest_grouped(g["models"], lambda r: r["frequency"], keep)
    keep_exps = g["prot_exps"] | {m["experiment_id"] for m in g["models"] if m["id"] in keep_models}
    keep_exps |= _keep_newest_grouped(g["exps"], lambda _: "all", keep)
    keep_dsets = (
        g["prot_dsets"]
        | {m["dataset_id"] for m in g["models"] if m["id"] in keep_models}
        | {e["dataset_id"] for e in g["exps"] if e["id"] in keep_exps}
        | _keep_newest_grouped(g["dsets"], lambda r: (r["frequency"], bool(r.get("financial"))), keep)
    )
    keep_snaps = (
        g["prot_snaps"]
        | {d["snapshot_id"] for d in g["dsets"] if d["id"] in keep_dsets}
        | _keep_newest_grouped(g["snaps"], lambda _: "all", keep)
    )
    keep_preds = g["prot_preds"] | {p["id"] for p in g["preds"] if p["model_id"] in keep_models}

    plan = dict(models=[], predictions=[], experiments=[], datasets=[], snapshots=[], job_files=[])
    reclaim = 0

    for kind, rows, keep_set in (
        ("models", g["models"], keep_models),
        ("experiments", g["exps"], keep_exps),
        ("datasets", g["dsets"], keep_dsets),
        ("snapshots", g["snaps"], keep_snaps),
    ):
        for r in rows:
            if r["id"] not in keep_set:
                target = Path(r["path"]).parent if kind == "datasets" else Path(r["path"])
                sz = _dir_size(target)
                reclaim += sz
                plan[kind].append(dict(id=r["id"], path=str(target), bytes=sz))

    for p in g["preds"]:
        if p["id"] not in keep_preds:
            plan["predictions"].append(dict(id=p["id"], model_id=p["model_id"]))

    all_jobs = store.find("jobs", order="rowid DESC", limit=10000)
    keep_job_ids = {j["id"] for j in all_jobs if j["status"] in ("QUEUED", "RUNNING")}
    keep_job_ids |= {j["id"] for j in all_jobs[:keep_logs]}
    for folder, suffix in ((settings.DATA / "jobs", ".log"), (settings.DATA / "fill", ".json")):
        if not folder.exists():
            continue
        for f in sorted(folder.glob(f"*{suffix}")):
            if f.stem not in keep_job_ids:
                sz = f.stat().st_size
                reclaim += sz
                plan["job_files"].append(dict(path=str(f), bytes=sz))

    if not dry_run:
        for table, items in (("predictions", plan["predictions"]), ("models", plan["models"]),
                             ("experiments", plan["experiments"]), ("datasets", plan["datasets"]),
                             ("snapshots", plan["snapshots"])):
            for item in items:
                if item.get("path"):
                    shutil.rmtree(item["path"], ignore_errors=True)
                store.delete(table, "id=?", (item["id"],))
        for item in plan["job_files"]:
            Path(item["path"]).unlink(missing_ok=True)

    return dict(
        dry_run=dry_run,
        keep=keep,
        keep_logs=keep_logs,
        reclaim_bytes=reclaim,
        reclaim_mb=round(reclaim / (1024 * 1024), 2),
        counts={k: len(v) for k, v in plan.items()},
        plan=plan,
    )


@store.serialized
def export_active_rankings(out_dir=None, include_latest_mirror=True):
    """Export ACTIVE rankings to exports/<date>/ and optionally exports/latest/ as CSV + JSON."""
    stamp = datetime.now().strftime("%Y-%m-%d")
    base = settings.exports_dir()
    out = Path(out_dir) if out_dir else (base / stamp)
    feed = lifecycle.public_active_rankings()
    targets = [out]
    if include_latest_mirror and out_dir is None:
        targets.append(base / "latest")

    summary = []
    for item in feed["items"]:
        summary.append(dict(
            file=f"ranking_{item['frequency']}_{item['cutoff']}.csv",
            frequency=item["frequency"],
            model=item["model"],
            model_id=item["model_id"],
            cutoff=item["cutoff"],
            target_end=item["target_end"],
            timing=item["timing"],
            tickers=len(item["results"]),
            top=[r["ticker"] for r in item["results"] if r["bucket"] == "TOP"],
            bottom=[r["ticker"] for r in item["results"] if r["bucket"] == "BOTTOM"],
        ))

    for target in targets:
        target.mkdir(parents=True, exist_ok=True)
        for item in feed["items"]:
            name = f"ranking_{item['frequency']}_{item['cutoff']}"
            with open(target / f"{name}.csv", "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                w.writerow(["hang", "ma", "nhom", "percentile", "score", "cutoff", "dich", "model", "model_id", "ghi_chu"])
                for r in item["results"]:
                    w.writerow([
                        r["rank"], r["ticker"], r["bucket"], round(r["rank_percentile"], 4), round(r["score"], 6),
                        item["cutoff"], item["target_end"], item["model"], item["model_id"],
                        "RESEARCH_ONLY - tham khảo, không phải khuyến nghị đầu tư",
                    ])
            raw_entry = next(
                (x for x in lifecycle.active_predictions(item["frequency"]) if x["model"]["id"] == item["model_id"]),
                None,
            )
            if raw_entry is not None:
                (target / f"{name}.json").write_text(
                    json.dumps(raw_entry, ensure_ascii=False, indent=2), encoding="utf-8"
                )
        (target / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        (target / "public_active_rankings.json").write_text(
            json.dumps(feed, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if target == base / "latest":
            current = {Path(entry["file"]).stem for entry in summary}
            for old in target.glob("ranking_*"):
                if old.is_file() and old.suffix in {".csv", ".json"} and old.stem not in current:
                    old.unlink()
    return out, summary, feed


MODEL_FILES = ("model.joblib", "latest_features.csv", "artifact.json", "issued.json")


def backup_path(mid):
    return settings.exports_dir() / "model-backups" / (mid + ".zip")


@store.serialized
def manage_backup(mid, restore, reason, actor):
    model = store.get("models", mid)
    if not model:
        raise ValueError("UNKNOWN_MODEL")
    archive = backup_path(model["id"])
    folder = Path(model["path"])
    pred = store.find("predictions", "model_id=?", (mid,), limit=1)
    if not pred:
        raise ValueError("MODEL_HAS_NO_PREDICTION")

    def verify(folder_to_check):
        lifecycle.verify_model(dict(model, path=str(folder_to_check)))
        artifact = json.loads((folder_to_check / "artifact.json").read_text(encoding="utf-8"))
        if artifact != model["artifact"] or lifecycle.sha(folder_to_check / "issued.json") != pred[0]["sha256"]:
            raise ValueError("BACKUP_INTEGRITY")

    if restore:
        if model["status"] == "ACTIVE" or not archive.is_file():
            raise ValueError("RESTORE_REQUIRES_INACTIVE_MODEL_AND_BACKUP")
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            staged = Path(temp)
            with zipfile.ZipFile(archive) as src:
                for name in MODEL_FILES:
                    with src.open(name) as data, (staged / name).open("wb") as dest:
                        shutil.copyfileobj(data, dest)
            verify(staged)
            for name in MODEL_FILES:
                (staged / name).replace(folder / name)
    else:
        verify(folder)
        archive.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=archive.parent) as temp:
            staged = Path(temp) / "model.zip"
            with zipfile.ZipFile(staged, "w", zipfile.ZIP_DEFLATED) as dest:
                for name in MODEL_FILES:
                    dest.write(folder / name, name)
                dest.writestr("model.json", json.dumps(model, ensure_ascii=False))
                dest.writestr("prediction.json", json.dumps(pred[0], ensure_ascii=False))
            staged.replace(archive)
    with store._conn() as conn:
        store.record_action(conn, mid, "RESTORE" if restore else "BACKUP", reason, actor)
    return {"model_id": mid, "backed_up": True}
