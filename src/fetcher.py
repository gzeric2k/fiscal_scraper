# -*- coding: utf-8 -*-
import asyncio
import logging
import json
import time
from typing import List, Dict, Any, Optional, Set
from playwright.async_api import async_playwright, Page, Response, BrowserContext
from .storage import Storage

# Configure logging
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

# Configuration constants for performance tuning
PAGE_TIMEOUT = 30000  # 30 seconds page load timeout (reduced from 60s)
API_WAIT_PER_PAGE = 3.5  # 3.5 seconds max wait for API response per page
MIN_WAIT_BETWEEN_PAGES = 0.3  # Minimum wait between page navigations


class FiscalFetcher:
    def __init__(self, storage: Storage):
        self.storage = storage
        self.base_url = "https://fiscal.ai"

    async def resolve_ticker(self, page: Page, ticker: str) -> Optional[str]:
        """Resolve generic ticker (AAPL) to Fiscal ID (NasdaqGS-AAPL) using Algolia."""
        algolia_url = "https://zpbceghccc-dsn.algolia.net/1/indexes/*/queries"
        # Playwright request typing expects values to be str|float|bool
        params: Dict[str, str | float | bool] = {
            "x-algolia-agent": "Algolia for JavaScript (5.27.0); Search (5.27.0); Browser",
            "x-algolia-api-key": "f490c20728b7866fc81c7b6e3d7e0e2b",
            "x-algolia-application-id": "ZPBCEGHCCC",
        }
        payload = {
            "requests": [
                {
                    "indexName": "companies",
                    "query": ticker,
                    "hitsPerPage": 1,
                    "filters": "isActivelyTrading:true",
                    "tagFilters": ["Stratosphere"],
                },
                {"indexName": "etfs", "query": ticker, "hitsPerPage": 1},
            ]
        }

        try:
            response = await page.request.post(algolia_url, params=params, data=payload)
            if response.status != 200:
                logger.error(f"Algolia Error {response.status} for {ticker}")
                return None

            data = await response.json()

            # Check companies
            if data["results"][0].get("hits"):
                return data["results"][0]["hits"][0]["identifier"]

            # Check ETFs
            if len(data["results"]) > 1 and data["results"][1].get("hits"):
                return data["results"][1]["hits"][0]["identifier"]

            logger.warning(f"Ticker not found: {ticker}")
            return None
        except Exception as e:
            logger.error(f"Error resolving {ticker}: {str(e)}")
            return None

    async def fetch_financials(
        self,
        page: Page,
        fiscal_ticker: str,
        ticker: str,
        statements: Optional[List[str]] = None,
        periods: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Navigate to each financial page and capture API responses.

        Args:
            page: Playwright page object
            fiscal_ticker: Fiscal.ai specific ID (e.g. 'NasdaqGS-AAPL')
            ticker: Standard ticker symbol (e.g. 'AAPL')
            statements: Optional list of statements to fetch (default: all)
            periods: Optional list of periods to fetch (default: all)

        Returns:
            Dict with 'saved_count', 'saved_statements', 'missing_statements',
            'total_expected', 'downloaded_bytes'
        """

        # Define all endpoints to visit
        all_statements = [
            "income-statement",
            "balance-sheet",
            "cash-flow-statement",
            "ratios",
        ]
        all_periods = ["annual", "quarterly"]

        # Use provided filters or defaults
        target_statements = statements or all_statements
        target_periods = periods or all_periods

        endpoints = [(s, p) for s in target_statements for p in target_periods]

        # Setup response listener to capture all API calls
        all_responses: List[Dict[str, Any]] = []
        captured_urls: Set[str] = set()  # Track URLs we've captured

        async def handle_response(response):
            try:
                url = response.url
                if "/v2/financials/" in url and response.status == 200:
                    if "application/json" in response.headers.get("content-type", ""):
                        try:
                            json_body = await response.json()
                            if (
                                "metrics" in json_body
                                and "dates" in json_body
                                and "data" in json_body
                            ):
                                # Only capture if we haven't seen this URL
                                if url not in captured_urls:
                                    captured_urls.add(url)
                                    all_responses.append(
                                        {"url": url, "data": json_body}
                                    )
                        except:
                            pass
            except:
                pass

        page.on("response", handle_response)

        start_time = time.time()

        for stmt, period in endpoints:
            page_url = (
                f"{self.base_url}/company/{fiscal_ticker}/financials/{stmt}/{period}"
            )
            logger.info(f"Navigating to {page_url}")

            try:
                # Navigate and wait for DOM content loaded
                await page.goto(
                    page_url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT
                )

                # Wait for the specific API response
                expected_url_pattern = f"/v2/financials/{stmt}/{period}/"

                # Wait for API response with timeout
                start_wait = time.time()
                captured = False
                while time.time() - start_wait < API_WAIT_PER_PAGE:
                    # Check if we already captured this endpoint's data
                    if any(expected_url_pattern in r["url"] for r in all_responses):
                        logger.debug(f"Captured {stmt} ({period}) data early")
                        captured = True
                        break
                    await asyncio.sleep(0.15)

                if not captured:
                    logger.warning(f"Did not capture {stmt} ({period}) within timeout")

                # Small buffer between pages
                await asyncio.sleep(MIN_WAIT_BETWEEN_PAGES)

            except asyncio.TimeoutError:
                logger.warning(f"Timeout loading {stmt} ({period}), continuing...")
                continue
            except Exception as e:
                logger.warning(f"Error loading {stmt} ({period}): {e}, continuing...")
                continue

        # Remove listener
        page.remove_listener("response", handle_response)

        elapsed = time.time() - start_time
        logger.info(
            f"Fetch completed in {elapsed:.1f}s, captured {len(all_responses)} responses"
        )

        # Estimate downloaded payload size from captured JSON responses.
        downloaded_bytes = 0
        for resp in all_responses:
            data = resp.get("data")
            if data is None:
                continue
            try:
                downloaded_bytes += len(
                    json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode(
                        "utf-8"
                    )
                )
            except (TypeError, ValueError):
                continue

        # Process captured responses - deduplicate by URL
        seen_urls: Set[str] = set()
        saved_count = 0
        saved_statements: List[str] = []

        for resp in all_responses:
            url = resp["url"]

            # Skip if already processed
            if url in seen_urls:
                continue
            seen_urls.add(url)

            data = resp["data"]

            # Determine statement type from URL
            if "/income-statement/" in url:
                stmt = "income-statement"
            elif "/balance-sheet/" in url:
                stmt = "balance-sheet"
            elif "/cash-flow-statement/" in url:
                stmt = "cash-flow-statement"
            elif "/ratios/" in url:
                stmt = "ratios"
            else:
                continue

            # Determine period
            if "/annual/" in url:
                period = "annual"
            elif "/quarterly/" in url:
                period = "quarterly"
            else:
                continue

            # Check if metrics count > 100 (full data)
            metrics_count = len(data.get("metrics", []))
            if metrics_count > 100:
                self.storage.save_report(ticker, fiscal_ticker, stmt, period, data)
                logger.info(
                    f"SUCCESS: Captured {stmt} ({period}) - {metrics_count} metrics"
                )
                saved_count += 1
                saved_statements.append(f"{stmt}/{period}")
            else:
                logger.warning(
                    f"SKIPPED: {stmt} ({period}) - insufficient metrics ({metrics_count})"
                )

        # Compute missing statements
        expected_set = {f"{s}/{p}" for s in target_statements for p in target_periods}
        missing_statements = sorted(expected_set - set(saved_statements))

        logger.info(f"Total saved: {saved_count}/{len(endpoints)} reports for {ticker}")
        return {
            "saved_count": saved_count,
            "saved_statements": saved_statements,
            "missing_statements": missing_statements,
            "total_expected": len(endpoints),
            "downloaded_bytes": downloaded_bytes,
        }

    async def process_ticker(self, context, ticker: str) -> Dict[str, Any]:
        """Resolve ticker and fetch all financials.

        Returns:
            Dict with 'fiscal_ticker', 'saved_count', 'saved_statements',
            'missing_statements', 'total_expected', 'error'
        """
        page = await context.new_page()
        try:
            fiscal_ticker = await self.resolve_ticker(page, ticker)
            if not fiscal_ticker:
                return {
                    "fiscal_ticker": None,
                    "saved_count": 0,
                    "saved_statements": [],
                    "missing_statements": [],
                    "total_expected": 8,
                    "downloaded_bytes": 0,
                    "error": f"Could not resolve ticker: {ticker}",
                }

            logger.info(f"Resolved {ticker} -> {fiscal_ticker}")
            fetch_result = await self.fetch_financials(page, fiscal_ticker, ticker)
            return {
                "fiscal_ticker": fiscal_ticker,
                **fetch_result,
                "error": None,
            }
        finally:
            await page.close()

    async def run(self, tickers: List[str]):
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                viewport={"width": 1280, "height": 720},
            )

            for ticker in tickers:
                await self.process_ticker(context, ticker)

            await browser.close()


if __name__ == "__main__":
    import os
    import sys

    os.makedirs("fiscal_scraper/data", exist_ok=True)
    storage = Storage(db_path="fiscal_scraper/data/financials.db")
    fetcher = FiscalFetcher(storage)

    # Default tickers - change as needed
    tickers = sys.argv[1:] if len(sys.argv) > 1 else ["TSCO"]
    asyncio.run(fetcher.run([t.upper() for t in tickers]))


async def fetch_and_save_ticker(
    ticker: str, db_path: str = "fiscal_scraper/data/financials.db", timeout: int = 120
) -> Dict[str, Any]:
    """Helper to fetch and save data for a single ticker with timeout control.

    Args:
        ticker: The ticker symbol to fetch
        db_path: Path to the SQLite database
        timeout: Maximum time in seconds for the entire operation

    Returns:
        Dict with 'success', 'saved_count', 'elapsed_time' keys
    """
    start_time = time.time()
    storage = Storage(db_path=db_path)
    fetcher = FiscalFetcher(storage)
    result: Dict[str, Any] = {
        "success": False,
        "saved_count": 0,
        "elapsed_time": 0,
        "error": None,
        "fiscal_ticker": None,
        "saved_statements": [],
        "missing_statements": [],
        "total_expected": 8,
        "downloaded_bytes": 0,
    }

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                viewport={"width": 1280, "height": 720},
            )
            try:
                # Apply overall timeout
                ticker_result = await asyncio.wait_for(
                    fetcher.process_ticker(context, ticker.upper()), timeout=timeout
                )
                result["fiscal_ticker"] = ticker_result.get("fiscal_ticker")
                result["saved_count"] = ticker_result.get("saved_count", 0)
                result["saved_statements"] = ticker_result.get("saved_statements", [])
                result["missing_statements"] = ticker_result.get(
                    "missing_statements", []
                )
                result["total_expected"] = ticker_result.get("total_expected", 8)
                result["downloaded_bytes"] = ticker_result.get("downloaded_bytes", 0)
                result["success"] = ticker_result.get("error") is None
                result["error"] = ticker_result.get("error")
            except asyncio.TimeoutError:
                result["error"] = f"Operation timed out after {timeout}s"
                logger.error(result["error"])
            finally:
                await browser.close()
    except Exception as e:
        result["error"] = str(e)
        logger.error(f"Error fetching {ticker}: {e}")

    result["elapsed_time"] = round(time.time() - start_time, 2)
    logger.info(
        f"Fetch {ticker}: {'success' if result['success'] else 'failed'} in {result['elapsed_time']}s"
    )

    # Write scrape log
    try:
        storage.log_scrape(
            ticker=ticker.upper(),
            fiscal_ticker=result.get("fiscal_ticker"),
            success=result["success"],
            saved_statements=result.get("saved_statements"),
            missing_statements=result.get("missing_statements"),
            saved_count=result.get("saved_count", 0),
            total_expected=result.get("total_expected", 8),
            elapsed_time=result["elapsed_time"],
            downloaded_bytes=result.get("downloaded_bytes", 0),
            error=result.get("error"),
        )
    except Exception as log_err:
        logger.warning(f"Failed to write scrape log for {ticker}: {log_err}")

    return result
