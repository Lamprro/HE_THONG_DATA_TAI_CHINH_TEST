from __future__ import annotations

import logging
import os
from datetime import date, timedelta
from functools import cached_property
from pathlib import Path

# Vercel serverless functions can only write to /tmp. VnStock and some of its
# dependencies may initialize user-level config/cache files under $HOME, so
# redirect all writable runtime locations before importing vnstock.
if os.getenv("VERCEL"):
    runtime_home = Path("/tmp/vnstock-runtime")
    config_home = runtime_home / ".config"
    cache_home = runtime_home / ".cache"
    data_home = runtime_home / ".local" / "share"
    mpl_home = runtime_home / ".matplotlib"

    for directory in (runtime_home, config_home, cache_home, data_home, mpl_home):
        directory.mkdir(parents=True, exist_ok=True)

    os.environ["HOME"] = str(runtime_home)
    os.environ["USERPROFILE"] = str(runtime_home)
    os.environ["XDG_CONFIG_HOME"] = str(config_home)
    os.environ["XDG_CACHE_HOME"] = str(cache_home)
    os.environ["XDG_DATA_HOME"] = str(data_home)
    os.environ["MPLCONFIGDIR"] = str(mpl_home)
    os.environ["TMPDIR"] = "/tmp"

import pandas as pd
from app.core.serialization import vietnam_today
from app.providers.kbs_provider import index_history

try:
    from vnstock import Fundamental, Market, Reference
except ImportError as exc:
    Fundamental = Market = Reference = None
    _VNSTOCK_IMPORT_ERROR = exc
else:
    _VNSTOCK_IMPORT_ERROR = None
from app.providers.base import ProviderInfo


LOGGER = logging.getLogger(__name__)


class VnStockUnavailableError(RuntimeError):
    """Raised when the optional VnStock package is absent from this runtime."""

class VnStockUnsupportedError(RuntimeError):
    """Raised for routes removed from the VnStock SDK."""


class VnStockProvider:
    index_source = os.getenv("VNSTOCK_INDEX_SOURCE", "").strip().lower() or "kbs"
    members_source = "ssi"
    equity_source = "fhsc"

    info = ProviderInfo(
        code="vnstock",
        name="VnStock SDK v6",
        adapter="python-library",
        status="active" if _VNSTOCK_IMPORT_ERROR is None else "unavailable",
        auth_required=True,
        capabilities=(
            "ohlcv",
            "quote",
            "company",
            "financial_statements",
            "ratio",
            "index_ohlcv",
            "index_latest",
            "index_members",
        ),
    )

    @staticmethod
    def _require_package() -> None:
        if _VNSTOCK_IMPORT_ERROR is not None:
            raise VnStockUnavailableError(
                "The optional vnstock package is not installed in this runtime."
            ) from _VNSTOCK_IMPORT_ERROR

    @cached_property
    def market(self) -> Market:
        self._require_package()
        return Market(self.equity_source)

    @cached_property
    def reference(self) -> Reference:
        self._require_package()
        return Reference(self.equity_source)

    @cached_property
    def fundamental(self) -> Fundamental:
        self._require_package()
        return Fundamental(self.equity_source)

    def equity_ohlcv(self, symbol: str, start: str, end: str) -> pd.DataFrame:
        equity = self.market.equity(symbol)
        return equity.ohlcv(start=start, end=end, compat="v5")

    def equity_quote(self, symbol: str) -> pd.DataFrame:
        quote = self.market.equity(symbol).quote(compat="v5")
        if quote is None or quote.empty:
            return quote

        date_columns = {"time", "date", "trading_date"}
        if date_columns.intersection(quote.columns):
            return quote

        # VnStock quote rows may omit the trading session date. Resolve it from
        # the daily series instead of allowing callers to treat retrieved_at as
        # the market timestamp (which is incorrect on weekends and holidays).
        try:
            end_date = vietnam_today()
            start_date = end_date - timedelta(days=14)
            history = self.equity_ohlcv(symbol, start_date.isoformat(), end_date.isoformat())
            if history is not None and not history.empty and "time" in history.columns:
                valid_times = history["time"].dropna()
                if not valid_times.empty:
                    quote = quote.copy()
                    quote["trading_date"] = valid_times.max()
        except Exception as exc:  # Quote is still useful; expose a warning downstream.
            LOGGER.warning(
                "Unable to resolve latest VnStock trading date for %s (%s)",
                symbol,
                type(exc).__name__,
            )

        return quote

    def index_ohlcv(
        self,
        index_code: str,
        start: str,
        end: str,
        interval: str = "1D",
        source: str | None = None,
    ) -> pd.DataFrame:
        source = source or self.index_source
        if source == "kbs":
            if interval != "1D":
                raise ValueError("KBS index history supports daily bars only.")
            response = index_history(index_code, date.fromisoformat(start), date.fromisoformat(end))
            df = pd.DataFrame(response["data"])
            df.attrs["source_url"] = response["source_url"]
            return df
        self._require_package()
        market_index = Market(source).index(index_code)
        return market_index.ohlcv(
            start=start,
            end=end,
            interval=interval,
            compat="v5",
        )

    def index_latest(
        self,
        index_code: str,
        start: str,
        end: str,
        source: str | None = None,
    ) -> pd.DataFrame:
        df = self.index_ohlcv(index_code, start, end, "1D", source)
        if df.empty:
            return df

        for column in ("time", "date", "trading_date", "tradingDate"):
            if column not in df.columns:
                continue
            timestamps = pd.to_datetime(df[column], errors="coerce")
            if timestamps.notna().any():
                return df.loc[[timestamps.idxmax()]].reset_index(drop=True)

        # VnStock normally returns daily bars in chronological order. Keep a
        # deterministic fallback if a connector changes/omits its date column.
        return df.tail(1).reset_index(drop=True)

    def index_members(self, index_code: str) -> pd.DataFrame:
        self._require_package()
        result = Reference(self.members_source).index(index_code).members()
        if isinstance(result, pd.DataFrame):
            return result
        if isinstance(result, pd.Series):
            if result.empty:
                return pd.DataFrame()
            if result.index.isin(("symbol", "ticker", "code", "stock_code", "stockCode")).any():
                return result.to_frame().T.reset_index(drop=True)
            if result.map(lambda value: isinstance(value, dict)).all():
                return pd.DataFrame(result.tolist())
            raise ValueError("Unsupported index member Series shape from VnStock")
        if result is None:
            return pd.DataFrame()
        return pd.DataFrame(result)

    def company_info(self, symbol: str) -> pd.DataFrame:
        company = self.reference.company(symbol)
        return company.info()

    def company_news(self, symbol: str) -> pd.DataFrame:
        raise VnStockUnsupportedError("Company news was removed from VnStock SDK v6.")

    def financial_statement(self, symbol: str, statement: str, period: str) -> pd.DataFrame:
        equity = self.fundamental.equity(symbol)
        loader = getattr(equity, statement)
        df = loader(period=period, format="long", compat="v5").dropna(subset=["value"]).copy()
        df["item_id"] = df["id"].str.replace(r"^(BS|IS|CF)_", "", regex=True)
        df["displayOrder"] = df["order"]
        df["period"] = df["period"].astype(str).str.replace(r"^(\d{4})$", r"\1-FY", regex=True)
        df["reportType"] = "ANNUAL" if period == "year" else "QUARTER"
        return df

    def ratio(self, symbol: str, period: str) -> pd.DataFrame:
        equity = self.fundamental.equity(symbol)
        return equity.ratio(period=period)


vnstock_provider = VnStockProvider()
