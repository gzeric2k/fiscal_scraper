import sqlite3
import json
import logging
from datetime import datetime
from typing import Dict, Any, Optional, List

logger = logging.getLogger(__name__)


class Storage:
    def __init__(self, db_path: str = "data/financials.db"):
        self.db_path = db_path
        self._init_db()

    def _normalize_ticker(
        self, ticker: str, fiscal_ticker: Optional[str] = None
    ) -> str:
        """Normalize ticker to canonical symbol (without exchange prefix).

        Examples:
        - NYSE-VIPS + NYSE-VIPS -> VIPS
        - NASDAQGS-PDD + NasdaqGS-PDD -> PDD
        - TSCO.L + LSE-TSCO -> TSCO.L
        """
        raw = (ticker or "").strip().upper()
        fiscal_raw = (fiscal_ticker or "").strip()

        # If ticker equals fiscal identifier pattern (EXCHANGE-SYMBOL), strip prefix.
        if "-" in raw and fiscal_raw and raw == fiscal_raw.upper():
            return raw.split("-", 1)[1].strip()

        # If ticker already clean (AAPL, TSCO.L, CARL B), keep upper form.
        return raw

    def _init_db(self):
        """Initialize the database schema."""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()

            # Main table for storing financial reports
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS financial_reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticker TEXT NOT NULL,           -- e.g., "AAPL"
                    fiscal_ticker TEXT NOT NULL,    -- e.g., "NasdaqGS-AAPL"
                    statement_type TEXT NOT NULL,   -- e.g., "income-statement"
                    period TEXT NOT NULL,           -- "annual" or "quarterly"
                    report_date TEXT,               -- e.g., "2023-09-30" (extracted from JSON if available)
                    data_json TEXT NOT NULL,        -- The full raw JSON response
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    
                    -- Unique constraint to prevent duplicate reports
                    UNIQUE(fiscal_ticker, statement_type, period, report_date)
                )
            """)

            # Index for faster lookups
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_ticker ON financial_reports(ticker)"
            )
            conn.commit()

            # Scrape log table — records every scrape attempt
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS scrape_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticker TEXT NOT NULL,
                    fiscal_ticker TEXT,
                    success INTEGER NOT NULL DEFAULT 0,
                    saved_statements TEXT,      -- JSON list e.g. ["income-statement/annual"]
                    missing_statements TEXT,    -- JSON list of statements NOT captured
                    saved_count INTEGER DEFAULT 0,
                    total_expected INTEGER DEFAULT 8,
                    elapsed_time REAL,
                    downloaded_bytes INTEGER DEFAULT 0,
                    error TEXT,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_scrape_log_ticker ON scrape_log(ticker)"
            )

            # Backward-compatible migration: add downloaded_bytes for existing DBs.
            cursor.execute("PRAGMA table_info(scrape_log)")
            existing_cols = {row[1] for row in cursor.fetchall()}
            if "downloaded_bytes" not in existing_cols:
                cursor.execute(
                    "ALTER TABLE scrape_log ADD COLUMN downloaded_bytes INTEGER DEFAULT 0"
                )
            conn.commit()

    def save_report(
        self,
        ticker: str,
        fiscal_ticker: str,
        statement_type: str,
        period: str,
        data: Dict[str, Any],
    ):
        """
        Save a financial report to the database.

        Args:
            ticker: Standard ticker symbol (e.g., "AAPL")
            fiscal_ticker: Fiscal.ai specific ID (e.g., "NasdaqGS-AAPL")
            statement_type: Type of statement (income, balance, cash-flow)
            period: "annual" or "quarterly"
            data: The JSON dictionary containing the report data
        """
        # Attempt to extract report date if it exists in the root (Fiscal.ai structure varies)
        # Often the JSON is a list of periods. We might need to store the whole list as one row,
        # or split it.
        # Strategy: Store the WHOLE response blob as one record for the (Ticker + Type + Period)
        # because the API returns *history* (e.g., last 10 years).
        # We use 'LATEST' as report_date or NULL if we are storing the full history blob.

        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()

            # Serialize JSON
            json_str = json.dumps(data)
            normalized_ticker = self._normalize_ticker(ticker, fiscal_ticker)

            # Upsert logic (Replace if exists)
            cursor.execute(
                """
                INSERT OR REPLACE INTO financial_reports 
                (ticker, fiscal_ticker, statement_type, period, report_date, data_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """,
                (
                    normalized_ticker,
                    fiscal_ticker,
                    statement_type,
                    period,
                    "FULL_HISTORY",
                    json_str,
                ),
            )

            conn.commit()
            logger.info(f"Saved {statement_type} ({period}) for {normalized_ticker}")

    def get_report(
        self, ticker: str, statement_type: str, period: str
    ) -> Optional[Dict[str, Any]]:
        """Retrieve a report."""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            normalized_ticker = self._normalize_ticker(ticker)
            cursor.execute(
                """
                SELECT data_json FROM financial_reports 
                WHERE ticker = ? AND statement_type = ? AND period = ?
                LIMIT 1
            """,
                (normalized_ticker, statement_type, period),
            )
            row = cursor.fetchone()
            if row:
                return json.loads(row[0])
            return None

    def log_scrape(
        self,
        ticker: str,
        fiscal_ticker: Optional[str],
        success: bool,
        saved_statements: Optional[List[str]] = None,
        missing_statements: Optional[List[str]] = None,
        saved_count: int = 0,
        total_expected: int = 8,
        elapsed_time: float = 0.0,
        downloaded_bytes: int = 0,
        error: Optional[str] = None,
    ) -> None:
        """Record the result of a scrape attempt.

        Args:
            ticker: Standard ticker symbol
            fiscal_ticker: Fiscal.ai internal identifier (may be None on resolve failure)
            success: Whether the scrape completed without error
            saved_statements: List of "statement_type/period" strings that were saved
            missing_statements: List of "statement_type/period" strings that were NOT captured
            saved_count: Number of reports successfully saved
            total_expected: Total reports expected (default 8 = 4 types × 2 periods)
            elapsed_time: Wall-clock seconds for the scrape
            downloaded_bytes: Total payload bytes captured from fiscal.ai responses
            error: Error message if scrape failed
        """
        with sqlite3.connect(self.db_path) as conn:
            conn.text_factory = str
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO scrape_log
                (ticker, fiscal_ticker, success, saved_statements, missing_statements,
                 saved_count, total_expected, elapsed_time, downloaded_bytes, error)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
                (
                    self._normalize_ticker(ticker, fiscal_ticker),
                    fiscal_ticker,
                    1 if success else 0,
                    json.dumps(saved_statements or []),
                    json.dumps(missing_statements or []),
                    saved_count,
                    total_expected,
                    round(elapsed_time, 2),
                    max(0, int(downloaded_bytes or 0)),
                    error,
                ),
            )
            conn.commit()
        logger.info(
            f"Scrape log: {ticker} | success={success} | saved={saved_count}/{total_expected} | {elapsed_time:.1f}s"
        )

    def get_scrape_log(
        self, ticker: Optional[str] = None, limit: int = 20
    ) -> List[Dict[str, Any]]:
        """Retrieve scrape log entries.

        Args:
            ticker: Filter by ticker (None = all tickers)
            limit: Maximum number of entries to return

        Returns:
            List of log entry dicts, newest first
        """
        with sqlite3.connect(self.db_path) as conn:
            conn.text_factory = str
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            if ticker:
                cursor.execute(
                    "SELECT * FROM scrape_log WHERE ticker = ? ORDER BY created_at DESC LIMIT ?",
                    (self._normalize_ticker(ticker), limit),
                )
            else:
                cursor.execute(
                    "SELECT * FROM scrape_log ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                )
            rows = cursor.fetchall()
            results = []
            for row in rows:
                entry = dict(row)
                entry["success"] = bool(entry["success"])
                for json_field in ("saved_statements", "missing_statements"):
                    if entry.get(json_field):
                        try:
                            entry[json_field] = json.loads(entry[json_field])
                        except (json.JSONDecodeError, TypeError):
                            pass
                results.append(entry)
            return results

    def get_ticker_scrape_status(self, ticker: str) -> Optional[Dict[str, Any]]:
        """Get the latest scrape status for a ticker.

        Returns None if ticker was never scraped, otherwise a summary dict.
        """
        logs = self.get_scrape_log(ticker=self._normalize_ticker(ticker), limit=1)
        if not logs:
            return None
        latest = logs[0]
        return {
            "ticker": latest["ticker"],
            "last_scrape": latest["created_at"],
            "success": latest["success"],
            "saved_count": latest["saved_count"],
            "total_expected": latest["total_expected"],
            "downloaded_bytes": latest.get("downloaded_bytes", 0),
            "missing_statements": latest.get("missing_statements", []),
            "error": latest.get("error"),
        }
