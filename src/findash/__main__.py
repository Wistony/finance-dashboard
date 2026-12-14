"""Command line: build the clean tables and print the data-quality report.

    python -m findash          # build, save cache, print report
    python -m findash summary  # also print yearly totals in UAH and USD
"""

from __future__ import annotations

import sys

from .config import load_settings
from .metrics import yearly_summary
from .pipeline import build, save_cache


def main(argv: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows console
    settings = load_settings()
    data = build(settings)
    save_cache(data, settings)
    print(data.report.to_text())
    print(f"\nТаблиці збережено в {settings.cache_dir}")
    if argv[:1] == ["summary"]:
        print("\nПідсумки по роках (без переказів):")
        print(yearly_summary(data.transactions).to_string())
    return 1 if data.report.has_errors else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
