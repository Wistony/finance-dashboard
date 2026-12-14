"""Checks against Max's real exports. Skipped unless config.yaml / env points to them.

Run on your machine with: pytest tests/test_real_data.py
"""

import pytest

from findash.config import load_settings
from findash.pipeline import build

settings = load_settings()
pytestmark = pytest.mark.skipif(
    not (settings.spendee_dir.exists() and settings.rates_file.exists()),
    reason="real data is not available on this machine",
)


@pytest.fixture(scope="module")
def data():
    return build(settings)


def test_no_errors(data):
    assert not data.report.has_errors, data.report.to_text()


def test_every_transfer_has_a_twin(data):
    tx = data.transactions
    assert tx.loc[tx["is_transfer"], "transfer_pair"].notna().all()


def test_every_one_off_rule_matches(data):
    assert not data.report.by_code("one_off_no_match"), data.report.to_text()


def test_amounts_converted(data):
    tx = data.transactions
    assert tx["amount_uah"].notna().all() and tx["amount_usd"].notna().all()
