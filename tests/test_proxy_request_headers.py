import unittest
from starlette.requests import Request
from app.api.v1.proxy import _request_headers

class ProxyRequestHeaderTests(unittest.TestCase):
    def test_hop_by_hop_and_connection_named_headers_are_not_forwarded(self):
        incoming={'connection':'Upgrade, HTTP2-Settings, x-temporary','upgrade':'h2c',
                  'http2-settings':'abc','te':'trailers','trailer':'x-footer','transfer-encoding':'chunked',
                  'x-temporary':'discard','authorization':'Bearer fixture','host':'localhost',
                  'accept':'application/json','x-request-id':'audit-id'}
        request=Request({'type':'http','headers':[(k.encode(),v.encode()) for k,v in incoming.items()]})
        headers=_request_headers(request,{'User-Agent':'Provider adapter'})
        self.assertEqual(headers,{'User-Agent':'Provider adapter','accept':'application/json','x-request-id':'audit-id'})

    def test_defaults_survive_without_connection_header(self):
        request=Request({'type':'http','headers':[(b'accept',b'application/json')]})
        self.assertEqual(_request_headers(request,{'Referer':'https://cafef.vn/'}),
                         {'Referer':'https://cafef.vn/','accept':'application/json'})

    def test_header_override_does_not_send_duplicate_case_variants(self):
        request=Request({'type':'http','headers':[(b'user-agent',b'Client'),(b'accept',b'application/json')]})
        headers=_request_headers(request,{'User-Agent':'Adapter','Accept':'*/*'})
        self.assertEqual(headers,{'user-agent':'Client','accept':'application/json'})



class ProxySecurityRegressionTests(unittest.TestCase):
    def test_official_document_proxy_readonly_for_normalized_code(self):
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        from app.main import app

        with patch("app.api.v1.proxy.httpx.AsyncClient") as upstream:
            with TestClient(app) as client:
                for provider in ("fpt-ir", "FPT-IR", "Eib-Ir", "%20hpg-ir%20"):
                    for method in ("POST", "PUT", "PATCH", "DELETE"):
                        with self.subTest(provider=provider, method=method):
                            response = client.request(method, f"/api/v1/proxy/{provider}/fixture.pdf")
                            self.assertEqual(response.status_code, 405)
                upstream.assert_not_called()

    def test_eib_case_normalization_and_response_hop_headers(self):
        import httpx
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        from app.main import app

        requests = []
        client_kwargs = []
        real_client = httpx.AsyncClient

        class Body(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b"pdf fixture"

        def handle(request):
            requests.append(request)
            return httpx.Response(206, headers=[
                ("Content-Type", "application/pdf"), ("Content-Range", "bytes 0-10/11"),
                ("Content-Length", "11"), ("Connection", "x-transient"),
                ("Connection", "x-hop2, Content-Length"), ("X-Transient", "hidden"),
                ("X-Hop2", "hidden"), ("Authorization", "hidden"), ("Cookie", "hidden"),
                ("Set-Cookie", "hidden"), ("ETag", "fixture-etag"),
            ], stream=Body())

        def factory(**kwargs):
            client_kwargs.append(kwargs)
            return real_client(**kwargs, transport=httpx.MockTransport(handle))

        with patch("app.api.v1.proxy.eib_tls_context", return_value=True) as tls, patch(
            "app.api.v1.proxy.httpx.AsyncClient", side_effect=factory
        ):
            with TestClient(app) as client:
                response = client.get("/api/v1/proxy/EIB-IR/fixture.pdf")
        tls.assert_called_once()
        self.assertTrue(client_kwargs[0]["verify"])
        self.assertEqual(str(requests[0].url), "https://media.eximbank.com.vn/fixture.pdf")
        self.assertEqual(response.status_code, 206)
        self.assertEqual(response.content, b"pdf fixture")
        self.assertEqual(response.headers["content-type"], "application/pdf")
        self.assertEqual(response.headers["content-range"], "bytes 0-10/11")
        self.assertEqual(response.headers["etag"], "fixture-etag")
        self.assertEqual(response.headers["content-length"], "11")
        for key in ("connection", "x-transient", "x-hop2", "authorization", "cookie", "set-cookie"):
            self.assertNotIn(key, response.headers)
