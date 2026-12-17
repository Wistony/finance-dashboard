"""Run the dashboard: python -m findash.dashboard  ->  http://127.0.0.1:8050

FINDASH_PORT sets another port (e.g. 8051 for the demo next to the real dashboard).
FINDASH_DEBUG=1 turns on Dash debug mode (error pop-ups, reload on code change). It is off by default:
debug mode makes every click slower and runs the server in a second, child process.
"""

from __future__ import annotations

import os
import sys

from ..pipeline import build
from .app import create_app


def debug_mode() -> bool:
    return os.environ.get("FINDASH_DEBUG", "").strip().lower() in ("1", "true", "yes", "on")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    data = build()
    print(data.report.to_text())
    create_app(data).run(
        debug=debug_mode(), host="127.0.0.1", port=int(os.environ.get("FINDASH_PORT", "8050"))
    )


if __name__ == "__main__":
    main()
