"""Experiments -> final model -> issued predictions -> publish/rollback -> forward evaluation."""
import json
from pathlib import Path

import joblib
import pandas as pd

from . import data_pipeline, engine, settings, splitters, store
from .data_pipeline import sha, vendor

import predict_rank  # vendored, same output schema as the accepted rank runtime (local.stock.rank.output.v3)

ROLES = ("selected", "challenger", "baseline")
DISCLAIMER = ("Xếp hạng tham khảo từ mô hình nghiên cứu (RESEARCH_ONLY), chưa được kiểm chứng forward; "
              "không phải khuyến nghị đầu tư.")


def run_experiment(dataset_id, config, log=print, cancelled=None, deadline=None):
    store.check_interrupt(cancelled, deadline)
    ds, panel = data_pipeline.load(dataset_id)
    eid = store.new_id()
    folder = settings.DATA / "experiments" / eid
    folder.mkdir(parents=True)
    cfg = engine.validate_config(config, ds["frequency"])
    store.insert("experiments", id=eid, dataset_id=dataset_id, config=cfg, config_sha256=engine.config_hash(cfg),
                 status="RUNNING", path=str(folder), created_at=store.now())
    try:
        result = engine.run(panel, ds["frequency"], cfg, folder, log=log, cancelled=cancelled, deadline=deadline)
    except Exception as exc:
        status = "CANCELLED" if isinstance(exc, store.Cancelled) else (
            "TIMED_OUT" if isinstance(exc, (store.JobTimeout, TimeoutError)) else "FAILED"
        )
        store.update("experiments", eid, status=status, result=dict(error=str(exc)[:500]))
        raise
    result["dataset"] = dict(id=dataset_id, sha256=ds["sha256"], name=ds["name"])
    (folder / "result.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    store.update("experiments", eid, status=result["status"], result=result)
    log(f"Experiment {eid}: {result['status']} selected={result.get('selected')}")
    return eid


def _snapshot_trading_dates(ds):
    snap_id = ds.get("snapshot_id")
    if not snap_id:
        return []
    snap = store.get("snapshots", snap_id)
    if not snap or not snap.get("path"):
        return []
    prices_csv = Path(snap["path"]) / "snapshot" / "02_prices.csv"
    if not prices_csv.exists():
        return []
    dates = pd.read_csv(prices_csv, usecols=["trading_date"])["trading_date"].dropna().unique()
    return sorted(pd.to_datetime(dates).normalize().unique())


def _estimate_target_end(ds, origin):
    origin_ts = pd.Timestamp(origin).normalize()
    if ds["frequency"] == "quarter":
        return origin_ts + pd.offsets.QuarterEnd(), False, None
    known_after = [d for d in _snapshot_trading_dates(ds) if d > origin_ts]
    if len(known_after) >= 63:
        return pd.Timestamp(known_after[62]), True, 63
    remaining = 63 - len(known_after)
    anchor = pd.Timestamp(max(known_after[-1], origin_ts)) if known_after else origin_ts
    future_bdays = pd.bdate_range(start=anchor + pd.Timedelta(days=1), periods=remaining)
    return pd.Timestamp(future_bdays[-1]), True, 63


def train(experiment_id, role="selected", log=print, cancelled=None, deadline=None):
    store.check_interrupt(cancelled, deadline)
    exp = store.get("experiments", experiment_id)
    if exp is None or exp["status"] != "COMPLETE_RESEARCH":
        raise ValueError("EXPERIMENT_NOT_COMPLETE")
    if role not in ROLES:
        raise ValueError("ROLE")
    res, cfg = exp["result"], exp["config"]
    ds, panel = data_pipeline.load(exp["dataset_id"])
    y, features = cfg["target"], res["features"]
    method = res[role]
    origin = panel.cutoff.max()
    latest = panel[panel.cutoff.eq(origin)].copy()
    labeled = panel[panel[y].notna()].reset_index(drop=True)
    mask = splitters.train_mask(labeled, origin, cfg["split"])
    train_rows = labeled[mask] if mask is not None else labeled.iloc[0:0]
    model = None
    if method not in engine.BASELINES or method == "MAJORITY":
        required = int(cfg["split"]["parameters"]["min_train_rows"])
        if len(train_rows) < required:
            raise ValueError(f"INSUFFICIENT_FINAL_TRAIN_ROWS: {len(train_rows)} < {required}")
    if method not in engine.BASELINES:
        if train_rows[y].nunique() != 2:
            raise ValueError("FINAL_TRAIN_ONE_CLASS")
        log(f"Final fit {method} on {len(train_rows)} rows known before {origin.date()} ...")
        model = engine.fit_model(method, res["params"][method], train_rows, features, y)
    store.check_interrupt(cancelled, deadline)
    mid = store.new_id()
    folder = settings.DATA / "models" / mid
    folder.mkdir(parents=True)
    bundle = dict(model=model, selected=method, features=features, fit_cutoff=str(origin.date()),
                  frequency=ds["frequency"], feature_version=latest.feature_version.iloc[0], research_only=True)
    if method == "MAJORITY":
        bundle["majority"] = float(train_rows[y].mean())
    joblib.dump(bundle, folder / "model.joblib")
    latest.to_csv(folder / "latest_features.csv", index=False)
    rows = pd.read_csv(folder / "latest_features.csv")
    batch = predict_rank.format_batch(bundle, rows)
    target_end, target_end_estimated, horizon_sessions = _estimate_target_end(ds, origin)
    now = pd.Timestamp.now(tz=settings.TIMEZONE)
    timing = "PARTIAL_HORIZON_RESEARCH" if origin.date() < now.date() <= target_end.date() else (
        "HISTORICAL_RESEARCH" if now.date() > target_end.date() else "FULL_HORIZON_RESEARCH")
    artifact = dict(model_sha256=sha(folder / "model.joblib"), input_sha256=sha(folder / "latest_features.csv"),
                    method=method, role=role, fit_rows=len(train_rows), fit_cutoff=str(origin.date()),
                    latest_training_label=str(train_rows.label_available_at.max().date()) if len(train_rows) else None,
                    experiment_id=experiment_id, dataset_sha256=ds["sha256"], config_sha256=exp["config_sha256"],
                    split=cfg["split"], horizon="next quarter" if ds["frequency"] == "quarter" else "63 sessions",
                    production_eligible=False)
    (folder / "artifact.json").write_text(json.dumps(artifact, indent=2), encoding="utf-8")
    store.insert("models", id=mid, experiment_id=experiment_id, dataset_id=exp["dataset_id"], method=method,
                 frequency=ds["frequency"], status="TRAINED", path=str(folder), artifact=artifact, created_at=store.now())
    payload = dict(batch, issued_at=now.isoformat(), target_end=str(target_end.date()), timing=timing,
                   model_id=mid, disclaimer=DISCLAIMER, **{k: artifact[k] for k in ("model_sha256", "input_sha256")})
    if target_end_estimated:
        payload["target_end_estimated"] = True
        payload["horizon_sessions"] = horizon_sessions
    (folder / "issued.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    store.insert("predictions", id=store.new_id(), model_id=mid, cutoff=payload["cutoff"], target_end=payload["target_end"],
                 timing=timing, issued_at=payload["issued_at"], payload=payload, sha256=sha(folder / "issued.json"))
    log(f"Model {mid}: {method}, cutoff {origin.date()}, {len(batch['results'])} tickers, {timing}")
    return mid


def verify_model(model):
    folder = Path(model["path"])
    a = model["artifact"]
    for name, expected in (("model.joblib", a["model_sha256"]), ("latest_features.csv", a["input_sha256"])):
        if not (folder / name).is_file() or sha(folder / name) != expected:
            raise ValueError("MODEL_INTEGRITY")


@store.serialized
def publish(model_id, reason, actor="local-admin", previous_status="SUPERSEDED"):
    model = store.get("models", model_id)
    if model is None:
        raise ValueError("MODEL_NOT_PUBLISHABLE")
    if not reason or len(reason.strip()) < 5:
        raise ValueError("REASON_REQUIRED")
    verify_model(model)
    if not store.find("predictions", "model_id=?", (model_id,), limit=1):
        raise ValueError("MODEL_HAS_NO_PREDICTION")
    store.switch_model(model_id, True, reason.strip(), actor, previous_status)
    return store.get("models", model_id)


@store.serialized
def rollback(frequency, reason, actor="local-admin"):
    history = store.find("models", "frequency=? AND published_at IS NOT NULL", (frequency,), order="published_at DESC")
    if len(history) < 2:
        raise ValueError("NOTHING_TO_ROLL_BACK")
    current, previous = history[0], history[1]
    if current["status"] != "ACTIVE":
        raise ValueError("NO_ACTIVE_MODEL")
    return publish(previous["id"], reason, actor, previous_status="ROLLED_BACK")


def active_predictions(frequency=None):
    where, params = ("status='ACTIVE'", ()) if frequency is None else ("status='ACTIVE' AND frequency=?", (frequency,))
    out = []
    for model in store.find("models", where, params):
        verify_model(model)
        pred = store.find("predictions", "model_id=?", (model["id"],), order="issued_at DESC", limit=1)
        if pred:
            out.append(dict(model=dict(id=model["id"], method=model["method"], frequency=model["frequency"],
                                       published_at=model["published_at"], publish_reason=model.get("publish_reason")),
                            prediction=pred[0]["payload"]))
    return out


def public_active_rankings(frequency=None):
    """Sanitized read-only ranking feed for main backend/FE integration (P2-2). Never exposes secrets."""
    items = []
    for entry in active_predictions(frequency):
        m, p = entry["model"], entry["prediction"]
        rows = sorted(p["results"], key=lambda r: -r["score"])
        item = dict(
            schema=p["schema"],
            research_only=True,
            production_eligible=False,
            replace_llm=False,
            disclaimer=p.get("disclaimer") or DISCLAIMER,
            frequency=m["frequency"],
            model_id=m["id"],
            model=p["model"],
            cutoff=p["cutoff"],
            target_end=p["target_end"],
            timing=p["timing"],
            issued_at=p["issued_at"],
            published_at=m["published_at"],
            universe_size=p["universe_size"],
            universe_hash=p["universe_hash"],
            feature_version=p["feature_version"],
            model_sha256=p["model_sha256"],
            input_sha256=p["input_sha256"],
            results=[dict(rank=i, ticker=r["ticker"], bucket=r["bucket"],
                          rank_percentile=round(r["rank_percentile"], 6),
                          score=round(r["score"], 6))
                     for i, r in enumerate(rows, 1)],
        )
        if "target_end_estimated" in p:
            item["target_end_estimated"] = bool(p["target_end_estimated"])
        if "horizon_sessions" in p:
            item["horizon_sessions"] = p["horizon_sessions"]
        items.append(item)
    return dict(contract="local.stock.rank.public.v1", generated_at=store.now(), research_only=True,
                disclaimer=DISCLAIMER, items=items)


def _provider_matches(model, rows):
    frozen_path = Path(model["path"]) / "latest_features.csv" if model and model.get("path") else None
    if not frozen_path or not frozen_path.exists() or "provider" not in rows.columns:
        return True
    frozen = pd.read_csv(frozen_path).set_index("ticker")
    if "provider" not in frozen.columns:
        return True
    return rows.set_index("ticker").provider.sort_index().equals(frozen.provider.sort_index())


def _evaluate_forward_status(model, ds, payload, rows):
    if pd.Timestamp.now(tz=settings.TIMEZONE).date() <= pd.Timestamp(payload["target_end"]).date():
        return "PENDING_TARGET_MATURITY", None
    if len(rows) != payload["universe_size"] or not _provider_matches(model, rows):
        return "PENDING_MATCHING_REALIZED_COHORT", None
    if rows.label_relative.nunique() < 2:
        return "REALIZED_ONE_CLASS", None
    issued = pd.DataFrame(payload["results"])
    audit = rows.merge(issued, on="ticker", validate="one_to_one")
    audit["y"] = audit.label_relative
    audit["decision"] = audit.score.gt(0 if payload["model"] == "MOM2_FIXED" else .5).astype(int)
    return "REALIZED_RESEARCH", vendor.summarize(audit, ds["frequency"] == "month")


def forward(prediction_id, observed_dataset_id, cancelled=None, deadline=None):
    store.check_interrupt(cancelled, deadline)
    pred = store.get("predictions", prediction_id)
    if pred is None:
        raise ValueError("UNKNOWN_PREDICTION")
    payload = pred["payload"]
    ds, panel = data_pipeline.load(observed_dataset_id)
    model = store.get("models", pred["model_id"])
    if model is not None and ds["frequency"] != model["frequency"]:
        raise ValueError("FREQUENCY_MISMATCH")
    rows = panel[panel.cutoff.dt.strftime("%Y-%m-%d").eq(payload["cutoff"]) & panel.label_relative.notna()]
    rows = rows[rows.universe_hash.eq(payload["universe_hash"])]
    status, metrics = _evaluate_forward_status(model, ds, payload, rows)
    fid = store.new_id()
    store.insert("forward_results", id=fid, prediction_id=prediction_id, status=status, metrics=metrics,
                 observed_dataset_id=observed_dataset_id, created_at=store.now())
    return dict(id=fid, status=status, metrics=metrics)
