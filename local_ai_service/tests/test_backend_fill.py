"""Backend fill client against a FAKE backend (mock, no network, no DB): login, ingestion, validation, build,
409 retry, OHLC split retry, missing credentials, plan size cap."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError

from lab import backend, readiness


class FakeBackend:
    def __init__(self, rows=None, reject_first=False, conflicts=0, api_body=True):
        self.calls, self.rows, self.reject_first, self.conflicts = [], rows, reject_first, conflicts
        self.validations, self.api_body = 0, api_body

    def __call__(self, req, timeout=0):
        path, method = req.full_url.split("8080", 1)[1], req.get_method()
        body = json.loads(req.data) if req.data else None
        self.calls.append((method, path, body, req.headers.get("Authorization")))
        if path == "/api/auth/login":
            return self.reply(dict(accessToken="jwt-1", tokenType="Bearer"))
        if path.startswith("/api/ingestion-jobs?"):
            return self.reply([dict(code=c, id=c.lower()) for c in backend.BUILD_JOBS.values()])
        if path == "/api/ingestions/manual":
            return self.reply(dict(status="SUCCESS", upstreamStatus=200, rawPayloadId=f"raw{len(self.calls)}"))
        if path.startswith("/api/raw-payloads/"):
            return self.reply(dict(body=dict(data=self.rows)) if self.api_body else dict(id="raw"))
        if path.startswith("/api/admin/validation/"):
            self.validations += 1
            if self.reject_first and self.validations == 1:
                return self.reply(dict(status="REJECTED", failed=1))
            return self.reply(dict(status="ACCEPTED", failed=0, dataVersionId="v1"))
        if path.endswith("/build"):
            if self.conflicts:
                self.conflicts -= 1
                raise HTTPError(req.full_url, 409, "conflict", {}, io.BytesIO(b"locked"))
            return self.reply(dict(status="SUCCESS"))
        raise AssertionError(path)

    @staticmethod
    def reply(obj):
        resp = mock.MagicMock()
        resp.read.return_value = json.dumps(obj).encode()
        resp.__enter__.return_value = resp
        return resp


ROW = dict(date="2026-11-20", open=10, high=11, low=9, close=10.5)
BAD = dict(date="2026-11-21", open=10, high=9, low=9.5, close=10)


class Fill(unittest.TestCase):
    def run_fill(self, fake, items):
        client = backend.Backend("http://x:8080", "u", "p", opener=fake)
        with tempfile.TemporaryDirectory() as tmp, mock.patch("time.sleep"):
            result = backend.fill(items, client, Path(tmp) / "r.json", log=lambda *_: None)
            receipts = json.loads((Path(tmp) / "r.json").read_text())
        return result, receipts

    def test_price_window_goes_through_ingestion_validation_build_with_jwt(self):
        fake = FakeBackend(rows=[ROW])
        result, receipts = self.run_fill(fake, [dict(kind="PRICE", symbol="FPT", start="2026-11-20", end="2026-11-26")])
        self.assertEqual(result["status"], {"BUILT": 1})
        paths = [c[1] for c in fake.calls]
        self.assertEqual(paths[0], "/api/auth/login")
        self.assertIn("/api/ingestions/manual", paths)
        self.assertTrue(any(p.endswith("/versions/v1/build") for p in paths))
        self.assertTrue(all(c[3] == "Bearer jwt-1" for c in fake.calls[1:]))
        body = next(c[2] for c in fake.calls if c[1] == "/api/ingestions/manual")
        self.assertEqual((body["operation"], body["provider"], body["dataSourceCode"]), ("OHLCV", "vndirect", "VNDIRECT"))

    def test_build_conflict_is_retried(self):
        result, _ = self.run_fill(FakeBackend(rows=[ROW], conflicts=2), [dict(kind="INDEX", symbol="VNINDEX", start="2026-11-20", end="2026-11-26")])
        self.assertEqual(result["status"], {"BUILT": 1})

    def test_rejected_ohlc_row_is_skipped_by_split_retry(self):
        fake = FakeBackend(rows=[ROW, BAD], reject_first=True)
        result, receipts = self.run_fill(fake, [dict(kind="PRICE", symbol="FPT", start="2026-11-20", end="2026-11-26")])
        self.assertEqual(receipts[0]["status"], "REJECTED_SPLIT_RETRY")
        self.assertEqual(receipts[0]["rejected_source_days"], ["2026-11-21"])
        windows = [(r["item"]["start"], r["item"]["end"]) for r in receipts[1:]]
        self.assertEqual(windows, [("2026-11-20", "2026-11-20"), ("2026-11-22", "2026-11-26")])

    def test_empty_source_is_not_an_error(self):
        result, _ = self.run_fill(FakeBackend(rows=[]), [dict(kind="PRICE", symbol="FPT", start="2026-11-22", end="2026-11-23")])
        self.assertEqual(result["status"], {"NO_ROWS_FROM_SOURCE": 1})

    def test_missing_credentials_stop_before_any_write(self):
        for username, password in (("", ""), ("u", ""), ("", "p"), ("  ", "p"), ("u", "  ")):
            with self.subTest(username=bool(username.strip()), password=bool(password.strip())):
                fake = FakeBackend(rows=[ROW])
                client = backend.Backend("http://x:8080", username, password, opener=fake)
                self.assertFalse(client.credentials_configured)
                with self.assertRaisesRegex(backend.BackendError, "MISSING_CREDENTIALS"):
                    client.login()
                self.assertEqual(fake.calls, [])
        self.assertTrue(backend.Backend("http://x:8080", "u", "p", opener=FakeBackend()).credentials_configured)

    def test_plan_size_cap(self):
        items = [dict(kind="PRICE", symbol=f"S{i}", start="2026-11-20", end="2026-11-26") for i in range(5)]
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(backend.BackendError):
            backend.fill(items, backend.Backend("http://x:8080", "u", "p", opener=FakeBackend()), Path(tmp) / "r.json", max_windows=3)

    def test_body_missing_over_http_is_read_from_database(self):
        fake = FakeBackend(rows=None, api_body=False)
        client = backend.Backend("http://x:8080", "u", "p", opener=fake, raw_reader=lambda rid: dict(data=[ROW]))
        with tempfile.TemporaryDirectory() as tmp, mock.patch("time.sleep"):
            result = backend.fill([dict(kind="PRICE", symbol="ACB", start="2026-10-17", end="2026-11-26")], client,
                                  Path(tmp) / "r.json", log=lambda *_: None)
        self.assertEqual(result["status"], {"BUILT": 1})

    def test_many_long_empty_windows_abort(self):
        items = [dict(kind="PRICE", symbol=f"S{i}", start="2026-10-17", end="2026-11-26") for i in range(8)]
        with self.assertRaises(backend.BackendError) as ctx:
            self.run_fill(FakeBackend(rows=[]), items)
        self.assertIn("SOURCE_EMPTY_SUSPICIOUS", str(ctx.exception))

    def test_cancel_stops_before_next_call(self):
        fake = FakeBackend(rows=[ROW])
        client = backend.Backend("http://x:8080", "u", "p", opener=fake)
        with tempfile.TemporaryDirectory() as tmp, mock.patch("time.sleep"), self.assertRaises(backend.Cancelled):
            backend.fill([dict(kind="PRICE", symbol="A", start="2026-11-20", end="2026-11-26")], client,
                         Path(tmp) / "r.json", log=lambda *_: None, cancelled=lambda: True)
        self.assertEqual(fake.calls, [])

    def test_connection_reset_is_retried(self):
        fake = FakeBackend(rows=[ROW])
        state = dict(failed=False)

        def flaky(req, timeout=0):
            if req.full_url.endswith("/build") and not state["failed"]:
                state["failed"] = True
                raise ConnectionResetError(10054, "forcibly closed")
            return fake(req, timeout)
        result, _ = self.run_fill(flaky, [dict(kind="FINANCIAL", symbol="ACB", statement="income-statement")])
        self.assertEqual(result["status"], {"BUILT": 1})

    def test_transient_502_is_retried(self):
        fake = FakeBackend(rows=[ROW])
        state = dict(failed=False)

        def flaky(req, timeout=0):
            if req.full_url.endswith("/api/ingestions/manual") and not state["failed"]:
                state["failed"] = True
                raise HTTPError(req.full_url, 502, "bad gateway", {}, io.BytesIO(b"upstream timeout"))
            return fake(req, timeout)
        result, _ = self.run_fill(flaky, [dict(kind="FINANCIAL", symbol="HPG", statement="balance-sheet")])
        self.assertEqual(result["status"], {"BUILT": 1})

    def test_already_activated_version_on_build_retry_400_is_treated_as_built(self):
        fake = FakeBackend(rows=[ROW])

        def already_built(req, timeout=0):
            if req.full_url.endswith("/build"):
                raise HTTPError(req.full_url, 400, "bad request", {}, io.BytesIO(b"Requires an ACTIVE data version"))
            return fake(req, timeout)
        client = backend.Backend("http://x:8080", "u", "p", opener=already_built,
                                 version_status_reader=lambda vid: "ACTIVATED")
        with tempfile.TemporaryDirectory() as tmp, mock.patch("time.sleep"):
            result = backend.fill([dict(kind="FINANCIAL", symbol="HPG", statement="balance-sheet")], client,
                                  Path(tmp) / "r.json", log=lambda *_: None)
            receipts = json.loads((Path(tmp) / "r.json").read_text())
        self.assertEqual(result["status"], {"BUILT": 1})
        self.assertTrue(receipts[0]["build"]["alreadyActivated"])

    def test_index_windows_are_split_by_year(self):
        windows = backend.split_windows(dict(kind="INDEX", symbol="VN30", start="2025-12-20", end="2026-01-10"))
        self.assertEqual([(w["start"], w["end"]) for w in windows], [("2025-12-20", "2025-12-31"), ("2026-01-01", "2026-01-10")])


class Dates(unittest.TestCase):
    def test_financial_deadline(self):
        from datetime import date
        self.assertEqual(readiness.required_financial_quarter(date(2026, 11, 26)), date(2026, 9, 30))
        self.assertEqual(readiness.required_financial_quarter(date(2026, 11, 10)), date(2026, 6, 30))

    def test_last_complete_session(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("Asia/Ho_Chi_Minh")
        self.assertEqual(str(readiness.last_complete_session(datetime(2026, 11, 26, 10, tzinfo=tz))), "2026-11-25")
        self.assertEqual(str(readiness.last_complete_session(datetime(2026, 11, 29, 16, tzinfo=tz))), "2026-11-27")


if __name__ == "__main__":
    unittest.main()
