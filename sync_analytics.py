# -*- coding: utf-8 -*-
"""CLI to sync analytics SQL layer from financial_reports JSON blobs."""

from __future__ import annotations

import argparse
import sqlite3

from .analytics_store import ensure_analytics_schema, sync_analytics_store


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Sync normalized analytics tables from financial_reports.data_json"
    )
    parser.add_argument(
        "--db-path",
        default="fiscal_scraper/data/financials.db",
        help="SQLite database path",
    )
    parser.add_argument(
        "--metrics-json-path",
        default="fiscal_scraper/data/metrics_definition.json",
        help="metrics_definition.json path",
    )
    parser.add_argument(
        "--ticker", default=None, help="Optional ticker filter, e.g. AAPL"
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force reprocess even if source hash unchanged",
    )
    parser.add_argument(
        "--limit-reports",
        type=int,
        default=None,
        help="Optional max number of source reports to process",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    conn = sqlite3.connect(args.db_path)
    conn.row_factory = sqlite3.Row
    conn.text_factory = str
    try:
        ensure_analytics_schema(conn)
        result = sync_analytics_store(
            conn,
            metrics_json_path=args.metrics_json_path,
            ticker=args.ticker.upper() if args.ticker else None,
            force=args.force,
            limit_reports=args.limit_reports,
        )
        print("Sync result:")
        for key, value in result.items():
            print(f"- {key}: {value}")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
