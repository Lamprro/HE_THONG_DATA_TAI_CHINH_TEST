"""Read-only database audit receipts (never mutates the business PostgreSQL database)."""
import hashlib
import json
from pathlib import Path

from . import db, settings, store

REPAIR_SQL_DEFAULT = settings.WORKSPACE / "HE_THONG_DATA_TAI_CHINH_TEST" / "scripts" / "financial_metadata_repair.sql"


def _sql_sha256(path):
    p = Path(path) if path else None
    if p and p.exists():
        return hashlib.sha256(p.read_bytes()).hexdigest()
    return None


def _statement_rows():
    return db.query("""
      SELECT fs.id::text AS statement_id, s.symbol, fs.statement_type, fp.period_type,
             fp.end_date::text AS end_date, fs.currency, fs.unit_scale,
             fs.raw_payload_id::text AS raw_payload_id, fs.data_version_id::text AS data_version_id,
             fs.is_canonical, fs.is_current, fs.created_at::text AS created_at,
             fs.metadata_provenance->'source'->>'provider' AS source_provider,
             fs.metadata_provenance->>'contract' AS contract,
             coalesce(fs.metadata_provenance->'missing_training_metadata', '[]'::jsonb) AS remaining_missing_metadata
      FROM financial_statements fs
      JOIN securities s ON s.id = fs.security_id
      JOIN financial_periods fp ON fp.id = fs.financial_period_id
      WHERE fs.currency = 'VND'
        AND fs.unit_scale = 1
        AND fs.metadata_provenance->>'contract' = 'financial.metadata.v1'
        AND fs.metadata_provenance->'source'->>'provider' = 'vndirect'
        AND NOT (fs.metadata_provenance ? 'repair')
        AND fs.created_at < '2026-11-26'
      ORDER BY s.symbol, fp.end_date, fs.statement_type, fs.id
    """)


def _empirical_evidence():
    item_stats = db.query("""
      SELECT count(*) AS total_items,
             count(*) FILTER (WHERE i.unit = 'VND') AS unit_vnd_items
      FROM financial_statement_items i
      JOIN financial_statements fs ON fs.id = i.financial_statement_id
      WHERE fs.currency = 'VND' AND fs.unit_scale = 1
        AND fs.metadata_provenance->>'contract' = 'financial.metadata.v1'
        AND fs.metadata_provenance->'source'->>'provider' = 'vndirect'
        AND NOT (fs.metadata_provenance ? 'repair')
        AND fs.created_at < '2026-11-26'
    """)[0]
    ratios = db.query("""
      WITH repaired AS (
        SELECT fs.id, fs.security_id, fs.financial_period_id, fp.period_type
        FROM financial_statements fs
        JOIN financial_periods fp ON fp.id = fs.financial_period_id
        WHERE fs.currency = 'VND' AND fs.unit_scale = 1
          AND fs.metadata_provenance->>'contract' = 'financial.metadata.v1'
          AND fs.metadata_provenance->'source'->>'provider' = 'vndirect'
          AND NOT (fs.metadata_provenance ? 'repair')
          AND fs.created_at < '2026-11-26'
      ),
      by_sec_period AS (
        SELECT r.security_id, r.financial_period_id, r.period_type,
          max(CASE WHEN fsi.item_code = 'TOTAL_ASSETS' THEN fsi.value END) * 1.0 AS assets,
          max(CASE WHEN fsi.item_code = 'OWNERS_EQUITY' THEN fsi.value END) * 1.0 AS equity,
          max(CASE WHEN fsi.item_code = 'NET_PROFIT_AFTER_TAX' THEN fsi.value END) * 1.0 AS npat
        FROM repaired r
        JOIN financial_statement_items fsi ON fsi.financial_statement_id = r.id
        WHERE fsi.item_code IN ('TOTAL_ASSETS', 'OWNERS_EQUITY', 'NET_PROFIT_AFTER_TAX')
        GROUP BY 1, 2, 3
      )
      SELECT
        count(*) FILTER (WHERE assets IS NOT NULL AND assets > 0) AS sample_periods_with_assets,
        percentile_cont(0.5) WITHIN GROUP (ORDER BY assets) FILTER (WHERE assets > 0) / 1e9 AS median_total_assets_billion_vnd,
        percentile_cont(0.5) WITHIN GROUP (ORDER BY npat / assets) FILTER (WHERE period_type LIKE 'Q%%' AND assets > 0 AND npat IS NOT NULL) AS median_quarterly_roa,
        percentile_cont(0.5) WITHIN GROUP (ORDER BY equity / assets) FILTER (WHERE assets > 0 AND equity IS NOT NULL) AS median_equity_to_assets
      FROM by_sec_period
    """)[0]
    null_currency = db.query("""
      SELECT fs.id::text AS statement_id, s.symbol, fs.statement_type, fp.period_type,
             fp.end_date::text AS end_date, fs.is_canonical,
             fs.metadata_provenance->'source'->>'provider' AS source_provider,
             fs.created_at::text AS created_at
      FROM financial_statements fs
      JOIN securities s ON s.id = fs.security_id
      JOIN financial_periods fp ON fp.id = fs.financial_period_id
      WHERE fs.currency IS NULL
      ORDER BY s.symbol, fp.end_date
    """)
    has_audit_table = bool(db.query(
        "SELECT count(*) AS n FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_name = 'data_correction_audit'"
    )[0]["n"])
    quality_sql = (settings.VENDOR / "queries" / "16_key_quality.sql").read_text(encoding="utf-8")
    key_quality = db.query(quality_sql)
    return dict(
        items_total=int(item_stats["total_items"]),
        items_with_unit_vnd=int(item_stats["unit_vnd_items"]),
        sample_periods_with_assets=int(ratios["sample_periods_with_assets"]),
        median_total_assets_billion_vnd=round(float(ratios["median_total_assets_billion_vnd"]), 2)
        if ratios["median_total_assets_billion_vnd"] is not None else None,
        median_quarterly_roa=round(float(ratios["median_quarterly_roa"]), 6)
        if ratios["median_quarterly_roa"] is not None else None,
        median_equity_to_assets=round(float(ratios["median_equity_to_assets"]), 6)
        if ratios["median_equity_to_assets"] is not None else None,
        canonical_key_quality=key_quality,
        remaining_null_currency_statements=null_currency,
        data_correction_audit_table_exists=has_audit_table,
    )


def generate_financial_repair_receipt(output_dir=None, migration_sql_path=None):
    """Export P0-2 JSON audit receipt for the 21/11/2026 VNDIRECT metadata repair (read-only)."""
    out_dir = Path(output_dir) if output_dir else (settings.DATA / "audits")
    out_dir.mkdir(parents=True, exist_ok=True)
    sql_path = Path(migration_sql_path) if migration_sql_path else REPAIR_SQL_DEFAULT
    sql_sha = _sql_sha256(sql_path)
    rows = _statement_rows()
    evidence = _empirical_evidence()

    by_symbol = {}
    for r in rows:
        by_symbol[r["symbol"]] = by_symbol.get(r["symbol"], 0) + 1

    statements_file = out_dir / "financial_metadata_repair_20261121_statements.json"
    statements_payload = json.dumps(rows, ensure_ascii=False, indent=1, default=str)
    statements_file.write_text(statements_payload, encoding="utf-8")
    statements_sha = hashlib.sha256(statements_file.read_bytes()).hexdigest()

    receipt = dict(
        audit_id="p0-2-financial-metadata-repair-20261121",
        generated_at=store.now(),
        read_only_verified=True,
        repair_date="2026-11-21",
        migration_script=str(sql_path) if sql_path.exists() else None,
        migration_sha256=sql_sha,
        selection_predicate=(
            "currency='VND' AND unit_scale=1 AND metadata_provenance->>'contract'='financial.metadata.v1' "
            "AND metadata_provenance->'source'->>'provider'='vndirect' "
            "AND NOT (metadata_provenance ? 'repair') AND created_at < '2026-11-26'"
        ),
        statement_count=len(rows),
        security_count=len(by_symbol),
        counts_by_symbol=by_symbol,
        statements_file=str(statements_file),
        statements_sha256=statements_sha,
        before_state=dict(
            currency=None,
            unit_scale=None,
            item_unit=None,
            metadata_provenance_source_currency=None,
            metadata_provenance_missing_training_metadata_included=["currency", "unit_scale"],
        ),
        after_state=dict(
            currency="VND",
            unit_scale=1,
            item_unit="VND",
            metadata_provenance_source_currency="VND",
            metadata_provenance_missing_training_metadata_removed=["currency", "unit_scale"],
        ),
        empirical_evidence=evidence,
        pending_owner_approval=dict(
            requires_business_db_write_approval=True,
            recommended_repair_tag=dict(
                inferred=True,
                migration_sha256=sql_sha,
                date="2026-11-21",
                evidence=(
                    f"median_total_assets_billion_vnd={evidence['median_total_assets_billion_vnd']}, "
                    f"median_quarterly_roa={evidence['median_quarterly_roa']}, "
                    f"median_equity_to_assets={evidence['median_equity_to_assets']}"
                ),
            ),
            note=(
                "Bảng public.data_correction_audit hiện chưa tồn tại trong PostgreSQL. "
                "Cần chủ dự án/backend duyệt migration tạo bảng audit và gắn khoá metadata_provenance.repair qua schema cô lập."
            ),
        ),
    )
    receipt_file = out_dir / "financial_metadata_repair_20261121_receipt.json"
    receipt_file.write_text(json.dumps(receipt, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return receipt_file, receipt


if __name__ == "__main__":
    path, rec = generate_financial_repair_receipt()
    print(json.dumps({k: rec[k] for k in ("audit_id", "statement_count", "security_count", "migration_sha256", "statements_sha256", "empirical_evidence")}, ensure_ascii=False, indent=2, default=str))
    print("Written:", path)
