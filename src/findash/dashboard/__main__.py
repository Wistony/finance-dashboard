"""Run the dashboard: python -m findash.dashboard  ->  http://127.0.0.1:8050

FINDASH_PORT sets another port (e.g. 8051 for the demo next to the real dashboard).
"""

from __future__ import annotations

import os
import sys

from ..pipeline import build
from .app import create_app


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    data = build()
    print(data.report.to_text())
    create_app(data).run(debug=False, host="127.0.0.1", port=int(os.environ.get("FINDASH_PORT", "8050")))


if __name__ == "__main__":
    main()
