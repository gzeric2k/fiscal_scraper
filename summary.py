# -*- coding: utf-8 -*-
"""Generic financial summary CLI for fiscal_scraper SQLite data.

Examples (run from parent folder containing fiscal_scraper/):

  python fiscal_scraper/summary.py STZ
  python fiscal_scraper/summary.py STZ --periods annual,quarterly --limit 4
  python fiscal_scraper/summary.py STZ --metrics revenue,net_income,total_assets,cfo
  python fiscal_scraper/summary.py STZ --metric-ids income-statement:15,balance-sheet:1007
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from dataclasses import dataclass
from typing import Any


DB_PATH_DEFAULT = "fiscal_scraper/data/financials.db"


@dataclass(frozen=True)
class MetricSpec:
    key: str
    label: str
    statement_type: str
    metric_id: int
    value_kind: str = "money"  # money | percent | ratio | raw


CATALOG: dict[str, MetricSpec] = {
    "revenue": MetricSpec("revenue", "Revenue", "income-statement", 28, "money"),
    "net_income": MetricSpec("net_income", "Net income", "income-statement", 15, "money"),
    "total_assets": MetricSpec("total_assets", "Total assets", "balance-sheet", 1007, "money"),
    "total_liabilities": MetricSpec("total_liabilities", "Total liabilities", "balance-sheet", 1276, "money"),
    "total_equity": MetricSpec("total_equity", "Total equity", "balance-sheet", 1275, "money"),
    "cash": MetricSpec("cash", "Cash & equivalents", "balance-sheet", 1096, "money"),
    "cfo": MetricSpec("cfo", "Cash from operations", "cash-flow-statement", 2006, "money"),
}

PRESETS: dict[str, list[str]] = {
    "core": ["revenue", "net_income", "total_assets", "total_liabilities", "total_equity", "cash", "cfo"],
    "profitability": ["revenue", "net_income"],
    "leverage": ["total_assets", "total_liabilities", "total_equity"],
    "liquidity": ["cash", "cfo"],
    "cashflow": ["cfo"],
    "all": list(CATALOG.keys()),
}

PERIOD_KEY_MAP = {
    "annual": "Annual",
    "quarterly": "Quarterly",
    "ltm": "LTM",
    "semi-annual": "Semi-Annual",
}


def _fmt_money(v: Any) -> str:
    if v is None:
        return "N/A"
    try:
        n = float(v)
    except (TypeError, ValueError):
        return str(v)
    if abs(n) >= 1e9:
        return f"{n / 1e9:.2f}B"
    if abs(n) >= 1e6:
        return f"{n / 1e6:.2f}M"
    if abs(n) >= 1e3:
        return f"{n / 1e3:.2f}K"
    return f"{n:,.2f}"


def _fmt_value(v: Any, kind: str) -> str:
    if kind == "money":
        return _fmt_money(v)
    if v is None:
        return "N/A"
    try:
        n = float(v)
    except (TypeError, ValueError):
        return str(v)
    if kind == "percent":
        return f"{n:.2f}%"
    if kind == "ratio":
        return f"{n:.4f}"
    return str(v)


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.text_factory = str
    return conn


def _load_report(conn: sqlite3.Connection, ticker: str, statement_type: str) -> dict[str, Any] | None:
    cur = conn.cursor()
    # Prefer annual row (usually contains Annual/Quarterly/LTM blocks), then fallback quarterly.
    cur.execute(
        """
        select data_json
        from financial_reports
        where ticker=? and statement_type=? and period in ('annual', 'quarterly')
        order by case period when 'annual' then 0 else 1 end
        limit 1
        """,
        (ticker, statement_type),
    )
    row = cur.fetchone()
    if not row:
        return None
    return json.loads(row[0])


def _actual_rows(report: dict[str, Any], period_key: str, limit: int) -> list[dict[str, Any]]:
    rows = report.get("data", {}).get(period_key, [])
    out: list[dict[str, Any]] = []
    seen: set[tuple[Any, Any]] = set()
    for item in rows:
        if item.get("estimates") is not None:
            continue
        if item.get("isCommonSize") is True:
            continue
        signature = (item.get("reportDate"), item.get("calendarYear"))
        if signature in seen:
            continue
        seen.add(signature)
        out.append(item)
    out.sort(key=lambda r: (r.get("reportDate") or ""), reverse=True)
    return out[:limit]


def _metric_value(row: dict[str, Any], metric_id: int) -> Any:
    # fiscal.ai JSON keys are stringified IDs in this dataset
    return row.get(str(metric_id))


def _parse_metrics_arg(metrics_arg: str) -> list[str]:
    tokens = [m.strip().lower() for m in metrics_arg.split(",") if m.strip()]
    selected: list[str] = []
    for t in tokens:
        if t in PRESETS:
            for key in PRESETS[t]:
                if key not in selected:
                    selected.append(key)
            continue
        if t in CATALOG:
            if t not in selected:
                selected.append(t)
            continue
        raise ValueError(f"Unknown metric or preset: {t}")
    return selected or PRESETS["core"]


def _parse_periods_arg(periods_arg: str) -> list[str]:
    tokens = [p.strip().lower() for p in periods_arg.split(",") if p.strip()]
    for p in tokens:
        if p not in PERIOD_KEY_MAP:
            raise ValueError(f"Unsupported period: {p}. Supported: {', '.join(PERIOD_KEY_MAP.keys())}")
    return tokens or ["annual"]


def _parse_custom_metric_ids(metric_ids_arg: str) -> list[MetricSpec]:
    specs: list[MetricSpec] = []
    if not metric_ids_arg:
        return specs
    for token in [x.strip() for x in metric_ids_arg.split(",") if x.strip()]:
        # format: statement_type:metric_id[:label]
        parts = token.split(":")
        if len(parts) < 2:
            raise ValueError(f"Invalid --metric-ids item: {token}")
        statement_type = parts[0].strip()
        metric_id = int(parts[1].strip())
        label = parts[2].strip() if len(parts) >= 3 and parts[2].strip() else f"{statement_type}:{metric_id}"
        specs.append(
            MetricSpec(
                key=f"custom_{statement_type}_{metric_id}",
                label=label,
                statement_type=statement_type,
                metric_id=metric_id,
                value_kind="raw",
            )
        )
    return specs


def _derived_metrics(row_values: dict[str, Any]) -> list[tuple[str, str]]:
    lines: list[tuple[str, str]] = []
    revenue = row_values.get("revenue")
    net_income = row_values.get("net_income")
    assets = row_values.get("total_assets")
    liabilities = row_values.get("total_liabilities")
    equity = row_values.get("total_equity")
    cash = row_values.get("cash")
    cfo = row_values.get("cfo")

    try:
        if revenue not in (None, 0) and net_income is not None:
            margin = float(net_income) / float(revenue) * 100
            lines.append(("Net margin", f"{margin:.2f}%"))
    except (TypeError, ValueError, ZeroDivisionError):
        pass

    try:
        if assets not in (None, 0) and liabilities is not None:
            debt_ratio = float(liabilities) / float(assets) * 100
            lines.append(("Liabilities/Assets", f"{debt_ratio:.2f}%"))
    except (TypeError, ValueError, ZeroDivisionError):
        pass

    try:
        if equity not in (None, 0) and liabilities is not None:
            dte = float(liabilities) / float(equity)
            lines.append(("Debt-to-Equity", f"{dte:.4f}"))
    except (TypeError, ValueError, ZeroDivisionError):
        pass

    try:
        if liabilities not in (None, 0) and cash is not None:
            cash_ratio = float(cash) / float(liabilities)
            lines.append(("Cash/Liabilities", f"{cash_ratio:.4f}"))
    except (TypeError, ValueError, ZeroDivisionError):
        pass

    try:
        if revenue not in (None, 0) and cfo is not None:
            cfo_margin = float(cfo) / float(revenue) * 100
            lines.append(("CFO margin", f"{cfo_margin:.2f}%"))
    except (TypeError, ValueError, ZeroDivisionError):
        pass

    return lines


def _resolve_metrics(metrics: list[str]) -> list[MetricSpec]:
    """Resolve a list of metric names or presets to a list of MetricSpec objects."""
    selected_keys: list[str] = []
    for m in metrics:
        m = m.strip().lower()
        if m in PRESETS:
            for key in PRESETS[m]:
                if key not in selected_keys:
                    selected_keys.append(key)
            continue
        if m in CATALOG:
            if m not in selected_keys:
                selected_keys.append(m)
            continue
    return [CATALOG[k] for k in selected_keys]

def _extract_metrics(conn: sqlite3.Connection, ticker: str, metric_specs: list[MetricSpec], period: str, limit: int) -> list[dict[str, Any]]:
    """Extract financial metrics from database for a specific ticker and period."""
    pk = PERIOD_KEY_MAP.get(period)
    if not pk:
        return []

    # Load all required reports once
    reports: dict[str, dict[str, Any]] = {}
    for st in {m.statement_type for m in metric_specs}:
        report = _load_report(conn, ticker, st)
        if report is not None:
            reports[st] = report

    if not reports:
        return []

    # Get actual rows per statement type
    rows_by_statement: dict[str, list[dict[str, Any]]] = {}
    for st, report in reports.items():
        rows_by_statement[st] = _actual_rows(report, pk, limit)

    max_rows = max((len(v) for v in rows_by_statement.values()), default=0)
    if max_rows == 0:
        return []

    out: list[dict[str, Any]] = []
    for idx in range(max_rows):
        row_values: dict[str, Any] = {}
        row_date = None
        row_year = None
        
        # Header date/year from first available statement row
        for st in rows_by_statement:
            if idx < len(rows_by_statement[st]):
                r = rows_by_statement[st][idx]
                row_date = r.get("reportDate")
                row_year = r.get("calendarYear")
                break

        row_data = {
            "reportDate": row_date,
            "calendarYear": row_year,
            "metrics": {}
        }

        for spec in metric_specs:
            rows = rows_by_statement.get(spec.statement_type, [])
            val = None
            if idx < len(rows):
                val = _metric_value(rows[idx], spec.metric_id)
            
            row_values[spec.key] = val
            row_data["metrics"][spec.label] = _fmt_value(val, spec.value_kind)

        # Add derived metrics (Net Margin, Debt/Assets etc)
        derived = _derived_metrics(row_values)
        for label, val_str in derived:
            row_data["metrics"][label] = val_str
            
        out.append(row_data)

    return out

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Generic financial summary from fiscal_scraper SQLite")
    parser.add_argument("ticker", help="Ticker symbol, e.g. STZ")
    parser.add_argument("--db-path", default=DB_PATH_DEFAULT, help="SQLite db path")
    parser.add_argument(
        "--periods",
        default="annual",
        help="Comma-separated periods: annual,quarterly,ltm,semi-annual",
    )
    parser.add_argument("--limit", type=int, default=3, help="Rows per period (latest first)")
    parser.add_argument(
        "--metrics",
        default="core",
        help=(
            "Comma-separated metrics/presets. "
            f"Metrics: {', '.join(CATALOG.keys())}. Presets: {', '.join(PRESETS.keys())}"
        ),
    )
    parser.add_argument(
        "--metric-ids",
        default="",
        help="Extra custom metric IDs: statement_type:metric_id[:label],...",
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    ticker = args.ticker.upper()
    periods = _parse_periods_arg(args.periods)
    metric_keys = _parse_metrics_arg(args.metrics)
    custom_specs = _parse_custom_metric_ids(args.metric_ids)
    metric_specs = [CATALOG[k] for k in metric_keys] + custom_specs

    conn = _connect(args.db_path)
    try:
        reports: dict[str, dict[str, Any]] = {}
        for st in {m.statement_type for m in metric_specs}:
            report = _load_report(conn, ticker, st)
            if report is not None:
                reports[st] = report

        if not reports:
            print(f"No data for {ticker}. Scrape it first.")
            return 1

        company_report = next(iter(reports.values()))
        company = company_report.get("company", {})
        print(f"Company: {company.get('name', 'N/A')} ({company.get('identifier', 'N/A')})")
        print(f"Ticker: {ticker}")

        for period in periods:
            period_key = PERIOD_KEY_MAP[period]
            print(f"\n=== {period.upper()} (latest {args.limit}) ===")

            rows_by_statement: dict[str, list[dict[str, Any]]] = {}
            for st, report in reports.items():
                rows_by_statement[st] = _actual_rows(report, period_key, args.limit)

            max_rows = max((len(v) for v in rows_by_statement.values()), default=0)
            if max_rows == 0:
                print("No actual rows for this period.")
                continue

            for idx in range(max_rows):
                row_values: dict[str, Any] = {}
                row_date = None
                row_year = None

                # header date/year from first available statement row
                for st in rows_by_statement:
                    if idx < len(rows_by_statement[st]):
                        r = rows_by_statement[st][idx]
                        row_date = r.get("reportDate")
                        row_year = r.get("calendarYear")
                        break

                print(f"\n- Row {idx + 1}: reportDate={row_date}, calendarYear={row_year}")

                for spec in metric_specs:
                    rows = rows_by_statement.get(spec.statement_type, [])
                    if idx >= len(rows):
                        print(f"  {spec.label}: N/A (missing {spec.statement_type} row)")
                        row_values[spec.key] = None
                        continue
                    val = _metric_value(rows[idx], spec.metric_id)
                    row_values[spec.key] = val
                    print(f"  {spec.label}: {_fmt_value(val, spec.value_kind)}")

                derived = _derived_metrics(row_values)
                if derived:
                    print("  [Derived]")
                    for k, v in derived:
                        print(f"    {k}: {v}")
    finally:
        conn.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
