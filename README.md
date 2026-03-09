# Fiscal.ai Scraper

A robust, asynchronous financial data scraper for `fiscal.ai`, designed to bypass anti-bot protections using Playwright.

## Features

- **Ticker Resolution**: Automatically maps standard tickers (e.g., `AAPL`, `TSCO`) to Fiscal.ai internal IDs (`NasdaqGS-AAPL`, `LSE-TSCO`) using Algolia API.
- **Stealth Extraction**: Uses a headless browser (Playwright) to navigate pages and intercept the internal v2 API JSON responses.
- **Full Financial Statements**: Captures complete data for:
  - Income Statement (annual + quarterly)
  - Balance Sheet (annual + quarterly)
  - Cash Flow Statement (annual + quarterly)
  - Ratios (annual + quarterly)
- **Schema-Less Storage**: Stores full JSON blobs in SQLite to ensure no data loss.
- **UK Stock Support**: Supports both US and UK (LSE) stocks with proper API v2 endpoint handling.

## Installation

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   playwright install chromium
   ```

2. Requirements:
   - Python 3.8+
   - Playwright

## Usage

### MCP Client Recommended Query Order (SQL-first)

> ✅ 新版客户端迁移指南：`CLIENT_MIGRATION_GUIDE.md`
> （包含三阶段 Discover → Resolve → Query、错误处理与灰度策略）

For MCP clients, use this order to avoid raw JSON parsing and improve reliability:

1. **Discover metric keys first**
   - Call `search_analytics_metrics(search_term=...)`
   - Purpose: resolve the exact `metric_key` / canonical `metric_name`

2. **Then query time series**
   - Call `get_metric_timeseries_sql(ticker, metric_query, period, statement_type)`
   - Tip: pass explicit `statement_type` (e.g., `balance-sheet`) to avoid cross-statement ambiguity

3. **Use snapshot query for dashboards/latest values**
   - Call `get_latest_metrics_sql(ticker, metric_queries, period, statement_type)`

4. **Raw endpoint policy**
   - `get_raw_statement` is intentionally disabled and returns a warning object
   - Do not build clients that depend on raw `data_json`

Example for balance-sheet items:
- Search: `search_analytics_metrics("accounts receivable")`
- Query: `get_metric_timeseries_sql(ticker="MSFT", metric_query="2_BS_23759", period="annual", statement_type="balance-sheet")`

## Quick Start: View Financial Data (Fast)

This repo stores scraped financial statements as raw JSON blobs in SQLite.

- **SQLite DB**: `fiscal_scraper/data/financials.db`
- **Main table**: `financial_reports`

> Important: Some commands depend on your **current working directory**.
> - Commands using `python -m fiscal_scraper...` should be run from the **parent folder** that contains the `fiscal_scraper/` directory.
> - The standalone `uk_query.py` script (UK/LSE) is easiest to run from inside `fiscal_scraper/`.

### 0) List what tickers exist in the local DB

Run from the **parent folder**:

```bash
python -c "import sqlite3; conn=sqlite3.connect('fiscal_scraper/data/financials.db'); cur=conn.cursor(); cur.execute('select distinct ticker from financial_reports order by ticker'); print(cur.fetchall()); conn.close()"
```

### 1) Query (Recommended) — US stocks (CLI)

Run from the **parent folder**:

```bash
# All metrics (debt/current/cash/profit)
python -m fiscal_scraper.query AAPL all

# Single metric groups
python -m fiscal_scraper.query AAPL debt
python -m fiscal_scraper.query AAPL profit
python -m fiscal_scraper.query AAPL current
python -m fiscal_scraper.query AAPL cash
```

### 2) Query — UK stocks (LSE)

Run from inside the **`fiscal_scraper/`** folder:

```bash
# Financial summary
python uk_query.py TSCO summary

# Income statement
python uk_query.py TSCO income

# Balance sheet
python uk_query.py TSCO balance

# Debt analysis
python uk_query.py TSCO debt

# Full analysis
python uk_query.py TSCO full
```

### 3) Scrape Data

To scrape a list of tickers (edit `src/fetcher.py` to customize the list):

```bash
# Run from the parent folder that contains `fiscal_scraper/`
python -m fiscal_scraper.src.fetcher
```

### 4) Batch Download Chinese ADRs

Project provides a dedicated script for batch downloading major Chinese ADRs (US-listed):

```bash
# Enter project directory
cd fiscal_scraper

# Run batch download script
python download_chinese_ads.py
```

The script automatically downloads complete financial data for these Chinese ADRs:
- BABA (阿里巴巴)
- JD (京东)
- PDD (拼多多)
- BIDU (百度)
- NTES (网易)
- NIO (蔚来)
- XPEV (小鹏汽车)
- LI (理想汽车)
- BILI (哔哩哔哩)
- TCOM (携程)
- ZTO (中通快递)
- EDU (新东方)
- TAL (好未来)
- TME (腾讯音乐)
- BEKE (贝壳)

Each stock downloads 8 financial statements:
- Income Statement: annual + quarterly
- Balance Sheet: annual + quarterly
- Cash Flow Statement: annual + quarterly
- Ratios: annual + quarterly

Each statement contains **500+ financial metrics**.

#### Customize Download List

To modify the stock list, edit `CHINESE_ADS` in `download_chinese_ads.py`:

```python
# Chinese ADRs list (US-listed) - deduplicated
CHINESE_ADS = [
    "BABA",    # 阿里巴巴
    "JD",      # 京东
    "PDD",     # 拼多多
    # Add more stocks...
]
```

#### Download Single Stock

You can also use the fetcher module to download a single stock:

```bash
# Run from parent directory
python -m fiscal_scraper.src.fetcher BABA
```

Or using Python code:

```python
from fiscal_scraper.src.fetcher import fetch_and_save_ticker
import asyncio

async def main():
    result = await fetch_and_save_ticker("BABA", db_path="fiscal_scraper/data/financials.db")
    print(result)

asyncio.run(main())
```

### 5) Resolve company name -> fiscal.ai ticker (Algolia)

If you have a company name (or a plain ticker) and need the fiscal.ai identifier
(e.g., `"Constellation Brands"` -> `NYSE-STZ`), use:

```bash
python fiscal_scraper/company_lookup.py "Constellation Brands"
python fiscal_scraper/company_lookup.py STZ
```

### 6) Generic summary (multiple metrics + multiple periods)

Use the generic summary script for flexible output:

**Agent quick invoke (recommended):**

- Primary entry: `python fiscal_scraper/summary.py <TICKER> ...`
- Backward-compatible entry: `python fiscal_scraper/stz_summary.py <TICKER>`

```bash
# Core metrics, annual (default), latest 3 rows
python fiscal_scraper/summary.py STZ

# Multiple periods
python fiscal_scraper/summary.py STZ --periods annual,quarterly --limit 4

# Select metrics/presets
python fiscal_scraper/summary.py STZ --metrics revenue,net_income,total_assets,cfo
python fiscal_scraper/summary.py STZ --metrics leverage

# Add custom metric IDs (statement_type:metric_id[:label])
python fiscal_scraper/summary.py STZ --metric-ids income-statement:15:NetIncome,balance-sheet:1007:Assets
```

Backward-compatible wrapper still works:

```bash
python fiscal_scraper/stz_summary.py STZ
```

### 7) View as a table (pandas sample export)

Run from the **parent folder**:

```bash
python -m fiscal_scraper.export_sample
```

This prints a DataFrame preview for the first few rows/columns of the stored statement JSON.

### 8) View a specific year (example: AAPL 2020 income statement)

Run from the **parent folder**:

```bash
python fiscal_scraper/show_2020_data.py
```

## Architecture

- **`src/fetcher.py`**: Main engine.
  - Resolves tickers via Algolia API
  - Launches headless browser (Playwright)
  - Navigates to each financial statement URL (`/company/{ticker}/financials/{statement}/{period}`)
  - Clicks tabs to trigger v2 API calls
  - Intercepts network responses containing JSON data from `https://fiscal.ai/api/fiscal/company/{ticker}/v2/financials/{statement}/{period}/`
- **`src/storage.py`**: SQLite wrapper. Stores JSON blobs in `financial_reports` table.
- **`query.py`**: Query API for US stocks (financial analysis).
- **`uk_query.py`**: Query API for UK stocks (LSE) - separate module due to different data format.
- **`uk_data_dict.py`**: UK stock data dictionary with field mappings.
- **`data/financials.db`**: SQLite database containing scraped financial data.
- **`download_chinese_ads.py`**: Batch download script for Chinese ADRs.

## How It Works

### v2 API Discovery

Fiscal.ai uses a Next.js-based frontend. The actual financial data is loaded via API calls to:

```
https://fiscal.ai/api/fiscal/company/{fiscal_ticker}/v2/financials/{statement}/{period}/
```

For example:
- Income Statement (annual): `https://fiscal.ai/api/fiscal/company/LSE-TSCO/v2/financials/income-statement/annual/`
- Balance Sheet (annual): `https://fiscal.ai/api/fiscal/company/LSE-TSCO/v2/financials/balance-sheet/annual/`
- Cash Flow Statement: `https://fiscal.ai/api/fiscal/company/LSE-TSCO/v2/financials/cash-flow-statement/annual/`

### Scraping Process

1. **Ticker Resolution**: Uses Algolia search to map `TSCO` → `LSE-TSCO`
2. **Navigation**: Directly navigates to each financial statement URL
3. **Tab Clicking**: Clicks on the appropriate tab to trigger the v2 API call
4. **Response Interception**: Captures the JSON response containing all financial metrics
5. **Storage**: Saves the full JSON blob to SQLite

### Key Balance Sheet Fields

| Field ID | Description |
|----------|-------------|
| 1007 | Total Assets |
| 1096 | Cash And Equivalents |
| 1021 | Accounts Receivable, Total |
| 1043 | Inventory |
| 1107 | Total Liabilities |
| 1139 | Total Equity |



## Data Schema

The `financial_reports` table stores:
- `ticker`: "AAPL" or "TSCO"
- `fiscal_ticker`: "NasdaqGS-AAPL" or "LSE-TSCO"
- `statement_type`: "income-statement", "balance-sheet", "cash-flow-statement", "ratios"
- `period`: "annual", "quarterly"
- `data_json`: The full JSON response containing financial data.

### UK Stock Data Format

UK stocks (LSE) have a different data format compared to US stocks:
- US: `{'pageProps': {'financialData': {...}}}`
- UK: `{'metrics': [...], 'data': {'Annual': [...]}}`

The `uk_query.py` module handles this difference automatically.

### Metrics Definition

The `data/metrics_definition.json` and `data/metrics_definition.csv` files contain all 516 available financial metrics from Fiscal.ai API:

| Field | Description |
|-------|-------------|
| `id` | Unique metric identifier (e.g., 1007 for Total Assets) |
| `name` | Human-readable metric name |
| `isCurrency` | Whether the metric is a currency value |
| `format` | Data format: `number`, `percentage`, `ratio` |
| `category` | Category: `Assets`, `Liabilities`, `Equity`, `Profitability`, etc. |
| `statement` |所属报表: `Balance Sheet`, `Income Statement`, `Cash Flow Statement`, `Ratios` |
| `bold` | Whether this is a key metric |

**Usage:**
```python
import json

with open('data/metrics_definition.json') as f:
    metrics = json.load(f)

# Find metric by ID
metric_dict = {m['id']: m for m in metrics}
print(metric_dict[1007])  # {'id': 1007, 'name': 'Total Assets', ...}

# Filter by statement type
bs_metrics = [m for m in metrics if m['statement'] == 'Balance Sheet']
```


## MCP Server Integration

This project now includes an MCP (Model Context Protocol) server to expose the scraped financial data and metadata capabilities directly to LLM agents.

### Prerequisites

Make sure to install the `fastmcp` requirement:
```bash
pip install mcp fastmcp
```

### Running the MCP Server

Run the server using:
```bash
python fiscal_scraper/mcp_server.py
```

### Available Tools

The MCP server exposes the following tools:
- **`search_company_ticker`**: Search for a company and resolve its Fiscal.ai internal ticker identifier.
- **`get_available_companies`**: Get a list of all companies currently stored in the local financial database.
- **`get_financial_summary`**: Get a core financial summary for a US stock.
- **`get_us_financial_ratios`**: Get specific financial ratios for US stocks.
- **`get_uk_financial_analysis`**: Get financial analysis specifically for UK/LSE stocks.
- **`get_raw_statement`**: Get the raw, unparsed JSON financial statement from the database.
- **`list_available_metrics`**: List available financial metrics that can be extracted from fiscal.ai statements.
- **`get_summary_presets`**: Get the available metric presets and their underlying metric definitions.
