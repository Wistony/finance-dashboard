"""Check a pull request against the repository rules before it may be merged.

Run in CI on every pull request:

    python tools/check_pr.py --base <base sha> --head <head sha>
        --title "<PR title>" --branch <head branch> [--labels "a,b"]

What it checks (each failure blocks the merge):
- PR title and every commit message are in Ukrainian (have Cyrillic letters);
- branch name is descriptive English: <kind>/<words-with-dashes>;
- the PR is small enough to review (override with the `large-pr` label);
- added lines hold no personal data: card numbers, IBANs, phone numbers,
  e-mails, and terms from the optional PRIVATE_TERMS secret (one per line).

The log never prints a matched value, only file and line: on a public repo
the CI log is public.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from dataclasses import dataclass

CYRILLIC = re.compile(r"[А-Яа-яІіЇїЄєҐґ]")
BRANCH_KINDS = ("feature", "fix", "perf", "refactor", "docs", "ci", "test", "chore")
BRANCH = re.compile(rf"^({'|'.join(BRANCH_KINDS)})/[a-z0-9]+(-[a-z0-9]+)*$")
BOT_BRANCH = re.compile(r"^dependabot/")
MERGE_COMMIT = re.compile(r"^Merge (pull request|branch|remote-tracking branch) ")

MAX_CHANGED_LINES = 1000
LARGE_PR_LABEL = "large-pr"

ALLOWED_EMAIL_DOMAINS = ("example.com", "example.org", "example.net", "anthropic.com")
CARD = re.compile(r"(?<![\d.])(?:\d[ -]?){12,18}\d(?![\d.])")
IBAN = re.compile(r"\bUA\d{27}\b", re.IGNORECASE)
PHONE = re.compile(r"(?<!\d)(?:\+?380|0)\d{9}(?!\d)")
EMAIL = re.compile(r"\b[\w.+-]+@([\w-]+\.)+[a-z]{2,}\b", re.IGNORECASE)


@dataclass(frozen=True)
class AddedLine:
    path: str
    number: int
    text: str


def luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def check_title(title: str) -> list[str]:
    if CYRILLIC.search(title):
        return []
    return ["Назва PR має бути українською."]


def check_branch(branch: str) -> list[str]:
    if BRANCH.match(branch) or BOT_BRANCH.match(branch):
        return []
    kinds = ", ".join(BRANCH_KINDS)
    return [
        f"Гілка «{branch}»: потрібна описова англійська назва <тип>/<слова-через-дефіс>, "
        f"тип один з: {kinds} (напр. feature/filters-select-all)."
    ]


def check_commits(subjects: list[str]) -> list[str]:
    bad = [s for s in subjects if not MERGE_COMMIT.match(s) and not CYRILLIC.search(s)]
    return [f"Коміт не українською: «{s}»" for s in bad]


def check_size(changed: int, labels: list[str]) -> list[str]:
    if changed <= MAX_CHANGED_LINES or LARGE_PR_LABEL in labels:
        return []
    return [
        f"PR завеликий для ревʼю: {changed} змінених рядків (ліміт {MAX_CHANGED_LINES}). "
        f"Розбий на менші PR або, якщо зміни механічні (напр. форматування), "
        f"постав мітку {LARGE_PR_LABEL}."
    ]


def _is_personal_email(match: re.Match[str]) -> bool:
    domain = match.group(0).split("@", 1)[1].lower()
    return not domain.endswith(ALLOWED_EMAIL_DOMAINS)


def personal_data(lines: list[AddedLine], private_terms: list[str]) -> list[str]:
    terms = [t.strip().lower() for t in private_terms if t.strip()]
    found = []
    for line in lines:
        kinds = []
        for m in CARD.finditer(line.text):
            digits = re.sub(r"\D", "", m.group(0))
            if 13 <= len(digits) <= 19 and luhn_ok(digits):
                kinds.append("номер картки")
                break
        if IBAN.search(line.text):
            kinds.append("IBAN")
        if PHONE.search(line.text):
            kinds.append("номер телефону")
        if any(_is_personal_email(m) for m in EMAIL.finditer(line.text)):
            kinds.append("e-mail")
        lowered = line.text.lower()
        if any(term in lowered for term in terms):
            kinds.append("слово зі списку особистих даних")
        if kinds:
            found.append(f"{line.path}:{line.number}: схоже на {', '.join(kinds)}")
    return found


def parse_added_lines(diff: str) -> list[AddedLine]:
    """Added lines of a `git diff --unified=0` output, with their new line numbers."""
    lines, path, number = [], "", 0
    for raw in diff.splitlines():
        if raw.startswith("+++ "):
            path = raw[6:] if raw.startswith("+++ b/") else ""
        elif raw.startswith("@@"):
            m = re.search(r"\+(\d+)", raw)
            number = int(m.group(1)) if m else 0
        elif raw.startswith("+") and path:
            lines.append(AddedLine(path, number, raw[1:]))
            number += 1
    return lines


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], check=True, capture_output=True, text=True, encoding="utf-8"
    ).stdout


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--branch", required=True)
    parser.add_argument("--labels", default="")
    args = parser.parse_args(argv)

    span = f"{args.base}...{args.head}"
    subjects = _git("log", "--format=%s", f"{args.base}..{args.head}").splitlines()
    numstat = _git("diff", "--numstat", span).splitlines()
    changed = sum(
        int(a) + int(d) for a, d, _ in (row.split("\t", 2) for row in numstat) if a != "-"
    )
    added = parse_added_lines(_git("diff", "--unified=0", "--no-color", span))
    labels = [x.strip() for x in args.labels.split(",") if x.strip()]
    private_terms = os.environ.get("PRIVATE_TERMS", "").splitlines()

    sections = {
        "Назва PR": check_title(args.title),
        "Гілка": check_branch(args.branch),
        "Коміти": check_commits(subjects),
        "Розмір": check_size(changed, labels),
        "Особисті дані": personal_data(added, private_terms),
    }
    failed = False
    for name, problems in sections.items():
        if problems:
            failed = True
            print(f"✗ {name}:")
            print("\n".join(f"    {p}" for p in problems))
        else:
            print(f"✓ {name}")
    if not private_terms:
        print("  (секрет PRIVATE_TERMS не задано: перевірка лише за шаблонами)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
