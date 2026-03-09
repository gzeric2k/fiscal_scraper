import sqlite3
import json
import os
from typing import Dict

# Path to the SQLite database (relative to the project root)
DB_PATH = os.path.join(os.path.dirname(__file__), "data", "financials.db")


def get_roe(ticker: str) -> Dict[str, float]:
    """Extract Return on Equity (ROE) values for a given ticker.

    The function scans all stored financial reports for the ticker,
    looks for a metric whose label contains "return on equity" or exactly "roe",
    and returns a mapping of fiscal date strings to the numeric ROE value.
    """
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "SELECT statement_type, data_json FROM financial_reports WHERE ticker = ?",
        (ticker,)
    )
    roe_by_year: Dict[str, float] = {}
    rows = cur.fetchall()
    for stmt_type, data_json in rows:
        data = json.loads(data_json)
        # Navigate to the asReported block (structure used by Fiscal.ai)
        as_reported = (
            data.get("pageProps", {})
                .get("financialData", {})
                .get("asReported", {})
        )
        if not as_reported:
            continue
        # Identify the metric index for ROE
        metrics = as_reported.get("metrics", [])
        roe_idx = None
        for i, metric in enumerate(metrics):
            label = (metric.get("label") or metric.get("metricName") or "").lower()
            if "return on equity" in label or label == "roe":
                roe_idx = i
                break
        if roe_idx is None:
            continue
        # Extract the rows data structure
        data_rows = as_reported.get("data", {}).get("rows", [])
        if roe_idx >= len(data_rows):
            continue
        roe_row = data_rows[roe_idx]
        # Each column corresponds to a date entry
        for date_key, cell in roe_row.items():
            if date_key == "metric":
                continue
            value = cell.get("value") if isinstance(cell, dict) else None
            if isinstance(value, (int, float)):
                # Store rounded value for consistency
                roe_by_year[date_key] = round(float(value), 4)
    conn.close()
    # Return sorted by date for readability
    return dict(sorted(roe_by_year.items()))


if __name__ == "__main__":
    ticker_symbol = "AAPL"
    roe_data = get_roe(ticker_symbol)
    if not roe_data:
        print(f"No ROE data found for {ticker_symbol}.")
    else:
        print(f"ROE values for {ticker_symbol}:")
        for date, val in roe_data.items():
            print(f"{date}: {val}")
        # Write to JSON file in the project root
        out_path = os.path.join(os.path.dirname(__file__), f"{ticker_symbol.lower()}_roe.json")
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(roe_data, f, indent=2, ensure_ascii=False)
        print(f"ROE data written to {out_path}")
