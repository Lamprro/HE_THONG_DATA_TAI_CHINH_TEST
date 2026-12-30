from __future__ import annotations

import unittest

from app.core.market_normalization import (
    MARKET_SCHEMA_VERSION,
    market_contract_metadata,
    normalize_market_records,
)


class MarketNormalizationTests(unittest.TestCase):
    def test_vnstock_daily_prices_are_converted_from_thousand_vnd(self) -> None:
        result = normalize_market_records(
            "vnstock",
            "equity_ohlcv",
            "FPT",
            [
                {
                    "time": "2026-08-03T07:00:00.000",
                    "open": 67.4,
                    "high": 71.7,
                    "low": 67.3,
                    "close": 71.7,
                    "volume": 16_279_100,
                }
            ],
        )[0]

        self.assertEqual(result["trading_date"], "2026-08-03")
        self.assertEqual(result["price_timestamp"], "2026-08-03T00:00:00+07:00")
        self.assertEqual(result["record_type"], "DAILY_CANDLE")
        self.assertEqual(result["interval_code"], "1d")
        self.assertEqual(result["open_price"], 67_400)
        self.assertEqual(result["close_price"], 71_700)
        self.assertEqual(result["volume"], 16_279_100)
        self.assertEqual(result["normalization_warnings"], [])

    def test_vnstock_quote_prices_remain_in_vnd(self) -> None:
        result = normalize_market_records(
            "vnstock",
            "equity_quote",
            "FPT",
            [
                {
                    "symbol": "FPT",
                    "trading_date": "2026-08-28",
                    "open_price": 72_200,
                    "high_price": 74_000,
                    "low_price": 72_200,
                    "close_price": 73_200,
                    "reference_price": 72_200,
                    "ceiling_price": 77_200,
                    "floor_price": 67_200,
                    "volume_accumulated": 10_196_800,
                    "total_value": 749_755_960_000,
                    "foreign_buy_volume": 4_443_191,
                    "foreign_sell_volume": 1_164_400,
                }
            ],
            observed_at="2026-08-31T04:45:55+00:00",
        )[0]

        self.assertEqual(result["record_type"], "QUOTE_SNAPSHOT")
        self.assertEqual(result["interval_code"], "snapshot")
        self.assertEqual(result["price_timestamp"], "2026-08-31T04:45:55+00:00")
        self.assertEqual(result["close_price"], 73_200)
        self.assertEqual(result["trading_value"], 749_755_960_000)
        self.assertEqual(result["foreign_buy_volume"], 4_443_191)
        self.assertEqual(result["source_record"]["close_price"], 73_200)

    def test_cafef_prices_and_values_are_converted_to_vnd(self) -> None:
        result = normalize_market_records(
            "cafef",
            "equity_quote",
            "FPT",
            [
                {
                    "Ngay": "28/08/2026",
                    "Symbol": "FPT",
                    "GiaMoCua": 72.2,
                    "GiaCaoNhat": 74.0,
                    "GiaThapNhat": 72.2,
                    "GiaDongCua": 73.2,
                    "GiaDieuChinh": 73.2,
                    "GiaTriKhopLenh": 749.76,
                    "KhoiLuongKhopLenh": 10_196_800,
                    "GtThoaThuan": 252.19,
                    "KLThoaThuan": 3_305_900,
                }
            ],
            observed_at="2026-08-31T09:25:03+00:00",
        )[0]

        self.assertEqual(result["record_type"], "QUOTE_SNAPSHOT")
        self.assertEqual(result["interval_code"], "snapshot")
        self.assertEqual(result["trading_date"], "2026-08-28")
        self.assertEqual(result["close_price"], 73_200)
        self.assertEqual(result["adjusted_close"], 73_200)
        self.assertEqual(result["trading_value"], 749_760_000_000)
        self.assertEqual(result["put_through_value"], 252_190_000_000)
        self.assertEqual(result["put_through_volume"], 3_305_900)

    def test_missing_trading_date_is_explicitly_reported(self) -> None:
        result = normalize_market_records(
            "vnstock",
            "equity_quote",
            "FPT",
            [{"symbol": "FPT", "close_price": 73_200}],
            observed_at="2026-08-31T04:45:55+00:00",
        )[0]

        self.assertEqual(result["price_timestamp"], "2026-08-31T04:45:55+00:00")
        self.assertIn("missing_trading_date", result["normalization_warnings"])

    def test_quote_and_ohlcv_use_the_same_record_shape(self) -> None:
        daily = normalize_market_records(
            "vnstock",
            "equity_ohlcv",
            "FPT",
            [{"time": "2026-08-28", "close": 73.2}],
        )[0]
        quote = normalize_market_records(
            "cafef",
            "equity_quote",
            "FPT",
            [{"Ngay": "28/08/2026", "GiaDongCua": 73.2}],
            observed_at="2026-08-28T08:00:00+00:00",
        )[0]

        self.assertEqual(set(daily), set(quote))

    def test_contract_metadata_documents_units_and_raw_path(self) -> None:
        metadata = market_contract_metadata()

        self.assertEqual(metadata["schema_version"], MARKET_SCHEMA_VERSION)
        self.assertEqual(metadata["normalization"]["price_unit"], "VND")
        self.assertEqual(
            metadata["normalization"]["interval_codes"]["equity_quote"],
            "snapshot",
        )
        self.assertEqual(
            metadata["normalization"]["source_record_path"],
            "data[].source_record",
        )


if __name__ == "__main__":
    unittest.main()



class DailyHistoryContractRegression(unittest.TestCase):
    def test_normalized_daily_http_routes_reject_ambiguous_dates(self):
        from unittest.mock import patch
        import pandas as pd
        from fastapi.testclient import TestClient
        from app.main import app
        from app.providers.cafef_provider import cafef_provider
        from app.providers.vndirect_provider import vndirect_provider
        from app.providers.vnstock_provider import vnstock_provider

        with TestClient(app) as client:
            for provider, adapter, symbol_key, date_key, close_key, valid_day, invalid_day in [
                ("cafef", cafef_provider, "Symbol", "Ngay", "GiaDongCua", "02/10/2026", "03/10/2026"),
                ("vndirect", vndirect_provider, "code", "date", "close", "2026-10-02", "2026-10-03"),
                ("vnstock", vnstock_provider, "symbol", "time", "close", "2026-10-02", "2026-10-03"),
            ]:
                row = {symbol_key: "FPT", date_key: valid_day, close_key: 73.2}
                path = f"/api/v1/{provider}/equities/FPT/ohlcv?start=2026-10-01&end=2026-10-02"
                for rows, expected in (
                    ([row], 200),
                    ([row, row | {close_key: 74.0}], 502),
                    ([row | {date_key: invalid_day}], 502),
                    ([row | {date_key: None}], 502),
                    ([], 200),
                ):
                    with self.subTest(provider=provider, rows=rows):
                        with patch.object(adapter, "equity_ohlcv", return_value=pd.DataFrame(rows)):
                            response = client.get(path)
                        self.assertEqual(response.status_code, expected, response.text)
                        if expected == 200:
                            self.assertEqual(response.json()["count"], len(rows))
                            if rows:
                                self.assertEqual(response.json()["data"][0]["source_record"][symbol_key], "FPT")

    def test_negative_adjusted_price_or_put_through_is_rejected(self):
        for provider, row in (
            ("vndirect", {"date": "2026-10-02", "adClose": -1}),
            ("cafef", {"Ngay": "02/10/2026", "KLThoaThuan": -1}),
            ("vnstock", {"time": "2026-10-02", "foreign_buy_volume": -1}),
        ):
            with self.subTest(provider=provider):
                with self.assertRaises(ValueError):
                    normalize_market_records(provider, "equity_ohlcv", "FPT", [row])
