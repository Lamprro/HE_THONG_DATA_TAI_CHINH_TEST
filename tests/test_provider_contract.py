"""Provider contract and proxy matrix; every upstream is an in-process mock transport."""
import os
import unittest
from datetime import date
from unittest.mock import patch

import httpx
import pandas as pd
from fastapi.testclient import TestClient

from app.core.market_normalization import normalize_market_records
from app.core.proxy import _DEFAULT_PROVIDERS
from app.main import app
from app.providers.cafef_provider import cafef_provider
from app.providers.macro_provider import MacroUpstreamError, normalize_bis, observations
from app.providers.vndirect_provider import vndirect_provider

CANARY = "canary-7f3e-DO-NOT-LEAK"


def transport(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


class NormalizationTests(unittest.TestCase):
    def test_utc_timestamp_keeps_the_vietnam_trading_date(self):
        # pandas serialises a +07:00 midnight as 17:00Z on the previous day.
        for raw in ("2026-12-29T17:00:00.000Z", "2026-12-30T00:00:00+07:00", "2026-12-30T00:00:00.000", "30/12/2026"):
            with self.subTest(raw=raw):
                row = normalize_market_records("vnstock", "equity_ohlcv", "FPT", [{"time": raw, "close": 73.2}])[0]
                self.assertEqual(row["trading_date"], "2026-12-30")
                self.assertEqual(row["price_timestamp"], "2026-12-30T00:00:00+07:00")

    def test_adjusted_price_is_never_presented_as_the_traded_price(self):
        row = normalize_market_records("vndirect", "equity_ohlcv", "FPT", [
            {"code": "FPT", "date": "2026-10-02", "adOpen": 60, "adHigh": 62, "adLow": 59, "adClose": 61}])[0]
        for field in ("open_price", "high_price", "low_price", "close_price"):
            self.assertIsNone(row[field], field)
        self.assertEqual(row["adjusted_close"], 61000)
        self.assertIn("missing_close_price", row["normalization_warnings"])

    def test_null_and_zero_stay_distinct_for_every_provider(self):
        for provider, day, close, volume in (("vnstock", "time", "close", "volume"),
                                             ("vndirect", "date", "close", "nmVolume"),
                                             ("cafef", "Ngay", "GiaDongCua", "KhoiLuongKhopLenh")):
            rows = normalize_market_records(provider, "equity_ohlcv", "FPT", [
                {day: "2026-10-01", close: 73.2, volume: 0}, {day: "2026-10-02", close: 73.2, volume: None}])
            with self.subTest(provider=provider):
                self.assertEqual([r["volume"] for r in rows], [0, None])
                self.assertEqual(rows[0]["close_price"], 73200)

    def test_cafef_quote_is_the_newest_session_whatever_the_source_order(self):
        rows = [{"Symbol": "FPT", "Ngay": d, "GiaDongCua": c} for d, c in
                (("30/11/2026", 70), ("02/12/2026", 72), ("01/12/2026", 71))]
        with patch.object(cafef_provider, "equity_ohlcv", return_value=pd.DataFrame(rows)):
            self.assertEqual(cafef_provider.equity_quote("FPT").iloc[0]["Ngay"], "02/12/2026")

    def test_vndirect_statement_pagination_is_bounded(self):
        def handler(same_page):
            def handle(request):
                if request.url.path.endswith("financial_models"):
                    return httpx.Response(200, json={"data": [
                        {"modelType": 1, "modelTypeName": "BALANCESHEET", "itemCode": 1}]})
                size = int(request.url.params["size"])
                page = int(request.url.params["page"])
                self.assertLess(page, 150, "pagination is not bounded")
                start = 0 if same_page else page * size
                return httpx.Response(200, json={"data": [
                    {"code": "FPT", "modelType": 1, "reportType": "QUARTER", "fiscalDate": "2026-09-30",
                     "itemCode": start + i, "numericValue": 1} for i in range(size)]})
            return handle
        for same_page, message in ((True, "repeated page"), (False, "safety cap")):
            with self.subTest(message=message), transport(handler(same_page)) as client, \
                    patch.object(vndirect_provider, "client", client):
                with self.assertRaisesRegex(ValueError, message):
                    vndirect_provider.balance_sheet("FPT")


class ErrorContractTests(unittest.TestCase):
    def test_upstream_failure_is_502_without_upstream_text(self):
        client = TestClient(app)
        failures = (
            lambda r: httpx.Response(500, text=CANARY),
            lambda r: httpx.Response(301, headers={"location": "https://other.example/?token=" + CANARY}),
            lambda r: (_ for _ in ()).throw(httpx.ConnectError(CANARY, request=r)),
            lambda r: httpx.Response(200, json={"Success": False, "Message": CANARY, "data": CANARY}),
        )
        window = "?start=2026-10-01&end=2026-10-02"
        for name, adapter in (("cafef", cafef_provider), ("vndirect", vndirect_provider)):
            for index, failure in enumerate(failures):
                with self.subTest(provider=name, failure=index), transport(failure) as upstream, \
                        patch.object(adapter, "client", upstream), self.assertLogs(level="DEBUG") as logs:
                    response = client.get(f"/api/v1/{name}/equities/FPT/ohlcv{window}")
                    self.assertNotIn(CANARY, "\n".join(logs.output))
                    self.assertEqual(response.status_code, 502)
                    self.assertEqual(response.json()["detail"]["provider"], name)
                    self.assertTrue(response.json()["detail"]["provider_error"])
                    self.assertNotIn(CANARY, response.text)

    def test_timeout_is_distinguished_from_other_failures(self):
        def timeout(request):
            raise httpx.ReadTimeout("slow", request=request)
        client = TestClient(app)
        for name, adapter in (("cafef", cafef_provider), ("vndirect", vndirect_provider)):
            with self.subTest(provider=name), transport(timeout) as upstream, patch.object(adapter, "client", upstream):
                response = client.get(f"/api/v1/{name}/equities/FPT/quote")
                self.assertEqual(response.status_code, 504)

    def test_sponsor_package_error_does_not_echo_its_key(self):
        client = TestClient(app)
        with patch("app.api.v1.news.vnstock_news_provider.latest", side_effect=RuntimeError("api_key=" + CANARY)):
            response = client.get("/api/v1/vnstock-news/latest")
        self.assertEqual(response.status_code, 502)
        self.assertNotIn(CANARY, response.text)

    def test_bad_index_or_foreign_source_is_upstream_error_not_client_error(self):
        client = TestClient(app)
        window = "?start=2026-10-01&end=2026-10-02"
        broken = {"Success": True, "Data": {"TotalCount": 2, "Data": []}}
        with patch("app.providers.cafef_index_provider.httpx.Client",
                   return_value=transport(lambda r: httpx.Response(200, json=broken))):
            self.assertEqual(client.get("/api/v1/cafef/indices/VNINDEX/ohlcv" + window).status_code, 502)
        with transport(lambda r: httpx.Response(200, json=broken)) as upstream, \
                patch.object(cafef_provider, "client", upstream):
            self.assertEqual(client.get("/api/v1/cafef/equities/FPT/foreign-trades" + window).status_code, 502)
        with patch("app.providers.kbs_provider.httpx.Client",
                   return_value=transport(lambda r: httpx.Response(200, json={"symbol": "VN30"}))):
            self.assertEqual(client.get("/api/v1/kbs/indices/VNINDEX/ohlcv" + window).status_code, 502)
        # The caller's own mistakes remain 4xx.
        self.assertEqual(client.get("/api/v1/cafef/indices/FAKE/ohlcv" + window).status_code, 400)
        self.assertEqual(client.get("/api/v1/kbs/indices/FAKE/ohlcv" + window).status_code, 400)
        self.assertEqual(client.get("/api/v1/cafef/equities/F_T/foreign-trades" + window).status_code, 422)


class MacroTests(unittest.TestCase):
    HEADER = "FREQ,REF_AREA,CURRENCY,COLLECTION,TIME_PERIOD,OBS_VALUE,UNIT_MULT\n"

    def test_missing_bis_period_is_missing_not_interpolated(self):
        body = self.HEADER + "Q,VN,VND,A,2024-Q1,24000,0\nQ,VN,VND,A,2024-Q2,NaN,0\nQ,VN,VND,A,2024-Q3,,0\n"
        series = normalize_bis(body, date(2024, 1, 1), date(2024, 12, 31))[0]
        self.assertEqual([o["period"] for o in series["observations"]], ["2024-Q1"])
        self.assertEqual(series["missing_periods"], ["2024-Q2", "2024-Q3"])

    def test_malformed_rows_are_reported_as_upstream_errors(self):
        window = date(2024, 1, 1), date(2024, 12, 31)
        for provider, response in (
            ("worldbank", httpx.Response(200, json=[{"pages": 1}, ["text"]])),
            ("worldbank", httpx.Response(200, json=[{"pages": 1}, [{"indicator": None}]])),
            ("bis", httpx.Response(200, text=self.HEADER + "Q,VN,VND,A,2024-Q1\n")),
        ):
            with self.subTest(provider=provider), transport(lambda r, response=response: response) as client:
                with self.assertRaises(MacroUpstreamError):
                    observations(provider, "VNM", *window, client)


class ProxyMatrixTests(unittest.TestCase):
    """The only host ever contacted is the allowlisted one, and no caller credential reaches it."""

    def call(self, path, method="GET", headers=None, respond=None):
        seen = []
        real = httpx.AsyncClient

        class Body(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b"{}"

        def handle(request):
            seen.append(request)
            return respond(request) if respond else httpx.Response(200, stream=Body())

        with patch.dict(os.environ, {"APP_ENV": "test", "PYTHON_SERVICE_TOKEN": "", "PROXY_PROVIDER_BASE_URLS_JSON": ""}), \
                patch("app.api.v1.proxy.httpx.AsyncClient",
                      side_effect=lambda **kw: real(**kw, transport=httpx.MockTransport(handle))), \
                patch("app.api.v1.proxy.eib_tls_context", return_value=True), TestClient(app) as client:
            response = client.request(method, "/api/v1/proxy/" + path, headers=headers, follow_redirects=False)
        return response, seen

    def test_only_allowlisted_hosts(self):
        for code, provider in _DEFAULT_PROVIDERS.items():
            response, seen = self.call(code + "/safe/file.json?x=1")
            with self.subTest(code=code):
                self.assertEqual(response.status_code, 200)
                self.assertEqual([str(r.url) for r in seen], [provider.base_url + "/safe/file.json?x=1"])
        for code in ("evil", "evil.example", "vndirect.evil.example", "vndirect@evil.example", "192.168.0.1", "localhost"):
            response, seen = self.call(code + "/safe")
            with self.subTest(code=code):
                self.assertEqual((response.status_code, seen), (404, []))

    def test_ambiguous_paths_never_reach_upstream(self):
        for path in ("https://evil.example/x", "https:%2f%2fevil.example/x", "//evil.example/x", "%2f%2fevil.example/x",
                     "%252f%252fevil.example/x", "%2e%2e/x", "a/%2e%2e/%2e%2e/x", "%252e%252e/x", "%25252e%25252e/x",
                     "..%2fx", "..%5cx", "a%5c..%5cx", "..;/x", "a/..;v=1/x", "%2e%2e%3b/x", "a%00b", "a%0d%0aHost:evil", "a%23b", "a%3fb"):
            response, seen = self.call("vndirect/" + path)
            with self.subTest(path=path):
                self.assertIn(response.status_code, (400, 404))  # 404: a CR/LF path matches no route
                self.assertEqual(seen, [])

    def test_redirect_is_not_followed(self):
        class Empty(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b""
        for status in (301, 302, 303, 307, 308):
            response, seen = self.call("vndirect/x", respond=lambda r, status=status: httpx.Response(
                status, headers={"location": "http://169.254.169.254/latest"}, stream=Empty()))
            with self.subTest(status=status):
                self.assertEqual(response.status_code, status)
                self.assertEqual([r.url.host for r in seen], ["api-finfo.vndirect.com.vn"])

    def test_credentials_and_client_identity_are_not_forwarded(self):
        names = ("Authorization", "Proxy-Authorization", "Cookie", "X-Api-Key", "Api-Key", "X-Auth-Token",
                 "X-Access-Token", "X-Service-Token", "X-CSRF-Token", "X-Client-Secret", "X-Forwarded-For",
                 "Forwarded", "X-Real-IP")
        for name in names:
            _, seen = self.call("cafef/x", headers={name: CANARY, "X-Request-Id": "audit", "If-None-Match": "etag"})
            with self.subTest(name=name):
                self.assertNotIn(CANARY, str(seen[0].headers.raw))
                self.assertEqual(seen[0].headers["x-request-id"], "audit")
                self.assertEqual(seen[0].headers["if-none-match"], "etag")


class SourceRedirectTests(unittest.TestCase):
    def test_redirects_stay_within_the_source(self):
        from app.news.sources import CafeFNewsSource
        from app.providers import cafef_index_provider
        from app.providers.cafef_provider import CafeFProvider
        from app.providers.vndirect_provider import VnDirectProvider
        captured, real = [], httpx.Client

        def build(**options):
            captured.append(options)
            return real(**options)

        with patch("httpx.Client", side_effect=build):
            clients = [(VnDirectProvider().client, "https://api-finfo.vndirect.com.vn/v4/x"),
                       (CafeFProvider().client, "https://s.cafef.vn/x"), (CafeFNewsSource().client, "https://cafef.vn/x")]
            with patch.object(real, "get", side_effect=ValueError), self.assertRaises(ValueError):
                cafef_index_provider.index_history("VNINDEX", date(2026, 1, 5), date(2026, 1, 6))
        clients.append((real(**captured[-1]), "https://cafef.vn/x"))
        for client, start in clients:
            for location, allowed in (("/next", True), ("http://169.254.169.254/latest", False), ("https://evil.example/x", False),
                                      (f"https://{httpx.URL(start).host}:8443/x", False)):
                seen = []

                def handle(request):
                    seen.append(request.url.host)
                    return httpx.Response(302, headers={"location": location}) if len(seen) == 1 else httpx.Response(200)

                client._transport, client._mounts = httpx.MockTransport(handle), {}
                with self.subTest(start=start, location=location):
                    if allowed:
                        self.assertEqual(client.get(start).status_code, 200)
                    else:
                        with self.assertRaisesRegex(ValueError, "outside its allowed list"):
                            client.get(start)
                        self.assertEqual(len(seen), 1)


if __name__ == "__main__":
    unittest.main()
