"""Local registry (SQLite) for snapshots, datasets, experiments, models, predictions, forward results and jobs.

Kept outside the business database on purpose: the lab only reads PostgreSQL.
"""
from contextlib import contextmanager
import json
import sqlite3
import threading
import time
import uuid
from functools import wraps
from datetime import datetime, timezone

from . import settings

_LOCK = threading.RLock()
SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, kind TEXT, status TEXT, params TEXT, result TEXT,
  error TEXT, trigger TEXT, reason TEXT, idempotency_key TEXT UNIQUE, created_at TEXT, started_at TEXT, finished_at TEXT);
CREATE TABLE IF NOT EXISTS snapshots(id TEXT PRIMARY KEY, path TEXT, snapshot_time TEXT, manifest_sha256 TEXT,
  readiness TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS datasets(id TEXT PRIMARY KEY, name TEXT, snapshot_id TEXT, frequency TEXT, financial INTEGER,
  business_date TEXT, path TEXT, sha256 TEXT, summary TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS experiments(id TEXT PRIMARY KEY, dataset_id TEXT, config TEXT, config_sha256 TEXT,
  status TEXT, result TEXT, path TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS models(id TEXT PRIMARY KEY, experiment_id TEXT, dataset_id TEXT, method TEXT, frequency TEXT,
  status TEXT, path TEXT, artifact TEXT, created_at TEXT, published_at TEXT, publish_reason TEXT);
CREATE TABLE IF NOT EXISTS predictions(id TEXT PRIMARY KEY, model_id TEXT, cutoff TEXT, target_end TEXT, timing TEXT,
  issued_at TEXT, payload TEXT, sha256 TEXT);
CREATE TABLE IF NOT EXISTS forward_results(id TEXT PRIMARY KEY, prediction_id TEXT, status TEXT, metrics TEXT,
  observed_dataset_id TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS suite_calls(id INTEGER PRIMARY KEY, version TEXT NOT NULL, ticker TEXT NOT NULL,
  started_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL, error TEXT, cutoff TEXT, tasks TEXT);
CREATE INDEX IF NOT EXISTS suite_calls_by_ticker ON suite_calls(ticker, id);
CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS model_events(id INTEGER PRIMARY KEY, model_id TEXT NOT NULL,
  action TEXT NOT NULL, reason TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL,
  artifact_sha256 TEXT);
CREATE INDEX IF NOT EXISTS model_events_model ON model_events(model_id, id);
"""


class Cancelled(RuntimeError):
    """Raised when an operator cancels a queued or running job."""


class JobTimeout(RuntimeError):
    """Raised when a running job exceeds its configured deadline."""


def check_interrupt(cancelled=None, deadline=None):
    """Cooperative check for cancellation or job timeout."""
    if cancelled and cancelled():
        raise Cancelled("CANCELLED_BY_ADMIN")
    if deadline is not None and time.monotonic() >= deadline:
        raise JobTimeout("JOB_TIMEOUT_EXCEEDED")


def now():
    return datetime.now(timezone.utc).isoformat()


def serialized(function):
    @wraps(function)
    def run(*args, **kwargs):
        with _LOCK:
            return function(*args, **kwargs)
    return run


def record_action(conn, mid, action, reason, actor, artifact_sha256=None):
    if artifact_sha256 is None:
        model = conn.execute("SELECT artifact FROM models WHERE id=?", (mid,)).fetchone()
        artifact_sha256 = (json.loads(model["artifact"] or "null") or {}).get("model_sha256") if model else None
    conn.execute("INSERT INTO model_events(model_id,action,reason,actor,created_at,artifact_sha256) VALUES(?,?,?,?,?,?)",
                 (mid, action, reason, actor, now(), artifact_sha256))


def switch_model(mid, enable, reason, actor, previous_status="SUPERSEDED"):
    with _LOCK, _conn() as c:
        c.execute("BEGIN IMMEDIATE")
        model = c.execute("SELECT status,frequency FROM models WHERE id=?", (mid,)).fetchone()
        if model is None:
            raise ValueError("UNKNOWN_MODEL")
        if enable:
            if model["status"] == "ACTIVE":
                return
            if model["status"] not in ("TRAINED","DISABLED","SUPERSEDED","ROLLED_BACK"):
                raise ValueError("MODEL_NOT_PUBLISHABLE")
            for row in c.execute("SELECT id FROM models WHERE status='ACTIVE' AND frequency=?",
                                 (model["frequency"],)).fetchall():
                c.execute("UPDATE models SET status=? WHERE id=?", (previous_status, row["id"]))
                record_action(c, row["id"], previous_status, reason, actor)
            c.execute("UPDATE models SET status='ACTIVE',published_at=?,publish_reason=? WHERE id=?",
                      (now(), reason, mid))
            record_action(c, mid, "PUBLISH", reason, actor)
        elif model["status"] == "ACTIVE":
            c.execute("UPDATE models SET status='DISABLED' WHERE id=?", (mid,))
            record_action(c, mid, "DISABLE", reason, actor)


def new_id():
    return uuid.uuid4().hex[:16]


@contextmanager
def _conn():
    settings.DATA.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(settings.DATA / "lab.sqlite", timeout=30, check_same_thread=False)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def init():
    with _LOCK, _conn() as c:
        c.executescript(SCHEMA)
        if "artifact_sha256" not in {row["name"] for row in c.execute("PRAGMA table_info(model_events)")}:
            c.execute("ALTER TABLE model_events ADD COLUMN artifact_sha256 TEXT")


def _decode(row):
    if row is None:
        return None
    out = dict(row)
    for k in ("params", "result", "readiness", "summary", "config", "artifact", "payload", "metrics"):
        if out.get(k):
            out[k] = json.loads(out[k])
    return out


def insert(table, **values):
    values = {k: json.dumps(v, default=str) if isinstance(v, (dict, list)) else v for k, v in values.items()}
    cols = ",".join(values)
    with _LOCK, _conn() as c:
        c.execute(f"INSERT INTO {table}({cols}) VALUES({','.join('?' * len(values))})", list(values.values()))
    return values.get("id")


def update(table, id_, **values):
    values = {k: json.dumps(v, default=str) if isinstance(v, (dict, list)) else v for k, v in values.items()}
    sets = ",".join(f"{k}=?" for k in values)
    with _LOCK, _conn() as c:
        c.execute(f"UPDATE {table} SET {sets} WHERE id=?", [*values.values(), id_])


def delete(table, where, params=()):
    with _LOCK, _conn() as c:
        cur = c.execute(f"DELETE FROM {table} WHERE {where}", params)
        return cur.rowcount


def get(table, id_):
    with _LOCK, _conn() as c:
        return _decode(c.execute(f"SELECT * FROM {table} WHERE id=?", (id_,)).fetchone())


def find(table, where="1=1", params=(), order="rowid DESC", limit=200):
    with _LOCK, _conn() as c:
        rows = c.execute(f"SELECT * FROM {table} WHERE {where} ORDER BY {order} LIMIT {int(limit)}", params).fetchall()
        return [_decode(r) for r in rows]


def kv_get(key, default=None):
    with _LOCK, _conn() as c:
        row = c.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default


def kv_set(key, value):
    with _LOCK, _conn() as c:
        c.execute("INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                  (key, json.dumps(value)))


def kv_delete(key):
    with _LOCK, _conn() as c:
        c.execute("DELETE FROM kv WHERE key=?", (key,))
