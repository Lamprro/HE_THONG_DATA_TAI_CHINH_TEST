"""HTTP API for the Local AI lab (bind 127.0.0.1; Bearer token for admin /api routes)."""
from contextlib import asynccontextmanager
import hmac
import csv
import re
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, Field

from . import audit, backend, engine, jobs, lifecycle, maintenance, settings, splitters, store


@asynccontextmanager
async def lifespan(_app: FastAPI):
    jobs.start()
    yield


app = FastAPI(title="Local AI Lab", version="1.1.0", lifespan=lifespan)


def auth(request: Request):
    header = request.headers.get("authorization", "")
    if not hmac.compare_digest(header.encode(), ("Bearer " + settings.service_token()).encode()):
        raise HTTPException(401, "Unauthorized")


@app.exception_handler(ValueError)
def _bad_request(_, exc):
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=400, content=dict(detail=str(exc)))


class Reason(BaseModel):
    reason: str = Field(min_length=5, max_length=300)
    actor: str = Field(default="local-admin", min_length=1, max_length=255)


class FillRequest(BaseModel):
    apply: bool = False
    kinds: list[Literal["PRICE", "INDEX", "FINANCIAL"]] = ["PRICE", "INDEX", "FINANCIAL"]
    symbols: list[str] = []
    reason: str = Field(default="Bổ sung dữ liệu cho Local AI", min_length=5)
    timeout_seconds: Optional[int] = Field(default=None, ge=10, le=86400)


class DatasetRequest(BaseModel):
    snapshot_id: str
    frequency: Literal["quarter", "month"]
    financial: bool = False
    business_date: str
    name: Optional[str] = None
    timeout_seconds: Optional[int] = Field(default=None, ge=10, le=86400)


class ExperimentRequest(BaseModel):
    dataset_id: str
    config: dict[str, Any] = {}
    reason: str = "Đánh giá thủ công"
    timeout_seconds: Optional[int] = Field(default=None, ge=10, le=86400)


class TrainRequest(BaseModel):
    experiment_id: str
    role: Literal["selected", "challenger", "baseline"] = "selected"
    timeout_seconds: Optional[int] = Field(default=None, ge=10, le=86400)


class RollbackRequest(Reason):
    frequency: Literal["quarter", "month"]


class ForwardRequest(BaseModel):
    prediction_id: str
    observed_dataset_id: str


class Through(BaseModel):
    through: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    timeout_seconds: Optional[int] = Field(default=None, ge=10, le=86400)


class PipelineRequest(Reason):
    fill_data: bool = False
    train: bool = True
    through: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    timeout_seconds: Optional[int] = Field(default=None, ge=10, le=86400)


class AutoSettings(BaseModel):
    mode: Literal["monthly", "canonical"] = "monthly"
    enabled: bool
    fill_data: bool = False
    train: bool = True
    interval_minutes: int = Field(default=360, ge=5, le=10080)


class CleanupRequest(BaseModel):
    keep: int = Field(default=settings.RETENTION_KEEP_RELEASES, ge=0, le=50)
    keep_logs: int = Field(default=settings.RETENTION_KEEP_LOGS, ge=0, le=500)
    dry_run: bool = True


# Admins need the file name in a log line, not where this server keeps it.
SERVER_FOLDER = re.compile(r"(?<![\w.:/\\])(?:[A-Za-z]:)?(?:[\\/][\w.@+-]+){2,}[\\/](?=[\w.-])")


def job_view(job):
    if job is None:
        raise HTTPException(404, "Job not found")
    path = jobs.log_path(job["id"])
    text = path.read_text(encoding="utf-8")[-6000:] if path.exists() else ""
    job["log"] = SERVER_FOLDER.sub("", text)
    return job


@app.get("/api/health")
def health():
    return dict(status="UP", service="local-ai-lab")


@app.get("/api/public/rankings/active")
def public_rankings(frequency: Optional[Literal["quarter", "month"]] = None):
    """Sanitized read-only ranking feed for main backend/FE integration (P2-2)."""
    return lifecycle.public_active_rankings(frequency)


@app.get("/api/overview", dependencies=[Depends(auth)])
def overview():
    client = backend.Backend()
    try:
        backend_status = client.health().get("status")
    except Exception as exc:
        backend_status = "DOWN: " + str(exc)[:80]
    return dict(readiness=store.kv_get("last_readiness"), auto=store.kv_get("auto", jobs.DEFAULT_AUTO),
                notifications=jobs.auto_notifications(unread_only=False)[:10],
                unread_notifications=len(jobs.auto_notifications(unread_only=True)),
                retention_defaults=dict(keep=settings.RETENTION_KEEP_RELEASES, keep_logs=settings.RETENTION_KEEP_LOGS),
                backend=dict(url=settings.BACKEND_URL, status=backend_status,
                             credentials_configured=client.credentials_configured,
                             manual_fill_status=("CREDENTIALS_CONFIGURED_NOT_VERIFIED" if client.credentials_configured
                                                 else "DISABLED_MISSING_CREDENTIALS")),
                counts={t: len(store.find(t, limit=10000)) for t in ("snapshots", "datasets", "experiments", "models")},
                active=lifecycle.active_predictions(), running=store.find("jobs", "status IN ('QUEUED','RUNNING')"))


@app.post("/api/notifications/ack", dependencies=[Depends(auth)])
def ack_notifications():
    return jobs.acknowledge_notifications()


@app.get("/api/options", dependencies=[Depends(auth)])
def options():
    return dict(algorithms={k: v[1] for k, v in engine.algorithms().items()}, baselines=engine.BASELINES,
                feature_sets=engine.FEATURE_SETS, split_strategies=splitters.DEFAULTS,
                default_config=engine.default_config(), pipeline=store.kv_get("pipeline_config", jobs.DEFAULT_PIPELINE),
                job_timeout_seconds=settings.JOB_TIMEOUT_SECONDS)


@app.post("/api/readiness", dependencies=[Depends(auth)])
def readiness_job(req: Optional[Through] = None):
    return dict(job_id=jobs.submit("readiness", (req or Through()).model_dump()))


@app.post("/api/fill", dependencies=[Depends(auth)])
def fill(req: FillRequest):
    if req.apply and not backend.Backend().credentials_configured:
        raise HTTPException(503, detail="Manual data fill is disabled: backend ADMIN credentials are not configured.")
    return dict(job_id=jobs.submit("fill_data", req.model_dump(), reason=req.reason))


@app.post("/api/snapshots", dependencies=[Depends(auth)])
def snapshot(req: Optional[Through] = None):
    return dict(job_id=jobs.submit("snapshot", (req or Through()).model_dump()))


@app.get("/api/snapshots", dependencies=[Depends(auth)])
def snapshots():
    return store.find("snapshots")


@app.post("/api/datasets", dependencies=[Depends(auth)])
def dataset(req: DatasetRequest):
    return dict(job_id=jobs.submit("dataset", req.model_dump()))


@app.get("/api/datasets", dependencies=[Depends(auth)])
def datasets():
    return store.find("datasets")


@app.post("/api/experiments", dependencies=[Depends(auth)])
def experiment(req: ExperimentRequest):
    ds = store.get("datasets", req.dataset_id)
    if ds is None:
        raise HTTPException(404, "Dataset not found")
    engine.validate_config(req.config, ds["frequency"])  # reject bad configs before queueing
    return dict(job_id=jobs.submit("experiment", req.model_dump(), reason=req.reason))


@app.get("/api/experiments", dependencies=[Depends(auth)])
def experiments():
    rows = store.find("experiments")
    for r in rows:  # list view: keep it light
        res = r.pop("result", None) or {}
        r["summary"] = {k: res.get(k) for k in ("status", "selected", "baseline", "challenger", "gate")}
    return rows


@app.get("/api/experiments/{eid}", dependencies=[Depends(auth)])
def experiment_detail(eid: str):
    exp = store.get("experiments", eid)
    if exp is None:
        raise HTTPException(404, "Experiment not found")
    folder = Path(exp["path"])
    def records(name):
        path = folder / name
        if not path.is_file():
            return []
        with path.open(encoding="utf-8", newline="") as stream:
            return list(csv.DictReader(stream))
    dataset = store.get("datasets", exp["dataset_id"]) or {}
    return dict(exp, dataset_summary=dataset.get("summary"), snapshot_id=dataset.get("snapshot_id"),
                folds=records("fit_audit.csv"),
                grid_results={name: records(name + "_grid.csv") for name in engine.algorithms()
                              if (folder / (name + "_grid.csv")).is_file()})


@app.post("/api/models", dependencies=[Depends(auth)])
def train(req: TrainRequest):
    return dict(job_id=jobs.submit("train", req.model_dump()))


@app.get("/api/models", dependencies=[Depends(auth)])
def models():
    rows = store.find("models", limit=-1)
    for row in rows:
        row["backed_up"] = maintenance.backup_path(row["id"]).is_file()
    return rows


@app.get("/api/models/{mid}/details", dependencies=[Depends(auth)])
def model_details(mid: str):
    model = store.get("models", mid)
    if not model:
        raise HTTPException(404, "Model not found")
    exp = store.get("experiments", model["experiment_id"])
    result = (exp or {}).get("result") or {}
    return dict(development=(result.get("development") or {}).get(model["method"]),
                retrospective=(result.get("retrospective") or {}).get(model["method"]),
                events=store.find("model_events", "model_id=?", (mid,), order="id DESC", limit=-1))


@app.post("/api/models/{mid}/publish", dependencies=[Depends(auth)])
@store.serialized
def publish(mid: str, req: Reason):
    model = lifecycle.publish(mid, req.reason, req.actor)
    maintenance.export_active_rankings()
    return model


@app.post("/api/models/{mid}/disable", dependencies=[Depends(auth)])
@store.serialized
def disable(mid: str, req: Reason):
    store.switch_model(mid, False, req.reason, req.actor)
    maintenance.export_active_rankings()
    return store.get("models", mid)


@app.post("/api/models/{mid}/backup", dependencies=[Depends(auth)])
def backup(mid: str, req: Reason):
    return maintenance.manage_backup(mid, False, req.reason, req.actor)


@app.post("/api/models/{mid}/restore", dependencies=[Depends(auth)])
def restore(mid: str, req: Reason):
    return maintenance.manage_backup(mid, True, req.reason, req.actor)


@app.post("/api/models/rollback", dependencies=[Depends(auth)])
def rollback(req: RollbackRequest):
    model = lifecycle.rollback(req.frequency, req.reason, req.actor)
    maintenance.export_active_rankings()
    return model


@app.get("/api/predictions/active", dependencies=[Depends(auth)])
def active():
    return lifecycle.active_predictions()


@app.get("/api/predictions", dependencies=[Depends(auth)])
def predictions(model_id: Optional[str] = None):
    return store.find("predictions", "model_id=?", (model_id,)) if model_id else store.find("predictions")


@app.post("/api/forward", dependencies=[Depends(auth)])
def forward(req: ForwardRequest):
    return dict(job_id=jobs.submit("forward", req.model_dump()))


@app.get("/api/forward", dependencies=[Depends(auth)])
def forward_results():
    return store.find("forward_results")


@app.get("/api/market-suite", dependencies=[Depends(auth)])
def market_packages(include_version: Optional[str] = None):
    return jobs.market_suite.catalog(include_version)


@app.get("/api/market-suite/training-history", dependencies=[Depends(auth)])
def market_training_history(page: int = Query(0, ge=0), size: int = Query(10, ge=1, le=500)):
    return jobs.market_suite.training_history(page, size)


@app.get("/api/market-suite/{version}/tasks/{task}", dependencies=[Depends(auth)])
def market_report(version: str, task: str):
    return jobs.market_suite.report(version, task)


@app.get("/api/market-suite/{version}/gate", dependencies=[Depends(auth)])
def market_gate(version: str):
    package = jobs.market_suite.package_path(version)
    jobs.market_suite.require_gated_selection(package, jobs.market_suite.verify(package, version))
    return dict(status="PASSED")


@app.get("/api/market-suite/{version}/prediction/{ticker}", dependencies=[Depends(auth)])
def market_prediction(version: str, ticker: str):
    if version == "active":
        version = store.kv_get("market_suite_active")
        if not version:
            raise HTTPException(404, "NO_ACTIVE_SUITE")
    return jobs.market_suite.record_prediction(version, ticker)


@app.get("/api/market-suite/calls", dependencies=[Depends(auth)])
def market_calls(page: int = Query(0, ge=0), size: int = Query(10, ge=1, le=500),
                 ticker: str = Query("", max_length=12)):
    return jobs.market_suite.call_history(page, size, ticker.strip().upper())


@app.get("/api/market-suite/{version}/events", dependencies=[Depends(auth)])
def market_events(version: str):
    return store.find("model_events", "model_id=?", (version,))


@app.post("/api/market-suite/train", dependencies=[Depends(auth)])
def market_train(req: Reason):
    return dict(job_id=jobs.submit("market_suite", dict(actor=req.actor), reason=req.reason))


@app.post("/api/market-suite/{version}/{action}", dependencies=[Depends(auth)])
def market_action(version: str, action: Literal["publish", "disable", "backup", "restore"], req: Reason):
    return jobs.market_suite.operate(version, action, req.reason, req.actor)


@app.post("/api/pipeline", dependencies=[Depends(auth)])
def pipeline(req: PipelineRequest):
    return dict(job_id=jobs.submit("pipeline", dict(fill_data=req.fill_data, train=req.train, through=req.through,
                                                    timeout_seconds=req.timeout_seconds),
                                   reason=req.reason))


@app.get("/api/auto", dependencies=[Depends(auth)])
def get_auto():
    return store.kv_get("auto", jobs.DEFAULT_AUTO)


@app.put("/api/auto", dependencies=[Depends(auth)])
def put_auto(req: AutoSettings):
    store.kv_set("auto", req.model_dump())
    jobs.schedule_changed.set()
    return req.model_dump()


@app.post("/api/maintenance/cleanup", dependencies=[Depends(auth)])
def cleanup(req: CleanupRequest):
    return maintenance.cleanup_data(keep=req.keep, keep_logs=req.keep_logs, dry_run=req.dry_run)


@app.post("/api/audits/financial-repair", dependencies=[Depends(auth)])
def financial_repair_audit():
    path, rec = audit.generate_financial_repair_receipt()
    return dict(receipt_path=str(path), audit_id=rec["audit_id"], statement_count=rec["statement_count"],
                security_count=rec["security_count"], migration_sha256=rec["migration_sha256"],
                statements_sha256=rec["statements_sha256"], empirical_evidence=rec["empirical_evidence"])


@app.get("/api/jobs", dependencies=[Depends(auth)])
def job_list():
    return store.find("jobs", limit=100)


@app.post("/api/jobs/{jid}/cancel", dependencies=[Depends(auth)])
def cancel(jid: str):
    job = job_view(store.get("jobs", jid))
    if job["status"] not in ("QUEUED", "RUNNING"):
        raise HTTPException(409, f"Job already {job['status']}")
    store.kv_set(f"cancel:{jid}", True)
    return dict(cancel_requested=True, status=job["status"])


@app.get("/api/jobs/{jid}", dependencies=[Depends(auth)])
def job(jid: str):
    return job_view(store.get("jobs", jid))
