"""Fail if git tracks anything that may hold personal data.

Run in CI before tests:  python tools/check_repo_clean.py

Personal data lives in gitignored folders (data/, config.yaml); demo data is
generated on the fly. Only empty templates in config/examples may be tracked
as data files.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import PurePosixPath

FORBIDDEN_DIRS = ("data", "demo", "cache", "private-reference")
FORBIDDEN_FILES = ("config.yaml", ".env")
DATA_SUFFIXES = {
    ".csv",
    ".tsv",
    ".xlsx",
    ".xls",
    ".ods",
    ".pdf",
    ".parquet",
    ".feather",
    ".pkl",
    ".pickle",
    ".db",
    ".sqlite",
    ".sqlite3",
    ".json",
    ".zip",
    ".tgz",
    ".gz",
    ".bundle",
}
ALLOWED_DATA_DIRS = ("config/examples",)
# Tool settings that hold no data (shared Claude Code permissions and hooks).
ALLOWED_FILES = (".claude/settings.json",)


def problems(paths: list[str]) -> list[str]:
    found = []
    for raw in paths:
        path = PurePosixPath(raw)
        if path.parts and path.parts[0] in FORBIDDEN_DIRS:
            found.append(f"{raw}: папка з особистими або згенерованими даними")
        elif path.name in FORBIDDEN_FILES:
            found.append(f"{raw}: локальні налаштування")
        elif (
            path.suffix.lower() in DATA_SUFFIXES
            and not raw.startswith(ALLOWED_DATA_DIRS)
            and raw not in ALLOWED_FILES
        ):
            found.append(f"{raw}: файл даних поза config/examples")
    return found


def main() -> int:
    tracked = subprocess.run(
        ["git", "ls-files"], check=True, capture_output=True, text=True, encoding="utf-8"
    ).stdout.splitlines()
    found = problems(tracked)
    if found:
        print("У репозиторії є файли, яким там не місце:")
        print("\n".join(f"  {line}" for line in found))
        return 1
    print(f"OK: {len(tracked)} файлів, особистих даних не знайдено")
    return 0


if __name__ == "__main__":
    sys.exit(main())
