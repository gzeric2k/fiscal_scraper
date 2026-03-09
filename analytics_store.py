# -*- coding: utf-8 -*-
"""Analytics-oriented relational layer built on top of financial_reports JSON blobs.

This module keeps raw JSON untouched and builds/maintains a SQL-friendly layer:
- dim_company
- dim_metric
- fact_financial_metric
- analytics_report_state (incremental sync state)
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple


META_KEYS = {
    "calendarYear",
    "reportDate",
    "currency",
    "exchangeRate",
    "estimates",
    "isCommonSize",
    "isRowSelected",
    "isNewReport",
    "isFinal",
}


def ensure_analytics_schema(conn: sqlite3.Connection) -> None:
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS dim_company (
            ticker TEXT PRIMARY KEY,
            fiscal_ticker TEXT,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS dim_metric (
            metric_key TEXT PRIMARY KEY,
            metric_numeric_id INTEGER,
            metric_name TEXT,
            statement_type TEXT,
            category TEXT,
            value_format TEXT,
            is_currency INTEGER,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS fact_financial_metric (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticker TEXT NOT NULL,
            fiscal_ticker TEXT,
            statement_type TEXT NOT NULL,
            period TEXT NOT NULL,
            period_key TEXT,
            report_date TEXT,
            calendar_year INTEGER,
            metric_key TEXT NOT NULL,
            metric_name TEXT,
            value REAL,
            currency TEXT,
            exchange_rate REAL,
            is_estimate INTEGER DEFAULT 0,
            is_common_size INTEGER DEFAULT 0,
            source_key TEXT NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(ticker, statement_type, period, report_date, metric_key, is_estimate, is_common_size),
            FOREIGN KEY(metric_key) REFERENCES dim_metric(metric_key)
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS analytics_report_state (
            source_key TEXT PRIMARY KEY,
            data_hash TEXT NOT NULL,
            processed_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_fact_lookup ON fact_financial_metric(ticker, metric_key, report_date)"
    )
    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_fact_statement_period ON fact_financial_metric(statement_type, period, report_date)"
    )
    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_fact_metric_date ON fact_financial_metric(metric_key, report_date)"
    )
    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_fact_source_key ON fact_financial_metric(source_key)"
    )
    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_dim_metric_name ON dim_metric(metric_name)"
    )
    conn.commit()


def _to_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.replace(",", ""))
        except ValueError:
            return None
    return None


def _safe_year(report_date: Optional[str], fallback: Any) -> Optional[int]:
    if isinstance(fallback, int):
        return fallback
    if isinstance(fallback, str) and fallback.isdigit():
        return int(fallback)
    if (
        isinstance(report_date, str)
        and len(report_date) >= 4
        and report_date[:4].isdigit()
    ):
        return int(report_date[:4])
    return None


def _load_metric_definitions(metrics_json_path: str) -> Dict[str, Dict[str, Any]]:
    with open(metrics_json_path, "r", encoding="utf-8") as f:
        items = json.load(f)
    mapping: Dict[str, Dict[str, Any]] = {}
    for item in items:
        metric_id = item.get("id")
        if metric_id is None:
            continue
        mapping[str(metric_id)] = item
    return mapping


def _upsert_company(cur: sqlite3.Cursor, ticker: str, fiscal_ticker: str) -> None:
    cur.execute(
        """
        INSERT INTO dim_company(ticker, fiscal_ticker, updated_at)
        VALUES(?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(ticker) DO UPDATE SET
            fiscal_ticker = excluded.fiscal_ticker,
            updated_at = CURRENT_TIMESTAMP
        """,
        (ticker, fiscal_ticker),
    )


def _upsert_metric(
    cur: sqlite3.Cursor,
    metric_key: str,
    metric_name: Optional[str],
    statement_type: str,
    metric_def: Optional[Dict[str, Any]] = None,
) -> None:
    numeric_id = int(metric_key) if metric_key.isdigit() else None
    category = metric_def.get("category") if metric_def else None
    value_format = metric_def.get("format") if metric_def else None
    is_currency = 1 if metric_def and metric_def.get("isCurrency") else 0
    metric_name_final = metric_name or (
        metric_def.get("name") if metric_def else metric_key
    )

    cur.execute(
        """
        INSERT INTO dim_metric(
            metric_key, metric_numeric_id, metric_name, statement_type,
            category, value_format, is_currency, updated_at
        ) VALUES(?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(metric_key) DO UPDATE SET
            metric_name = COALESCE(excluded.metric_name, dim_metric.metric_name),
            statement_type = COALESCE(excluded.statement_type, dim_metric.statement_type),
            category = COALESCE(excluded.category, dim_metric.category),
            value_format = COALESCE(excluded.value_format, dim_metric.value_format),
            is_currency = CASE
                WHEN excluded.is_currency IS NOT NULL THEN excluded.is_currency
                ELSE dim_metric.is_currency
            END,
            updated_at = CURRENT_TIMESTAMP
        """,
        (
            metric_key,
            numeric_id,
            metric_name_final,
            statement_type,
            category,
            value_format,
            is_currency,
        ),
    )


def _iter_uk_facts(
    report: Dict[str, Any], statement_type: str, period: str
) -> Iterable[Dict[str, Any]]:
    metrics = report.get("metrics", [])
    metric_map = {
        str(m.get("id")): m.get("name")
        for m in metrics
        if m.get("id") is not None and m.get("name")
    }

    data_by_period = report.get("data", {})
    period_map = {
        "annual": {"Annual"},
        "quarterly": {"Quarterly"},
        "ltm": {"LTM"},
        "semi-annual": {"Semi-Annual"},
    }
    allowed_period_keys = period_map.get(period.lower(), set())

    for period_key, rows in data_by_period.items():
        if allowed_period_keys and period_key not in allowed_period_keys:
            continue
        if not isinstance(rows, list):
            continue

        for row in rows:
            if not isinstance(row, dict):
                continue
            report_date = row.get("reportDate")
            calendar_year = _safe_year(report_date, row.get("calendarYear"))
            currency = row.get("currency")
            exchange_rate = _to_float(row.get("exchangeRate"))
            is_estimate = 1 if row.get("estimates") is not None else 0
            is_common_size = 1 if row.get("isCommonSize") is True else 0

            for key, value in row.items():
                key_str = str(key)
                if key_str in META_KEYS:
                    continue
                # UK data's metric keys are usually numeric ids; keep fallback for present metric_map keys.
                if not key_str.isdigit() and key_str not in metric_map:
                    continue
                numeric_value = _to_float(value)
                if numeric_value is None:
                    continue

                yield {
                    "metric_key": key_str,
                    "metric_name": metric_map.get(key_str, key_str),
                    "period_key": period_key,
                    "report_date": report_date,
                    "calendar_year": calendar_year,
                    "value": numeric_value,
                    "currency": currency,
                    "exchange_rate": exchange_rate,
                    "is_estimate": is_estimate,
                    "is_common_size": is_common_size,
                    "statement_type": statement_type,
                    "period": period,
                }


def _iter_us_facts(
    report: Dict[str, Any], statement_type: str, period: str
) -> Iterable[Dict[str, Any]]:
    as_reported = (
        report.get("pageProps", {})
        .get("financialData", {})
        .get("asReported", {})
        .get("data", {})
    )
    columns = as_reported.get("columns", [])
    rows = as_reported.get("rows", [])
    date_ids = [c.get("id") for c in columns[1:] if c.get("id")]

    for row in rows:
        if not isinstance(row, dict):
            continue
        metric = row.get("metric", {}) if isinstance(row.get("metric"), dict) else {}
        metric_key = str(
            metric.get("id")
            or metric.get("metricId")
            or metric.get("standardizedMetricId")
            or metric.get("metric")
            or metric.get("name")
            or metric.get("label")
            or ""
        ).strip()
        metric_name = (
            metric.get("name")
            or metric.get("metric")
            or metric.get("label")
            or metric_key
        )
        if not metric_key:
            continue

        metric_name_l = str(metric_name).lower()
        is_common_size_metric = 1 if "common size" in metric_name_l else 0
        is_estimate_metric = 1 if "estimate" in metric_name_l else 0

        for date_id in date_ids:
            cell = row.get(date_id)
            currency = None
            exchange_rate = None
            value = None
            if isinstance(cell, dict):
                value = _to_float(cell.get("value"))
                currency = cell.get("currency")
                exchange_rate = _to_float(cell.get("exchangeRate"))
            else:
                value = _to_float(cell)

            if value is None:
                continue

            yield {
                "metric_key": metric_key,
                "metric_name": metric_name,
                "period_key": period.capitalize(),
                "report_date": date_id,
                "calendar_year": _safe_year(date_id, None),
                "value": value,
                "currency": currency,
                "exchange_rate": exchange_rate,
                "is_estimate": is_estimate_metric,
                "is_common_size": is_common_size_metric,
                "statement_type": statement_type,
                "period": period,
            }


def _insert_fact(
    cur: sqlite3.Cursor,
    ticker: str,
    fiscal_ticker: str,
    source_key: str,
    fact: Dict[str, Any],
) -> None:
    cur.execute(
        """
        INSERT INTO fact_financial_metric(
            ticker, fiscal_ticker, statement_type, period, period_key, report_date,
            calendar_year, metric_key, metric_name, value, currency, exchange_rate,
            is_estimate, is_common_size, source_key, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(ticker, statement_type, period, report_date, metric_key, is_estimate, is_common_size)
        DO UPDATE SET
            value = excluded.value,
            metric_name = excluded.metric_name,
            currency = excluded.currency,
            exchange_rate = excluded.exchange_rate,
            source_key = excluded.source_key,
            created_at = CURRENT_TIMESTAMP
        """,
        (
            ticker,
            fiscal_ticker,
            fact["statement_type"],
            fact["period"],
            fact.get("period_key"),
            fact.get("report_date"),
            fact.get("calendar_year"),
            fact["metric_key"],
            fact.get("metric_name"),
            fact.get("value"),
            fact.get("currency"),
            fact.get("exchange_rate"),
            fact.get("is_estimate", 0),
            fact.get("is_common_size", 0),
            source_key,
        ),
    )


def sync_analytics_store(
    conn: sqlite3.Connection,
    metrics_json_path: str,
    ticker: Optional[str] = None,
    force: bool = False,
    limit_reports: Optional[int] = None,
) -> Dict[str, int]:
    ensure_analytics_schema(conn)
    metric_defs = _load_metric_definitions(metrics_json_path)

    cur = conn.cursor()
    params: List[Any] = []
    query = """
        SELECT ticker, fiscal_ticker, statement_type, period, report_date, data_json
        FROM financial_reports
    """
    if ticker:
        query += " WHERE ticker = ?"
        params.append(ticker.upper())
    query += " ORDER BY ticker, statement_type, period"
    if limit_reports is not None:
        query += " LIMIT ?"
        params.append(limit_reports)

    cur.execute(query, tuple(params))
    rows = cur.fetchall()

    processed_reports = 0
    skipped_reports = 0
    inserted_facts = 0

    for row in rows:
        ticker_v, fiscal_ticker, statement_type, period, report_date, data_json = row
        source_key = (
            f"{fiscal_ticker}|{statement_type}|{period}|{report_date or 'FULL_HISTORY'}"
        )
        data_hash = hashlib.sha256(str(data_json).encode("utf-8")).hexdigest()

        cur.execute(
            "SELECT data_hash FROM analytics_report_state WHERE source_key = ?",
            (source_key,),
        )
        prev = cur.fetchone()
        if prev and prev[0] == data_hash and not force:
            skipped_reports += 1
            continue

        try:
            report = json.loads(data_json)
        except (json.JSONDecodeError, TypeError):
            skipped_reports += 1
            continue

        _upsert_company(cur, ticker_v, fiscal_ticker)

        # Remove old facts for this blob scope before re-inserting.
        cur.execute(
            "DELETE FROM fact_financial_metric WHERE ticker = ? AND statement_type = ? AND period = ?",
            (ticker_v, statement_type, period),
        )

        facts_iter: Iterable[Dict[str, Any]]
        if "metrics" in report and "data" in report:
            facts_iter = _iter_uk_facts(report, statement_type, period)
        elif "pageProps" in report:
            facts_iter = _iter_us_facts(report, statement_type, period)
        else:
            facts_iter = []

        for fact in facts_iter:
            metric_key = fact["metric_key"]
            metric_def = metric_defs.get(metric_key)
            _upsert_metric(
                cur,
                metric_key=metric_key,
                metric_name=fact.get("metric_name"),
                statement_type=statement_type,
                metric_def=metric_def,
            )
            _insert_fact(cur, ticker_v, fiscal_ticker, source_key, fact)
            inserted_facts += 1

        cur.execute(
            """
            INSERT INTO analytics_report_state(source_key, data_hash, processed_at)
            VALUES(?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(source_key) DO UPDATE SET
                data_hash = excluded.data_hash,
                processed_at = CURRENT_TIMESTAMP
            """,
            (source_key, data_hash),
        )
        processed_reports += 1

    conn.commit()
    return {
        "processed_reports": processed_reports,
        "skipped_reports": skipped_reports,
        "inserted_facts": inserted_facts,
    }


def search_metrics(
    conn: sqlite3.Connection, search_term: str, limit: int = 50
) -> List[Dict[str, Any]]:
    cur = conn.cursor()
    cur.execute(
        """
        SELECT metric_key, metric_name, statement_type, category, value_format, is_currency
        FROM dim_metric
        WHERE lower(metric_key) LIKE ? OR lower(COALESCE(metric_name, '')) LIKE ?
        ORDER BY metric_name
        LIMIT ?
        """,
        (f"%{search_term.lower()}%", f"%{search_term.lower()}%", limit),
    )
    return [dict(r) for r in cur.fetchall()]


def get_metric_timeseries(
    conn: sqlite3.Connection,
    ticker: str,
    metric_query: str,
    period: str = "annual",
    statement_type: Optional[str] = None,
    limit: int = 20,
) -> List[Dict[str, Any]]:
    cur = conn.cursor()
    base_sql = """
        SELECT
            ticker, statement_type, period, report_date, calendar_year,
            metric_key, metric_name, value, currency, exchange_rate,
            is_estimate, is_common_size
        FROM fact_financial_metric
        WHERE ticker = ?
          AND period = ?
          AND (
              metric_key = ?
              OR lower(metric_key) = lower(?)
              OR lower(COALESCE(metric_name, '')) = lower(?)
              OR lower(COALESCE(metric_name, '')) LIKE ?
          )
    """
    params: List[Any] = [
        ticker.upper(),
        period,
        metric_query,
        metric_query,
        metric_query,
        f"%{metric_query.lower()}%",
    ]
    if statement_type:
        base_sql += " AND statement_type = ?"
        params.append(statement_type)

    base_sql += " ORDER BY report_date DESC LIMIT ?"
    params.append(limit)
    cur.execute(base_sql, tuple(params))
    return [dict(r) for r in cur.fetchall()]


def get_metric_timeseries_exact(
    conn: sqlite3.Connection,
    ticker: str,
    metric_key: str,
    period: str = "annual",
    statement_type: Optional[str] = None,
    limit: int = 20,
) -> List[Dict[str, Any]]:
    """Strict metric time-series query by canonical metric_key only."""
    cur = conn.cursor()
    base_sql = """
        SELECT
            ticker, statement_type, period, report_date, calendar_year,
            metric_key, metric_name, value, currency, exchange_rate,
            is_estimate, is_common_size
        FROM fact_financial_metric
        WHERE ticker = ?
          AND period = ?
          AND lower(metric_key) = lower(?)
    """
    params: List[Any] = [ticker.upper(), period, metric_key]
    if statement_type:
        base_sql += " AND statement_type = ?"
        params.append(statement_type)

    base_sql += " ORDER BY report_date DESC LIMIT ?"
    params.append(limit)
    cur.execute(base_sql, tuple(params))
    return [dict(r) for r in cur.fetchall()]


def discover_metrics_for_ticker(
    conn: sqlite3.Connection,
    ticker: str,
    period: str = "annual",
    statement_type: Optional[str] = None,
    search_term: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
) -> List[Dict[str, Any]]:
    """Discover canonical metrics actually available for a ticker/period scope."""
    cur = conn.cursor()
    sql = """
        SELECT
            f.metric_key AS metric_key,
            COALESCE(dm.metric_name, f.metric_name, f.metric_key) AS metric_name,
            MIN(f.statement_type) AS statement_type,
            dm.category AS category,
            dm.value_format AS value_format,
            dm.is_currency AS is_currency,
            COUNT(*) AS fact_count,
            COUNT(DISTINCT f.report_date) AS report_date_count,
            MAX(f.report_date) AS latest_report_date
        FROM fact_financial_metric f
        LEFT JOIN dim_metric dm ON dm.metric_key = f.metric_key
        WHERE f.ticker = ?
          AND f.period = ?
    """
    params: List[Any] = [ticker.upper(), period]
    if statement_type:
        sql += " AND f.statement_type = ?"
        params.append(statement_type)
    if search_term:
        sql += (
            " AND ("
            "lower(f.metric_key) LIKE ? OR "
            "lower(COALESCE(dm.metric_name, f.metric_name, '')) LIKE ?"
            ")"
        )
        pattern = f"%{search_term.lower()}%"
        params.extend([pattern, pattern])

    sql += """
        GROUP BY
            f.metric_key,
            COALESCE(dm.metric_name, f.metric_name, f.metric_key),
            dm.category,
            dm.value_format,
            dm.is_currency
        ORDER BY metric_name, f.metric_key
        LIMIT ? OFFSET ?
    """
    params.extend([limit, offset])
    cur.execute(sql, tuple(params))
    return [dict(r) for r in cur.fetchall()]


def resolve_metric_query_strict(
    conn: sqlite3.Connection,
    ticker: str,
    metric_query: str,
    period: str = "annual",
    statement_type: Optional[str] = None,
    max_candidates: int = 20,
) -> Dict[str, Any]:
    """Resolve a metric query to a canonical metric_key in strict mode.

    Status meanings:
    - EXACT_ONE: exactly one canonical metric_key resolved
    - AMBIGUOUS: multiple possible metric candidates
    - NOT_FOUND: no exact match; may include fuzzy suggestions
    """
    q = (metric_query or "").strip()
    if not q:
        return {
            "status": "NOT_FOUND",
            "metric_query": metric_query,
            "error_code": "INVALID_METRIC_QUERY",
            "message": "metric_query is empty",
            "suggestions": [],
        }

    candidates = discover_metrics_for_ticker(
        conn,
        ticker=ticker,
        period=period,
        statement_type=statement_type,
        search_term=None,
        limit=10000,
        offset=0,
    )

    ql = q.lower()
    key_matches = [c for c in candidates if str(c.get("metric_key", "")).lower() == ql]
    if len(key_matches) == 1:
        c = key_matches[0]
        return {
            "status": "EXACT_ONE",
            "metric_query": metric_query,
            "matched_by": "metric_key",
            "resolved_metric_key": c["metric_key"],
            "resolved_metric_name": c.get("metric_name"),
            "candidate_count": 1,
            "candidates": [c],
        }

    name_matches = [
        c for c in candidates if str(c.get("metric_name", "")).strip().lower() == ql
    ]
    unique_name_key_map: Dict[str, Dict[str, Any]] = {}
    for c in name_matches:
        k = str(c.get("metric_key"))
        if k and k not in unique_name_key_map:
            unique_name_key_map[k] = c

    unique_name_matches = list(unique_name_key_map.values())
    if len(unique_name_matches) == 1:
        c = unique_name_matches[0]
        return {
            "status": "EXACT_ONE",
            "metric_query": metric_query,
            "matched_by": "metric_name",
            "resolved_metric_key": c["metric_key"],
            "resolved_metric_name": c.get("metric_name"),
            "candidate_count": 1,
            "candidates": [c],
        }

    if len(unique_name_matches) > 1:
        return {
            "status": "AMBIGUOUS",
            "metric_query": metric_query,
            "error_code": "AMBIGUOUS_METRIC",
            "message": "metric_query matched multiple canonical metrics",
            "candidate_count": len(unique_name_matches),
            "candidates": unique_name_matches[:max_candidates],
        }

    suggestions = discover_metrics_for_ticker(
        conn,
        ticker=ticker,
        period=period,
        statement_type=statement_type,
        search_term=q,
        limit=max_candidates,
        offset=0,
    )
    return {
        "status": "NOT_FOUND",
        "metric_query": metric_query,
        "error_code": "METRIC_NOT_FOUND",
        "message": "No exact metric_key/metric_name match in current ticker scope",
        "suggestion_count": len(suggestions),
        "suggestions": suggestions,
    }


def get_latest_metrics(
    conn: sqlite3.Connection,
    ticker: str,
    metric_queries: List[str],
    period: str = "annual",
    statement_type: Optional[str] = None,
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for q in metric_queries:
        rows = get_metric_timeseries(
            conn,
            ticker=ticker,
            metric_query=q,
            period=period,
            statement_type=statement_type,
            limit=1,
        )
        if rows:
            out.append(rows[0])
        else:
            out.append(
                {
                    "ticker": ticker.upper(),
                    "period": period,
                    "metric_query": q,
                    "error": "NOT_FOUND",
                }
            )
    return out
