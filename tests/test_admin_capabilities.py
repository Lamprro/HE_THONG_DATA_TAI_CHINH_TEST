"""Contract-only tests. No upstream requests, business database or synthetic financial rows."""
from fastapi.testclient import TestClient
from app.main import app
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


class AdminCapabilitiesTests(unittest.TestCase):
    def test_capabilities_reflect_deployed_routes_without_claiming_upstream_health(self):
        with TestClient(app) as client:
            response = client.get('/api/v1/capabilities')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIs(data['stateless'], True)
        routes = {row['path'] for row in data['routes']}
        self.assertIn('/api/v1/kbs/indices/{symbol}/ohlcv', routes)
        self.assertIn('/api/v1/cafef/equities/{symbol}/foreign-trades', routes)
        ratio = next(row for row in data['history_contracts'] if row['operation'] == 'RATIO')
        self.assertEqual(ratio['maximum_calendar_years'], 15)
        self.assertTrue(any('not prove' in line for line in data['limitations']))

    def assert_build_commit(self, expected):
        with TestClient(app) as client:
            for route in ("health", "capabilities"):
                with self.subTest(route=route):
                    response = client.get(f"/api/v1/{route}")
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()["build_commit"], expected)

    def test_baked_revision_overrides_runtime_and_vercel_environment(self):
        revision = "a" * 40
        with TemporaryDirectory() as scratch:
            marker = Path(scratch) / ".build-commit"
            marker.write_text(revision + "\n", encoding="ascii")
            with patch("app.api.v1.system._BUILD_COMMIT_FILE", marker), patch.dict(
                os.environ, {"APP_BUILD_COMMIT": "self-hosted", "VERCEL_GIT_COMMIT_SHA": "b" * 40},
                clear=True,
            ):
                self.assert_build_commit(revision)

    def test_absent_marker_preserves_nondocker_revision_precedence(self):
        with TemporaryDirectory() as scratch:
            marker = Path(scratch) / ".build-commit"
            with patch("app.api.v1.system._BUILD_COMMIT_FILE", marker):
                for env, expected in (
                    ({"APP_BUILD_COMMIT": "local"}, "local"),
                    ({"APP_BUILD_COMMIT": "local", "VERCEL_GIT_COMMIT_SHA": "b" * 40}, "b" * 40),
                    ({}, "unknown"),
                ):
                    with self.subTest(env=env), patch.dict(os.environ, env, clear=True):
                        self.assert_build_commit(expected)

    def test_invalid_baked_revision_does_not_fallback_to_environment(self):
        with TemporaryDirectory() as scratch:
            marker = Path(scratch) / ".build-commit"
            with patch("app.api.v1.system._BUILD_COMMIT_FILE", marker), patch.dict(
                os.environ, {"APP_BUILD_COMMIT": "a" * 40}, clear=True
            ):
                for content in (b"", b"self-hosted", b"deadbeef", b"\xff"):
                    with self.subTest(content=content):
                        marker.write_bytes(content)
                        self.assert_build_commit("unknown")
