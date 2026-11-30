import unittest
from unittest.mock import patch

import pandas as pd
from fastapi.testclient import TestClient

from app.main import app
from app.providers.vnstock_provider import vnstock_provider


class VnStockV6Tests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    @patch("app.providers.vnstock_provider.index_history")
    def test_default_index_route_preserves_kbs_points_and_provenance(self, history):
        history.return_value = {
            "source_url": "https://kbbuddywts.kbsec.com.vn/fixture",
            "data": [{"trading_date": "2026-11-27", "open": 1650, "high": 1655,
                      "low": 1648, "close": 1653, "volume": 100}],
        }
        with patch.object(vnstock_provider, "index_source", "kbs"):
            response = self.client.get(
                "/api/v1/vnstock/indices/VNINDEX/ohlcv?start=2026-11-26&end=2026-11-27"
            )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["source"], "kbs")
        self.assertEqual(data["data"][0]["close"], 1653)
        self.assertEqual(data["source_url"], history.return_value["source_url"])

    @patch("app.providers.vnstock_provider._VNSTOCK_IMPORT_ERROR", None)
    @patch("app.providers.vnstock_provider.Market")
    def test_configured_index_source_uses_the_v6_adapter(self, market):
        index = market.return_value.index.return_value
        index.ohlcv.return_value = pd.DataFrame([{"time": "2026-11-27", "close": 1653}])
        with patch.object(vnstock_provider, "index_source", "fhsc"):
            response = self.client.get(
                "/api/v1/vnstock/indices/VNINDEX/ohlcv?start=2026-11-26&end=2026-11-27"
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["source"], "fhsc")
        market.assert_called_once_with("fhsc")
        index.ohlcv.assert_called_once_with(start="2026-11-26", end="2026-11-27", interval="1D", compat="v5")

    @patch("app.providers.vnstock_provider._VNSTOCK_IMPORT_ERROR", None)
    @patch("app.providers.vnstock_provider.Reference")
    def test_index_constituents_use_ssi(self, reference):
        index = reference.return_value.index.return_value
        index.members.return_value = pd.DataFrame([{"symbol": "FPT", "index_symbol": "VN30"}])
        response = self.client.get("/api/v1/vnstock/indices/VN30/members")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["source"], "ssi")
        reference.assert_called_once_with("ssi")
        reference.return_value.index.assert_called_once_with("VN30")
        index.members.assert_called_once_with()

    def test_statement_rows_keep_the_java_period_unit_and_item_contract(self):
        with patch.object(type(vnstock_provider), "fundamental") as fundamental:
            loader = fundamental.equity.return_value.balance_sheet
            loader.return_value = pd.DataFrame([
                {"period": "2025", "id": "BS_TOTAL_ASSETS", "name": "Tổng tài sản",
                 "order": 1, "unit": "VNĐ", "value": 123456789},
            ])
            response = self.client.get("/api/v1/vnstock/equities/FPT/financials/balance_sheet?period=year")
            loader.assert_called_once_with(period="year", format="long", compat="v5")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["data"][0]["item_id"], "TOTAL_ASSETS")
        self.assertEqual(data["data"][0]["period"], "2025-FY")
        self.assertEqual(data["data"][0]["value"], 123456789)
        self.assertEqual(data["financial_metadata"]["unit_scale"], 1)
        self.assertIsNone(data["financial_metadata"]["published_at"])
