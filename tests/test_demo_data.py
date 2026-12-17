"""The demo data generator gives a clean data set that the whole pipeline reads without problems."""

import subprocess
import sys

from findash.config import REPO_ROOT, load_settings
from findash.pipeline import build

SCRIPT = REPO_ROOT / "tools" / "make_demo_data.py"


def _generate(tmp_path, seed, *extra):
    out = tmp_path / f"demo{seed}"
    subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--out",
            str(out),
            "--seed",
            str(seed),
            "--years",
            "2",
            "--end",
            "2026-06-30",
            *extra,
        ],
        check=True,
        capture_output=True,
    )
    return out


def test_demo_data_builds_without_warnings(tmp_path):
    data = build(load_settings(_generate(tmp_path, 3) / "config.yaml"))
    issues = [i for i in data.report.issues if i.severity in ("error", "warning")]
    assert issues == []
    tx = data.transactions
    assert {"income", "expense", "transfer"} <= set(tx["kind"])
    assert tx["is_one_off"].any()
    assert tx["merchant"].notna().any()
    assert set(data.label_dictionary["type"]) >= {"subscription", "trip", "subcategory"}


def test_same_seed_same_data_and_new_seed_new_trends(tmp_path):
    a, b, c = (_generate(tmp_path / str(n), seed) for n, seed in enumerate((5, 5, 6)))

    def read(out):
        return (out / "spendee" / "mono.csv").read_text(encoding="utf-8")

    assert read(a) == read(b)
    assert read(a) != read(c)


def test_issues_option_gives_data_warnings(tmp_path):
    data = build(load_settings(_generate(tmp_path, 3, "--issues") / "config.yaml"))
    codes = {i.code for i in data.report.issues}
    assert {
        "rate_fallback",
        "unknown_label",
        "no_category",
        "unpaired_transfer",
        "one_off_no_match",
        "trimmed_spaces",
        "label_spaces",
    } <= codes
    errors = {i.code for i in data.report.issues if i.severity == "error"}
    assert errors == {"unknown_currency", "bad_date"}


def test_demo_income_mostly_covers_spending(tmp_path):
    tx = build(load_settings(_generate(tmp_path, 177876) / "config.yaml")).transactions
    tx = tx[tx["kind"] != "transfer"].assign(a=lambda d: d["amount_uah"].abs())
    months = tx.groupby(["month", "kind"])["a"].sum().unstack().iloc[1:-1]
    assert (months["income"] > months["expense"]).mean() >= 0.6


def test_demo_has_silpo_receipts_linked_to_spendee(tmp_path):
    s = build(load_settings(_generate(tmp_path, 3) / "config.yaml")).silpo
    assert not s.empty
    assert s.receipts["tx_id"].notna().all()  # every demo receipt was paid by the demo card
    assert (s.payments["receipt_id"].isna()).any()  # and some purchases have no receipt
    paid = s.items.groupby("receipt_id")["line_uah"].sum()
    r = s.receipts.set_index("receipt_id")
    assert (paid - r["bonuses_used_uah"] - r["paid_uah"]).abs().max() < 0.05
