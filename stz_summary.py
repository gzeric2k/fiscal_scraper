# -*- coding: utf-8 -*-
"""Backward-compatible wrapper.

`stz_summary.py` is kept for compatibility and forwards to `summary.py`.
"""

from __future__ import annotations

import sys

import summary


def main() -> int:
    # Keep old behavior: one ticker argument means core annual latest 3 rows by default
    if len(sys.argv) < 2:
        print("Usage: python fiscal_scraper/stz_summary.py <ticker>")
        return 2
    return summary.main()


if __name__ == "__main__":
    raise SystemExit(main())
