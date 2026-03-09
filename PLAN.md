# Fiscal.ai Scraper - Architecture & Plan

**Target**: `https://fiscal.ai`
**Goal**: Efficiently scrape financial data for US listed companies.
**Tech Stack**: Python (Async via `aiohttp`), SQLite.

## 1. Data Sources (API Endpoints)
Based on feasibility analysis, we will target the following API endpoints for each Ticker (e.g., `NasdaqGS-AAPL`):

*   **Base URL**: `https://fiscal.ai/api/fiscal/company/{exchange_ticker}/v2/financials`
*   **Endpoints**:
    1.  **Income Statement**: `/income-statement/annual/` (and `/quarterly/`)
    2.  **Balance Sheet**: `/balance-sheet/annual/`
    3.  **Cash Flow**: `/cash-flow-statement/annual/`
    4.  *(Optional)* **Valuation/Metrics**: Need to verify if `v2` supports these.

*   **Ticker Format**: Fiscal.ai uses `{Exchange}-{Ticker}` format (e.g., `NasdaqGS-AAPL`, `NYSE-BRK.B`).
    *   *Challenge*: We need a mapping of standard tickers (AAPL) to this format.
    *   *Solution*: Search API or try common prefixes (`NasdaqGS-`, `NYSE-`, `AMEX-`).

## 2. Data Schema (SQLite)
We will improve upon the legacy "One column per metric" approach.

**Table: `financial_reports`**
| Column | Type | Description |
| :--- | :--- | :--- |
| `id` | INTEGER PK | Auto-inc |
| `ticker` | TEXT | Standard Ticker (e.g., "AAPL") |
| `fiscal_ticker` | TEXT | Fiscal.ai ID (e.g., "NasdaqGS-AAPL") |
| `statement_type` | TEXT | 'income', 'balance', 'cash_flow' |
| `period` | TEXT | 'annual', 'quarterly' |
| `report_date` | TEXT | '2023-09-30' |
| `data_json` | TEXT | **Full JSON Blob** of the report line items |
| `created_at` | DATETIME | Timestamp |

**Why JSON Column?**
Financial statements have varying line items across industries (Banks vs Tech). Storing the raw JSON ensures we never lose data due to schema rigidity. We can extract specific fields (Revenue, NetIncome) into separate columns later if needed for indexing.

## 3. Workflow
1.  **Input**: Load Ticker list (e.g., from `sec_tickers.csv` or user input).
2.  **Ticker Resolution**:
    *   Try to guess Exchange (NasdaqGS/NYSE).
    *   Or use Fiscal.ai search API to resolve `AAPL` -> `NasdaqGS-AAPL`.
3.  **Fetch (Async)**:
    *   Concurrent requests (batch size ~10-20) to avoid rate limits.
    *   Fetch Income, Balance, CashFlow in parallel for each company.
4.  **Storage**: Save result to SQLite.
5.  **Error Handling**: Retry on 5xx, Log 404s (Invalid Tickers).

## 4. Next Steps
1.  **Write `src/ticker_resolver.py`**: To find the correct URL slug for a symbol.
2.  **Write `src/fetcher.py`**: The async engine.
3.  **Write `src/storage.py`**: DB operations.
