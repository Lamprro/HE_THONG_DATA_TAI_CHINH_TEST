"""Background jobs (one at a time), the end-to-end pipeline and the auto-retrain scheduler.

Auto mode never publishes: it can fill data, snapshot, build datasets, run the locked experiments and train;
an admin reviews the results and publishes.
"""
import logging
import os
import queue
import threading
import time
import traceback
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import db, backend, data_pipeline, lifecycle, readiness, settings, store

DEFAULT_PIPELINE = [
    dict(name="V1-quarter", frequency="quarter", financial=False,
         config=dict(feature_set="market_rank", split=dict(strategy="walk_forward"))),
    dict(name="V2-month", frequency="month", financial=False,
         config=dict(feature_set="market_rank", split=dict(strategy="walk_forward"))),
    dict(name="V3-month-financial", frequency="month", financial=True,
         config=dict(feature_set="market_financial_rank", split=dict(strategy="walk_forward"))),
]
_canonical_auto = os.getenv("LOCAL_AI_AUTO_CANONICAL", "").lower() == "true"
DEFAULT_AUTO = dict(enabled=_canonical_auto, mode="canonical" if _canonical_auto else "monthly",
                    fill_data=False, interval_minutes=5 if _canonical_auto else 360, train=True)
schedule_changed = threading.Event()
AUTO_NOTIFICATIONS_KEY = "auto_notifications"

_queue = queue.Queue()
_started = threading.Event()


def submit(kind, params=None, reason=None, trigger="MANUAL", idempotency_key=None):
    if idempotency_key:
        existing = store.find("jobs", "idempotency_key=?", (idempotency_key,), limit=1)
        if existing:
            return existing[0]["id"]
    jid = store.new_id()
    store.insert("jobs", id=jid, kind=kind, status="QUEUED", params=params or {}, trigger=trigger, reason=reason,
                 idempotency_key=idempotency_key, created_at=store.now())
    _queue.put(jid)
    return jid


def log_path(jid):
    path = settings.DATA / "jobs" / f"{jid}.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _logger(jid):
    path = log_path(jid)

    def log(message):
        stamp = datetime.now(ZoneInfo(settings.TIMEZONE)).strftime("%H:%M:%S")
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"[{stamp}] {message}\n")
    return log


def _is_cancelled(jid):
    return bool(store.kv_get(f"cancel:{jid}"))


def _deadline_for(params):
    sec = params.get("timeout_seconds") if isinstance(params, dict) else None
    sec = settings.JOB_TIMEOUT_SECONDS if sec is None else max(10, int(sec))
    return time.monotonic() + sec


def _readiness(log, through=None, cancelled=None, deadline=None):
    store.check_interrupt(cancelled, deadline)
    log("Checking data readiness (read-only) ...")
    report = readiness.check(through=date.fromisoformat(through) if through else None)
    store.check_interrupt(cancelled, deadline)
    plan = readiness.gaps(report)
    store.kv_set("last_readiness", dict(checked_at=store.now(), through=report["through"],
                                        eligible_stocks=report["eligible_stocks"], ready_to_train=report["ready_to_train"],
                                        stock_ohlc_failures=report["stock_ohlc_failures"],
                                        indexes={k: {x: v[x] for x in ("last", "coverage", "ready")}
                                                 for k, v in report["indexes"].items()},
                                        gaps=plan["summary"], required_financial_quarter=plan["required_financial_quarter"]))
    log(f"Eligible {report['eligible_stocks']}/{report['stock_target']}, ready={report['ready_to_train']}, gaps={plan['summary']}")
    return report, plan


def _fill(params, jid, log, cancelled=None, deadline=None):
    report, plan = _readiness(log, cancelled=cancelled, deadline=deadline)
    kinds = set(params.get("kinds") or ("PRICE", "INDEX", "FINANCIAL"))
    symbols = set(params.get("symbols") or [])
    items = [i for i in plan["items"] if i["kind"] in kinds and (not symbols or i["symbol"] in symbols)]
    if not params.get("apply"):
        log(f"Dry run: {len(items)} windows would be requested from the backend")
        return dict(dry_run=True, items=items, summary=plan["summary"])
    client = backend.Backend()
    log(f"Backend {settings.BACKEND_URL}: {client.health().get('status')}")
    client.login()
    log("Logged in to backend (JWT); filling through ingestion -> validation -> build ...")
    result = backend.fill(items, client, settings.DATA / "fill" / f"{jid}.json", log=log,
                          cancelled=cancelled or (lambda: _is_cancelled(jid)), deadline=deadline)
    after, after_plan = _readiness(log, cancelled=cancelled, deadline=deadline)
    return dict(result, after=dict(eligible_stocks=after["eligible_stocks"], ready=after["ready_to_train"],
                                   gaps=after_plan["summary"]))


class _PipelineBlocked(RuntimeError):
    """A completed pipeline scan found one or more experiments not ready to train."""

    def __init__(self, result):
        super().__init__("BLOCKED_PIPELINE_EXPERIMENTS")
        self.result = result


def _pipeline(params, jid, log, cancelled=None, deadline=None):
    if params.get("fill_data"):
        try:
            fill = _fill(dict(apply=True), jid, log, cancelled=cancelled, deadline=deadline)
            log(f"Fill result: {fill['status']}")
        except backend.BackendError as exc:
            log(f"Fill skipped: {exc}")
    report, _ = _readiness(log, params.get("through"), cancelled=cancelled, deadline=deadline)
    if not report["ready_to_train"]:
        raise RuntimeError("BLOCKED_DATA_NOT_READY")
    sid = data_pipeline.snapshot(report, log=log, cancelled=cancelled, deadline=deadline)
    out = dict(snapshot_id=sid, runs=[])
    for spec in store.kv_get("pipeline_config", DEFAULT_PIPELINE):
        store.check_interrupt(cancelled, deadline)
        did = data_pipeline.build_dataset(sid, spec["frequency"], spec["financial"], report["through"],
                                          name=f"{spec['name']}-{report['through']}", log=log,
                                          cancelled=cancelled, deadline=deadline)
        eid = lifecycle.run_experiment(did, spec["config"], log=log, cancelled=cancelled, deadline=deadline)
        run = dict(name=spec["name"], dataset_id=did, experiment_id=eid)
        exp = store.get("experiments", eid)
        status = exp["status"]
        run["experiment_status"] = status
        if status != "COMPLETE_RESEARCH":
            run["reason"] = status
            log(f"Experiment {eid} blocked: {status}")
        elif params.get("train", True):
            run["model_id"] = lifecycle.train(eid, log=log, cancelled=cancelled, deadline=deadline)
        out["runs"].append(run)
    if any(run["experiment_status"] != "COMPLETE_RESEARCH" for run in out["runs"]):
        raise _PipelineBlocked(out)
    log("Pipeline finished. Review the experiments and publish manually.")
    return out


def _readiness_job(params, jid, log, cancelled=None, deadline=None):
    _, plan = _readiness(log, params.get("through"), cancelled=cancelled, deadline=deadline)
    return dict(store.kv_get("last_readiness"), plan_items=plan["items"])


from . import market_suite

HANDLERS = {
    'market_suite': market_suite.train,
    "readiness": _readiness_job,
    "fill_data": _fill,
    "snapshot": lambda p, j, log, c=None, d=None: dict(
        snapshot_id=data_pipeline.snapshot(_readiness(log, p.get("through"), cancelled=c, deadline=d)[0],
                                           log=log, cancelled=c, deadline=d)
    ),
    "dataset": lambda p, j, log, c=None, d=None: dict(
        dataset_id=data_pipeline.build_dataset(
            p["snapshot_id"], p["frequency"], bool(p.get("financial")), p["business_date"], p.get("name"),
            log=log, cancelled=c, deadline=d
        )
    ),
    "experiment": lambda p, j, log, c=None, d=None: dict(
        experiment_id=lifecycle.run_experiment(p["dataset_id"], p.get("config") or {}, log=log,
                                               cancelled=c, deadline=d)
    ),
    "train": lambda p, j, log, c=None, d=None: dict(
        model_id=lifecycle.train(p["experiment_id"], p.get("role", "selected"), log=log, cancelled=c, deadline=d)
    ),
    "forward": lambda p, j, log, c=None, d=None: lifecycle.forward(
        p["prediction_id"], p["observed_dataset_id"], cancelled=c, deadline=d
    ),
    "pipeline": _pipeline,
}


def _record_auto_notification(job, status, result=None, error=None):
    if job.get("trigger") != "AUTO":
        return
    items = list(store.kv_get(AUTO_NOTIFICATIONS_KEY, []))
    params = job.get("params") or {}
    summary = ""
    if isinstance(result, dict) and "runs" in result:
        summary = f"snapshot={result.get('snapshot_id')}, runs={len(result.get('runs', []))}"
    elif error:
        summary = error
    items.insert(0, dict(
        id=store.new_id(),
        job_id=job["id"],
        kind=job["kind"],
        status=status,
        watermark=params.get("watermark"),
        reason=job.get("reason"),
        summary=summary,
        finished_at=store.now(),
        unread=True,
    ))
    store.kv_set(AUTO_NOTIFICATIONS_KEY, items[:20])


def auto_notifications(unread_only=False):
    items = list(store.kv_get(AUTO_NOTIFICATIONS_KEY, []))
    return [i for i in items if i.get("unread")] if unread_only else items


def acknowledge_notifications():
    items = list(store.kv_get(AUTO_NOTIFICATIONS_KEY, []))
    for i in items:
        i["unread"] = False
    store.kv_set(AUTO_NOTIFICATIONS_KEY, items)
    return dict(acknowledged=len(items))


def execute_job(jid):
    """Execute one queued job synchronously (shared by the background worker and unit tests)."""
    job = store.get("jobs", jid)
    if job is None:
        return
    log = _logger(jid)
    cancelled = lambda: _is_cancelled(jid)
    if cancelled():
        log("Cancelled while queued before start")
        store.update("jobs", jid, status="CANCELLED", error="CANCELLED_BEFORE_START", finished_at=store.now())
        _record_auto_notification(job, "CANCELLED", error="CANCELLED_BEFORE_START")
        store.kv_delete(f"cancel:{jid}")
        return
    params = job["params"] or {}
    deadline = _deadline_for(params)
    store.update("jobs", jid, status="RUNNING", started_at=store.now())
    try:
        result = HANDLERS[job["kind"]](params, jid, log, cancelled, deadline)
        store.update("jobs", jid, status="SUCCEEDED", result=result, finished_at=store.now())
        _record_auto_notification(job, "SUCCEEDED", result=result)
    except store.Cancelled as exc:
        log("CANCELLED " + str(exc))
        store.update("jobs", jid, status="CANCELLED", error=str(exc)[:500], finished_at=store.now())
        _record_auto_notification(job, "CANCELLED", error=str(exc)[:200])
    except (store.JobTimeout, TimeoutError) as exc:
        log("TIMED_OUT " + str(exc))
        store.update("jobs", jid, status="TIMED_OUT", error=str(exc)[:500], finished_at=store.now())
        _record_auto_notification(job, "TIMED_OUT", error=str(exc)[:200])
    except _PipelineBlocked as exc:
        log("ERROR " + str(exc))
        store.update("jobs", jid, status="FAILED", result=exc.result, error=str(exc), finished_at=store.now())
        _record_auto_notification(job, "FAILED", error=str(exc))
    except Exception as exc:  # job failures are recorded, never crash the worker
        error = str(exc) or type(exc).__name__
        log("ERROR " + error)
        log(traceback.format_exc())
        store.update("jobs", jid, status="FAILED", error=error[:500], finished_at=store.now())
        _record_auto_notification(job, "FAILED", error=error[:200])
    finally:
        store.kv_delete(f"cancel:{jid}")


def _worker():
    while True:
        jid = _queue.get()
        execute_job(jid)


def last_month_end(today):
    return date(today.year, today.month, 1) - timedelta(days=1)


def scheduler_tick(today=None):
    """Create at most one AUTO pipeline per completed month (covers quarter ends). Returns the job id or None."""
    auto = store.kv_get("auto", DEFAULT_AUTO)
    if not auto.get("enabled"):
        return None
    if auto.get("mode") == "canonical":
        if store.find("jobs", "kind IN ('pipeline','market_suite') AND status IN ('QUEUED','RUNNING')", limit=1):
            return None
        # Each committed build is one batch. Count also catches late commits with an older timestamp.
        batch = db.query("""
            SELECT count(*) AS batches, max(r.finished_at) AS latest
            FROM ingestion_runs r
            JOIN data_versions v ON r.metadata->>'sourceVersionId' = cast(v.id as text)
            WHERE r.status = 'SUCCESS' AND r.finished_at IS NOT NULL
              AND (r.inserted_count > 0 OR r.updated_count > 0)
              AND v.data_domain IN ('MARKET_PRICE','MARKET_INDEX','FINANCIAL_STATEMENT')
            """)[0]
        if not batch["batches"]:
            return None
        watermark = f"{batch['batches']}:{batch['latest'].isoformat()}"
        return submit("market_suite", dict(watermark=watermark),
                      reason="Canonical data updated", trigger="AUTO",
                      idempotency_key=f"market-suite-v2:{watermark}")
    today = today or datetime.now(ZoneInfo(settings.TIMEZONE)).date()
    watermark = last_month_end(today)
    if today < watermark + timedelta(days=3):  # let the month-end sessions arrive first
        return None
    return submit("market_suite", dict(watermark=str(watermark)),
                  reason=f"Auto retrain after month end {watermark}", trigger="AUTO",
                  idempotency_key=f"market-suite-monthly:{watermark}")


def _scheduler():
    while True:
        try:
            scheduler_tick()
        except Exception:
            logging.exception("Local AI scheduler failed")
        auto = store.kv_get("auto", DEFAULT_AUTO)
        schedule_changed.wait(max(5, int(auto.get("interval_minutes", 360))) * 60)
        schedule_changed.clear()


def start():
    if _started.is_set():
        return
    store.init()
    with store._conn() as conn:
        conn.execute("UPDATE suite_calls SET status='FAILED', error='INTERRUPTED_BY_RESTART', finished_at=? "
                     "WHERE status='RUNNING'", (store.now(),))
    for job in store.find("jobs", "status IN ('QUEUED','RUNNING')"):  # interrupted by a restart
        store.update("jobs", job["id"], status="FAILED", error="INTERRUPTED_BY_RESTART", finished_at=store.now())
    threading.Thread(target=_worker, daemon=True, name="lab-worker").start()
    threading.Thread(target=_scheduler, daemon=True, name="lab-scheduler").start()
    _started.set()
