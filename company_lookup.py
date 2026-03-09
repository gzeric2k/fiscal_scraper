# -*- coding: utf-8 -*-
"""Company/ticker lookup helper for fiscal.ai.

This script resolves a user-provided query (ticker or company name)
to fiscal.ai's internal identifier using HTTP requests (no browser needed).

Examples (run from the parent folder that contains `fiscal_scraper/`):

    python fiscal_scraper/company_lookup.py "Constellation Brands"
    python fiscal_scraper/company_lookup.py STZ
"""

import asyncio
import sys
from typing import Optional

try:
    import httpx
except ImportError:
    print("Please install httpx: pip install httpx")
    sys.exit(1)


ALGOLIA_URL = "https://zpbceghccc-dsn.algolia.net/1/indexes/*/queries"
ALGOLIA_HEADERS = {
    "x-algolia-agent": "Algolia for JavaScript (5.27.0); Search (5.27.0); Browser",
    "x-algolia-api-key": "f490c20728b7866fc81c7b6e3d7e0e2b",
    "x-algolia-application-id": "ZPBCEGHCCC",
    "Content-Type": "application/json",
}


async def resolve_to_fiscal_identifier(query: str) -> Optional[str]:
    """Resolve a ticker or company name to fiscal.ai identifier using HTTP.
    
    This is MUCH faster than the Playwright version (~100ms vs ~3s).
    """
    query = query.strip()
    if not query:
        return None

    payload = {
        "requests": [
            {
                "indexName": "companies",
                "query": query,
                "hitsPerPage": 1,
                "filters": "isActivelyTrading:true",
                "tagFilters": ["Stratosphere"],
            },
            {"indexName": "etfs", "query": query, "hitsPerPage": 1},
        ]
    }

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(ALGOLIA_URL, headers=ALGOLIA_HEADERS, json=payload)
            if resp.status_code != 200:
                return None
            data = resp.json()

            # Prefer companies
            company_hits = data.get("results", [{}])[0].get("hits")
            if company_hits:
                return company_hits[0].get("identifier")

            # Fallback to ETFs
            if len(data.get("results", [])) > 1:
                etf_hits = data.get("results", [{}, {}])[1].get("hits")
                if etf_hits:
                    return etf_hits[0].get("identifier")

            return None
    except Exception as e:
        print(f"Error resolving '{query}': {e}")
        return None


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: python fiscal_scraper/company_lookup.py <ticker-or-company-name>")
        return 2

    query = " ".join(sys.argv[1:])
    identifier = asyncio.run(resolve_to_fiscal_identifier(query))
    if not identifier:
        print("NOT_FOUND")
        return 1

    print(identifier)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

