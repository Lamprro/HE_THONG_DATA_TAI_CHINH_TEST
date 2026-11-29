"""Read-only data readiness + gap detection.

Readiness rules are the same as rank-v3 (`verify_market_expansion.py`): a stock is eligible with >=1200 sessions
since 2021-01-01, >=95% of the reference calendar, data near both window edges; VNINDEX/VN30 need >=95% of the
calendar from 2016 without OHLC/lineage defects; the market must have no canonical OHLC failures.

Gap detection adds what is needed to retrain on fresh data: price/index tails after the last canonical session and
financial statements older than the latest quarter whose publication deadline (quarter end + 45 days) has passed.
"""
from collections import Counter
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import db, settings

HOSE_SUSPENSIONS = {date(2018, 1, 23), date(2018, 1, 24)}
INDEXES = ("VNINDEX", "VN30")


def last_complete_session(now=None):
    """Last weekday whose trading session is complete (Vietnam time). Holidays are resolved by the provider."""
    now = now or datetime.now(ZoneInfo(settings.TIMEZONE))
    day = now.date() if now.hour >= settings.MARKET_CLOSE_HOUR else now.date() - timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def required_financial_quarter(today):
    """Latest quarter end whose 45-day publication deadline has passed."""
    q_end = date(today.year, ((today.month - 1) // 3) * 3 + 1, 1) - timedelta(days=1)
    while q_end + timedelta(days=45) > today:
        q_end = date(q_end.year, ((q_end.month - 1) // 3) * 3 + 1, 1) - timedelta(days=1)
    return q_end


def market_dates():
    rows = db.query("""
      SELECT s.symbol, (m.price_timestamp AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS day
      FROM market_prices m JOIN securities s ON s.id=m.security_id
      JOIN raw_payloads r ON r.id=m.raw_payload_id
      JOIN data_versions v ON v.id=m.data_version_id AND v.status='ACTIVATED'
      WHERE m.is_canonical AND m.interval_code='1d' AND m.adjusted_close>0 AND m.price_basis='UNADJUSTED'""")
    dates = {}
    for r in rows:
        day = r["day"].isoformat()
        if day in dates.setdefault(r["symbol"], set()):
            raise ValueError("DUPLICATE_CANONICAL_DATE")
        dates[r["symbol"]].add(day)
    return dates


def coverage(dates, calendar, first, last):
    available = {d for d in dates if first <= d <= last}
    expected = {d for d in calendar if first <= d <= last}
    fraction = len(available & expected) / len(expected) if expected else 0
    early = (date.fromisoformat(first) + timedelta(days=31)).isoformat()
    recent = (date.fromisoformat(last) - timedelta(days=35)).isoformat()
    return dict(rows=len(available), coverage=fraction, first=min(available, default=None),
                last=max(available, default=None),
                eligible=len(available) >= 1200 and fraction >= .95 and
                min(available, default="9999") <= early and max(available, default="") >= recent)


def index_status(start, through, calendar):
    rows = db.query("""
      SELECT i.code, (p.price_timestamp AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS day, ds.code AS source,
             p.open_value o, p.high_value h, p.low_value l, p.close_value c,
             (r.id IS NOT NULL AND v.status='ACTIVATED') AS lineage
      FROM index_prices p JOIN market_indices i ON i.id=p.market_index_id
      JOIN data_sources ds ON ds.id=p.data_source_id
      LEFT JOIN raw_payloads r ON r.id=p.raw_payload_id LEFT JOIN data_versions v ON v.id=p.data_version_id
      WHERE p.is_canonical AND p.interval_code='1d' AND i.code = ANY(%s)""", (list(INDEXES),))
    out = {}
    for code in INDEXES:
        days, invalid = Counter(), []
        for r in (x for x in rows if x["code"] == code and start <= x["day"] <= through):
            days[r["day"]] += 1
            vals = (r["o"], r["h"], r["l"], r["c"])
            if r["day"] in HOSE_SUSPENSIONS or not r["lineage"] or any(v is None for v in vals) \
                    or not (0 < r["l"] <= min(r["o"], r["c"]) <= max(r["o"], r["c"]) <= r["h"]):
                invalid.append(r["day"].isoformat())
        safe = {d for d, n in days.items() if n == 1 and d.isoformat() not in invalid}
        expected = {date.fromisoformat(d) for d in calendar if start.isoformat() <= d <= through.isoformat()}
        expected -= HOSE_SUSPENSIONS
        ratio = len(safe & expected) / len(expected) if expected else 0
        out[code] = dict(first=str(min(safe, default="")), last=str(max(safe, default="")), valid_days=len(safe),
                         coverage=ratio, invalid_days=invalid, duplicate_days=[str(d) for d, n in days.items() if n > 1],
                         ready=bool(safe and ratio >= .95 and not invalid and all(n == 1 for n in days.values())
                                    and min(safe) <= start + timedelta(days=14)
                                    and max(safe) >= through - timedelta(days=35)))
    return out


def financial_latest():
    rows = db.query("""
      SELECT s.symbol, fs.statement_type, max(fp.end_date) AS last_end
      FROM financial_statements fs JOIN financial_periods fp ON fp.id=fs.financial_period_id
      JOIN securities s ON s.id=fs.security_id
      WHERE fs.is_canonical AND fs.statement_type IN ('INCOME_STATEMENT','BALANCE_SHEET') AND fp.period_type LIKE 'Q%%'
      GROUP BY 1,2""")
    out = {}
    for r in rows:
        out.setdefault(r["symbol"], {})[r["statement_type"]] = r["last_end"]
    return out


def check(through=None, target=None):
    through = through or last_complete_session()
    target = target or settings.UNIVERSE_TARGET
    stocks = market_dates()
    votes = Counter(d for days in stocks.values() for d in days)
    calendar = {d for d, n in votes.items() if n >= 2}
    details = {t: coverage(d, calendar, settings.UNIVERSE_WINDOW_START, through.isoformat()) for t, d in stocks.items()}
    indexes = index_status(date(2016, 1, 1), through, calendar)
    bad = db.query("""SELECT count(*) n FROM market_prices WHERE is_canonical AND interval_code='1d' AND
        (low_price>0 AND low_price<=high_price AND open_price BETWEEN low_price AND high_price
         AND close_price BETWEEN low_price AND high_price) IS NOT TRUE""")[0]["n"]
    eligible = sorted(t for t, r in details.items() if r["eligible"])
    return dict(through=through.isoformat(), stock_target=target, stocks_with_prices=len(stocks),
                eligible_stocks=len(eligible), eligible=eligible, stock_details=details, indexes=indexes,
                stock_ohlc_failures=bad,
                ready_to_train=len(eligible) >= target and bad == 0 and all(r["ready"] for r in indexes.values()))


def gaps(report, today=None):
    """Windows that are missing and can be filled through the backend. Only ranges with no canonical rows."""
    through = date.fromisoformat(report["through"])
    today = today or datetime.now(ZoneInfo(settings.TIMEZONE)).date()
    items = []
    for ticker, r in sorted(report["stock_details"].items()):
        if r["last"] and date.fromisoformat(r["last"]) < through:
            items.append(dict(kind="PRICE", symbol=ticker, start=str(date.fromisoformat(r["last"]) + timedelta(days=1)),
                              end=str(through)))
    for code, r in report["indexes"].items():
        if r["last"] and date.fromisoformat(r["last"]) < through:
            items.append(dict(kind="INDEX", symbol=code, start=str(date.fromisoformat(r["last"]) + timedelta(days=1)),
                              end=str(through)))
    need = required_financial_quarter(today)
    for ticker, latest in sorted(financial_latest().items()):
        if ticker not in report["stock_details"]:
            continue
        for statement, kind in (("INCOME_STATEMENT", "income-statement"), ("BALANCE_SHEET", "balance-sheet")):
            if latest.get(statement) is None or latest[statement] < need:
                items.append(dict(kind="FINANCIAL", symbol=ticker, statement=kind,
                                  have=str(latest.get(statement)), need=str(need)))
    return dict(through=str(through), required_financial_quarter=str(need), items=items,
                summary=dict(Counter(i["kind"] for i in items)))
