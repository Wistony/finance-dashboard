"""PR rules check: title, branch, commits, size and personal data in added lines."""

import importlib.util
import sys

from findash.config import REPO_ROOT

spec = importlib.util.spec_from_file_location("check_pr", REPO_ROOT / "tools" / "check_pr.py")
check_pr = importlib.util.module_from_spec(spec)
sys.modules["check_pr"] = check_pr  # dataclasses look the module up
spec.loader.exec_module(check_pr)


def _line(text, path="src/x.py", number=1):
    return check_pr.AddedLine(path, number, text)


def test_title_must_be_ukrainian():
    assert check_pr.check_title("Фільтр: вибрати все") == []
    assert check_pr.check_title("Add select all") != []


def test_branch_names():
    for good in (
        "feature/filters-select-all",
        "fix/x",
        "perf/no-debug-and-cache",
        "dependabot/pip/x",
    ):
        assert check_pr.check_branch(good) == [], good
    for bad in ("main", "claude/project-thread-abc123", "feature/Filters", "my-branch", "feature/"):
        assert check_pr.check_branch(bad) != [], bad


def test_commits_ukrainian_merges_skipped():
    subjects = [
        "Додати фільтр",
        "Merge pull request #1 from someone/feature/x",
        "Merge branch 'main' into feature/x",
        "Add filter",
    ]
    assert check_pr.check_commits(subjects) == ["Коміт не українською: «Add filter»"]


def test_size_limit_and_label_override():
    assert check_pr.check_size(check_pr.MAX_CHANGED_LINES, []) == []
    assert check_pr.check_size(check_pr.MAX_CHANGED_LINES + 1, []) != []
    assert check_pr.check_size(5000, [check_pr.LARGE_PR_LABEL]) == []


def test_personal_data_patterns():
    # Public test numbers / made-up values, glued at runtime so that this file
    # itself passes the check in CI.
    bad = [
        "card = '4111 1111 " + "1111 1111'",
        "iban = 'UA2132231300000" + "26007233566001'",
        "phone = '+38050" + "1234567'",
        "mail = 'someone@" + "gmail.com'",
    ]
    for text in bad:
        assert check_pr.personal_data([_line(text)], []) != [], text


def test_personal_data_allows_ordinary_code():
    ok = [
        "amount = 1234567890123",  # not a valid card number (Luhn)
        "ts = 1734400000.123456",
        "author = 'noreply@anthropic.com'",
        "mail = 'demo@example.com'",
        "colors = ['#1f77b4', '#ff7f0e']",
    ]
    assert check_pr.personal_data([_line(t) for t in ok], []) == []


def test_private_terms_case_insensitive_and_hidden_in_report():
    found = check_pr.personal_data([_line("name = 'Secretshop Kyiv'", "a.py", 7)], ["secretshop"])
    assert found == ["a.py:7: схоже на слово зі списку особистих даних"]
    assert "Secretshop" not in found[0]


def test_parse_added_lines_numbers():
    diff = (
        "diff --git a/a.py b/a.py\n"
        "--- a/a.py\n"
        "+++ b/a.py\n"
        "@@ -1,0 +3,2 @@\n"
        "+x = 1\n"
        "+y = 2\n"
        "diff --git a/old.py b/old.py\n"
        "--- a/old.py\n"
        "+++ /dev/null\n"
        "@@ -1 +0,0 @@\n"
        "-gone\n"
    )
    lines = check_pr.parse_added_lines(diff)
    assert [(x.path, x.number, x.text) for x in lines] == [
        ("a.py", 3, "x = 1"),
        ("a.py", 4, "y = 2"),
    ]
