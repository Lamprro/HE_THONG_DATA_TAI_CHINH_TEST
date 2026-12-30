"""Fill missing data through the REAL running backend (no direct DB writes):

  POST /api/auth/login                      (account with ADMIN role; credentials only from environment variables)
  POST /api/ingestions/manual               provider -> raw payload
  GET  /api/raw-payloads/{id}?includeBody   check the source returned rows
  POST /api/admin/validation/raw-payloads/{id}   validation rules -> data version
  POST /api/ingestion-jobs/{job}/versions/{version}/build   exact-version builder (canonical rows)

Every call is written to a receipt file. Price/index windows are only planned for ranges with no canonical rows.
"""
import json
import os
import time
import uuid
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from . import settings, store

BUILD_JOBS = {"PRICE": "MARKET_PRICE_BUILD", "INDEX": "INDEX_PRICE_BUILD", "FINANCIAL": "FINANCIAL_STATEMENT_BUILD"}
TRANSIENT_HTTP = (429, 502, 503, 504)
Cancelled = store.Cancelled


class BackendError(RuntimeError):
    pass


def read_raw_payload(raw_id):
    from . import db
    rows = db.query("SELECT payload, raw_text FROM raw_payloads WHERE id=%s", (raw_id,))
    if not rows:
        return None
    return rows[0]["payload"] if rows[0]["payload"] is not None else rows[0]["raw_text"]


def read_version_status(version_id):
    try:
        uuid.UUID(str(version_id))
    except ValueError:
        return None
    from . import db
    try:
        rows = db.query("SELECT status FROM data_versions WHERE id=%s", (str(version_id),))
        return rows[0]["status"] if rows else None
    except Exception:
        return None


def _retry_after(exc, default_delay):
    header = exc.headers.get("Retry-After") if getattr(exc, "headers", None) else None
    if header and str(header).strip().isdigit():
        return min(60, max(1, int(str(header).strip())))
    return default_delay


class Backend:
    def __init__(self, base_url=None, username=None, password=None, opener=urlopen, raw_reader="db",
                 version_status_reader="db"):
        if raw_reader == "db":
            raw_reader = read_raw_payload
        if version_status_reader == "db":
            version_status_reader = read_version_status if opener is urlopen else None
        self.raw_reader = raw_reader
        self.version_status_reader = version_status_reader
        self.base = (base_url or settings.BACKEND_URL).rstrip("/")
        self.username = username if username is not None else os.environ.get(settings.BACKEND_USERNAME_ENV)
        self.password = password if password is not None else os.environ.get(settings.BACKEND_PASSWORD_ENV)
        self.opener = opener
        self.token = None
        self.jobs = None

    def _http(self, method, path, body=None, auth=True, timeout=180):
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if auth:
            headers["Authorization"] = "Bearer " + self.token
        data = None if body is None else json.dumps(body).encode()
        for delay in (5, 15, 30, None):
            req = Request(self.base + path, method=method, headers=headers, data=data)
            try:
                with self.opener(req, timeout=timeout) as resp:
                    raw = resp.read()
                    return json.loads(raw) if raw else {}
            except HTTPError as exc:
                msg = exc.read(400).decode(errors="replace")
                if exc.code in TRANSIENT_HTTP and delay is not None:
                    time.sleep(_retry_after(exc, delay))
                    continue
                raise BackendError(f"HTTP {exc.code} {msg}") from None
            except (URLError, ConnectionError, TimeoutError, OSError) as exc:
                # Dropped connections (e.g. a long financial build behind a proxy) are retried; build checks
                # already-activated versions so a server commit before socket drop is handled idempotently.
                if delay is None:
                    reason = getattr(exc, "reason", exc)
                    raise BackendError(f"UNREACHABLE {reason}") from None
                time.sleep(delay)

    def health(self):
        return self._http("GET", "/api/health", auth=False, timeout=10)

    @property
    def credentials_configured(self):
        return bool(self.username and self.username.strip() and self.password and self.password.strip())

    def login(self):
        if not self.credentials_configured:
            raise BackendError(f"MISSING_CREDENTIALS: set {settings.BACKEND_USERNAME_ENV} and "
                               f"{settings.BACKEND_PASSWORD_ENV} for an ADMIN account")
        result = self._http("POST", "/api/auth/login", dict(username=self.username, password=self.password), auth=False)
        if not result.get("accessToken"):
            raise BackendError("LOGIN_WITHOUT_TOKEN")
        self.token = result["accessToken"]
        return dict(token_type=result.get("tokenType"), expires_at=result.get("expiresAt"))

    def call(self, method, path, body=None):
        if self.token is None:
            self.login()
        try:
            return self._http(method, path, body)
        except BackendError as exc:
            if str(exc).startswith("HTTP 401"):  # expired JWT: log in once more
                self.login()
                return self._http(method, path, body)
            raise

    def job_id(self, kind):
        if self.jobs is None:
            self.jobs = {j["code"]: j["id"] for j in self.call("GET", "/api/ingestion-jobs?activeOnly=false")}
        code = BUILD_JOBS[kind]
        if code not in self.jobs:
            raise BackendError("BUILD_JOB_NOT_FOUND " + code)
        return self.jobs[code]

    def fetch(self, body):
        source = self.call("POST", "/api/ingestions/manual", body)
        if source.get("status") != "SUCCESS" or source.get("upstreamStatus") != 200 or not source.get("rawPayloadId"):
            raise BackendError("SOURCE_NOT_SUCCESSFUL " + json.dumps(source)[:300])
        payload = self.raw_body(source["rawPayloadId"])
        rows = payload.get("data") if isinstance(payload, dict) else None
        return source, rows or []

    def raw_body(self, raw_id):
        """The deployed backend does not return raw bodies over HTTP (diagnostics flag off), so the stored payload
        is read from PostgreSQL with the read-only connection. The API body is used when it is available."""
        raw = self.call("GET", f"/api/raw-payloads/{raw_id}?includeBody=true")
        payload = raw.get("body") or raw.get("payload")
        if payload is None and self.raw_reader is not None:
            payload = self.raw_reader(raw_id)
        if isinstance(payload, str):
            payload = json.loads(payload)
        return payload

    def _already_activated(self, version_id):
        return self.version_status_reader is not None and self.version_status_reader(version_id) == "ACTIVATED"

    def validate_and_build(self, raw_id, kind):
        checked = self.call("POST", f"/api/admin/validation/raw-payloads/{raw_id}", {})
        result = dict(validation=checked)
        if checked.get("status") != "ACCEPTED" or checked.get("failed", 0) or not checked.get("dataVersionId"):
            return result
        version_id = checked["dataVersionId"]
        path = f"/api/ingestion-jobs/{self.job_id(kind)}/versions/{version_id}/build"
        for delay in (1, 3, 6, 12, None):
            try:
                result["build"] = self.call("POST", path, {})
                return result
            except BackendError as exc:
                msg = str(exc)
                if msg.startswith(("HTTP 400", "HTTP 409")) and self._already_activated(version_id):
                    result["build"] = dict(status="SUCCESS", alreadyActivated=True)
                    return result
                if delay is None or not msg.startswith("HTTP 409"):
                    raise
                time.sleep(delay)
        return result


def request_body(item):
    if item["kind"] == "PRICE":
        return dict(operation="OHLCV", provider="vndirect", dataSourceCode="VNDIRECT", symbol=item["symbol"],
                    startDate=item["start"], endDate=item["end"], interval="1d", parameters={})
    if item["kind"] == "INDEX":
        return dict(operation="INDEX_OHLCV", provider="cafef", dataSourceCode="CAFEF", symbol=item["symbol"],
                    startDate=item["start"], endDate=item["end"], interval="1d", parameters={})
    return dict(operation="FINANCIAL_STATEMENT", provider="vndirect", dataSourceCode="VNDIRECT",
                symbol=item["symbol"], parameters={"statement": item["statement"]})


def split_windows(item):
    """CafeF index calls are limited to 366 days; keep every window inside one calendar year."""
    if item["kind"] == "FINANCIAL":
        return [item]
    a, b = date.fromisoformat(item["start"]), date.fromisoformat(item["end"])
    out = []
    while a <= b:
        end = min(b, date(a.year, 12, 31))
        out.append(dict(item, start=a.isoformat(), end=end.isoformat()))
        a = end + timedelta(days=1)
    return out


def bad_ohlc_days(rows):
    bad = set()
    for row in rows:
        try:
            v = {k: Decimal(str(row.get(k, row.get(k + "_price")))) for k in ("open", "high", "low", "close")}
            if not (0 < v["low"] <= v["open"] <= v["high"] and v["low"] <= v["close"] <= v["high"]):
                bad.add(date.fromisoformat(str(row["date"])[:10]))
        except (InvalidOperation, KeyError, TypeError, ValueError):
            return None
    return bad


def around(item, bad):
    """Disjoint retry windows skipping source rows rejected for OHLC. Retries still go through validation."""
    a, b = date.fromisoformat(item["start"]), date.fromisoformat(item["end"])
    out, left = [], a
    for day in sorted(d for d in bad if a <= d <= b):
        if left < day:
            out.append(dict(item, start=left.isoformat(), end=(day - timedelta(days=1)).isoformat()))
        left = day + timedelta(days=1)
    if left <= b:
        out.append(dict(item, start=left.isoformat(), end=b.isoformat()))
    return out


def fill(plan_items, backend, receipt_path, log=print, max_windows=None, cancelled=lambda: False, deadline=None):
    """Execute a fill plan sequentially through the backend. Returns a summary; receipts are saved as they go."""
    max_windows = max_windows or settings.FILL_MAX_WINDOWS
    queue = [w for item in plan_items for w in split_windows(item)]
    if len(queue) > max_windows:
        raise BackendError(f"PLAN_TOO_LARGE {len(queue)} > {max_windows}")
    receipts, done, suspicious = [], 0, 0
    while queue:
        try:
            store.check_interrupt(cancelled, deadline)
        except (store.Cancelled, store.JobTimeout):
            log(f"Stopped with {len(queue)} windows left")
            raise
        item = queue.pop(0)
        rec = dict(item=item, body=request_body(item))
        try:
            source, rows = backend.fetch(rec["body"])
            rec.update(raw_payload_id=source["rawPayloadId"], source_rows=len(rows))
            if not rows:
                rec["status"] = "NO_ROWS_FROM_SOURCE"   # holiday / nothing published yet: not an error
                span = (date.fromisoformat(item["end"]) - date.fromisoformat(item["start"])).days \
                    if item["kind"] != "FINANCIAL" else 0
                suspicious = suspicious + 1 if span >= 7 else suspicious
                if suspicious >= 5 and not any(r.get("status") == "BUILT" for r in receipts):
                    raise BackendError("SOURCE_EMPTY_SUSPICIOUS: 5 windows of >=7 days returned no rows")
            else:
                rec.update(backend.validate_and_build(source["rawPayloadId"], item["kind"]))
                build = rec.get("build", {}).get("status")
                if build in ("SUCCESS", "NO_CHANGES"):
                    rec["status"] = "BUILT"
                elif rec["validation"].get("status") == "REJECTED" and item["kind"] in ("PRICE", "INDEX") \
                        and not item.get("retry"):
                    bad = bad_ohlc_days(rows)
                    if bad and len(bad) <= 12:
                        rec["status"], rec["rejected_source_days"] = "REJECTED_SPLIT_RETRY", sorted(map(str, bad))
                        queue[:0] = [dict(w, retry=True) for w in around(item, bad)]
                    else:
                        rec["status"] = "REJECTED"
                else:
                    rec["status"] = "NOT_BUILT"
        except BackendError as exc:
            rec.update(status="ERROR", error=str(exc)[:400])
            if str(exc).startswith(("MISSING_CREDENTIALS", "HTTP 401", "HTTP 403", "UNREACHABLE",
                                    "SOURCE_EMPTY_SUSPICIOUS")):
                receipts.append(rec)
                _save(receipt_path, receipts)
                raise
        receipts.append(rec)
        done += 1
        _save(receipt_path, receipts)
        log(f"{item['kind']} {item['symbol']} {item.get('start', item.get('statement'))}: {rec['status']}")
        time.sleep(.3)
    from collections import Counter
    return dict(windows=done, status=dict(Counter(r["status"] for r in receipts)), receipt=str(receipt_path))


def _save(path, receipts):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(receipts, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    tmp.replace(path)
