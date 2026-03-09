# -*- coding: utf-8 -*-
"""Benchmark fiscal scraper MCP query speed with random tickers/metrics."""

from __future__ import annotations

import argparse
import asyncio
import random
import sqlite3
import statistics
import time
from typing import Any, Dict, List

from . import mcp_server
from .summary import CATALOG


def _percentile(values: List[float], p: float) -> float:
    if not values:
        return 0.0
    if len(values) == 1:
        return values[0]
    ordered = sorted(values)
    idx = (len(ordered) - 1) * p
    lo = int(idx)
    hi = min(lo + 1, len(ordered) - 1)
    frac = idx - lo
    return ordered[lo] * (1 - frac) + ordered[hi] * frac


def _pick_random_metrics(
    rng: random.Random, min_n: int = 1, max_n: int = 4
) -> List[str]:
    keys = list(CATALOG.keys())
    n = rng.randint(min_n, max_n)
    return rng.sample(keys, n)


def _load_tickers(db_path: str) -> List[str]:
    conn = sqlite3.connect(db_path)
    conn.text_factory = str
    try:
        cur = conn.cursor()
        cur.execute("SELECT DISTINCT ticker FROM financial_reports ORDER BY ticker")
        return [row[0] for row in cur.fetchall()]
    finally:
        conn.close()


async def _run_summary_case(
    ticker: str, metrics: List[str], periods: List[str], limit: int
) -> Dict[str, Any]:
    start = time.perf_counter()
    result = await mcp_server.get_financial_summary(
        ticker=ticker,
        metrics=metrics,
        periods=periods,
        limit=limit,
    )
    elapsed = time.perf_counter() - start
    ok = isinstance(result, dict) and "error" not in result
    return {
        "type": "get_financial_summary",
        "ticker": ticker,
        "metrics": metrics,
        "ok": ok,
        "elapsed": elapsed,
        "error": None if ok else result.get("error", "unknown_error"),
    }


async def _run_raw_case(
    ticker: str, statement_type: str, period: str
) -> Dict[str, Any]:
    start = time.perf_counter()
    result = await mcp_server.get_raw_statement(
        ticker=ticker,
        statement_type=statement_type,
        period=period,
    )
    elapsed = time.perf_counter() - start
    ok = isinstance(result, dict) and "error" not in result
    return {
        "type": "get_raw_statement",
        "ticker": ticker,
        "statement_type": statement_type,
        "period": period,
        "ok": ok,
        "elapsed": elapsed,
        "error": None if ok else result.get("error", "unknown_error"),
    }


async def _run_cold_case(ticker: str, timeout: int) -> Dict[str, Any]:
    start = time.perf_counter()
    result = await mcp_server.ensure_ticker_data_with_timeout(
        ticker=ticker, timeout=timeout
    )
    elapsed = time.perf_counter() - start
    ok = bool(result.get("success"))
    return {
        "type": "cold_ensure_ticker",
        "ticker": ticker,
        "ok": ok,
        "elapsed": elapsed,
        "existed": result.get("existed"),
        "error": result.get("error"),
    }


def _summarize(rows: List[Dict[str, Any]], label: str) -> None:
    times = [r["elapsed"] for r in rows]
    oks = [r for r in rows if r.get("ok")]
    fails = [r for r in rows if not r.get("ok")]
    print(f"\n=== {label} ===")
    print(
        f"count={len(rows)}, success={len(oks)}, fail={len(fails)}, success_rate={len(oks) / len(rows) * 100:.1f}%"
    )
    if times:
        print(
            "latency_sec: "
            f"min={min(times):.3f}, p50={_percentile(times, 0.5):.3f}, "
            f"p90={_percentile(times, 0.9):.3f}, max={max(times):.3f}, avg={statistics.mean(times):.3f}"
        )
    if fails:
        print("sample_failures:")
        for r in fails[:5]:
            print(f"- {r}")


async def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark fiscal-ai query speed")
    parser.add_argument("--db-path", default="fiscal_scraper/data/financials.db")
    parser.add_argument("--seed", type=int, default=20260301)
    parser.add_argument("--summary-cases", type=int, default=20)
    parser.add_argument("--raw-cases", type=int, default=20)
    parser.add_argument("--cold-cases", type=int, default=3)
    parser.add_argument("--cold-timeout", type=int, default=30)
    args = parser.parse_args()

    rng = random.Random(args.seed)
    tickers = _load_tickers(args.db_path)
    if not tickers:
        raise RuntimeError("No tickers in financial_reports table")

    print(f"Loaded tickers={len(tickers)} from {args.db_path}")

    # Warm path: get_financial_summary with random ticker + random metrics
    summary_tasks = []
    for _ in range(args.summary_cases):
        ticker = rng.choice(tickers)
        metrics = _pick_random_metrics(rng)
        periods = [rng.choice(["annual", "quarterly"])]
        limit = rng.randint(2, 5)
        summary_tasks.append(_run_summary_case(ticker, metrics, periods, limit))

    summary_results = await asyncio.gather(*summary_tasks)
    _summarize(summary_results, "Warm path: get_financial_summary")

    # Warm path: get_raw_statement with random ticker/statement/period
    statement_types = [
        "income-statement",
        "balance-sheet",
        "cash-flow-statement",
        "ratios",
    ]
    raw_tasks = []
    for _ in range(args.raw_cases):
        ticker = rng.choice(tickers)
        st = rng.choice(statement_types)
        period = rng.choice(["annual", "quarterly"])
        raw_tasks.append(_run_raw_case(ticker, st, period))

    raw_results = await asyncio.gather(*raw_tasks)
    _summarize(raw_results, "Warm path: get_raw_statement")

    # Cold path: random pseudo tickers (likely not in DB, may trigger network fetch)
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    cold_tickers: List[str] = []
    while len(cold_tickers) < args.cold_cases:
        candidate = "".join(rng.choice(letters) for _ in range(rng.randint(3, 5)))
        if candidate not in tickers and candidate not in cold_tickers:
            cold_tickers.append(candidate)

    cold_tasks = [_run_cold_case(t, args.cold_timeout) for t in cold_tickers]
    cold_results = await asyncio.gather(*cold_tasks)
    _summarize(
        cold_results,
        f"Cold path: ensure_ticker_data_with_timeout(timeout={args.cold_timeout}s)",
    )

    print("\nSample warm calls:")
    for row in summary_results[:5]:
        print(
            f"- ticker={row['ticker']} metrics={row['metrics']} elapsed={row['elapsed']:.3f}s ok={row['ok']}"
        )


if __name__ == "__main__":
    asyncio.run(main())
