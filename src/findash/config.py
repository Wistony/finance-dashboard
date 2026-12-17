"""Settings: where the data lives and which reference files to use.

Settings come from ``config.yaml`` in the repository root (ignored by git).
Each value can be overridden with an environment variable, which is handy
for tests and one-off runs:

- ``FINDASH_SPENDEE_DIR``
- ``FINDASH_RATES_FILE``
- ``FINDASH_CACHE_DIR``
- ``FINDASH_REFERENCE_DIR``
- ``FINDASH_MONO_STATEMENTS_DIR``
- ``FINDASH_SILPO_DIR``
- ``FINDASH_GMAIL_DIR``

``FINDASH_CONFIG`` points to another settings file instead of ``config.yaml``
(for example ``demo/config.yaml`` with invented demo data).

Personal reference files (one-off expenses, label dictionary, wallets) live
next to the data, outside git. ``config/examples`` holds templates only.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES_DIR = REPO_ROOT / "config" / "examples"

_DEFAULTS = {
    "spendee_dir": "data/spendee",
    "rates_file": "data/nbu_rates_usd_eur.csv",
    "cache_dir": "cache",
    "reference_dir": "data/reference",
    "timezone": "Europe/Kyiv",
    "mono_statements_dir": "data/mono-statements",
    "mono_wallet": "Mono",
    "silpo_dir": "data/silpo",
    "silpo_merchant": "сільпо|silpo",
    "gmail_dir": "data/gmail",
}

_ENV = {
    "spendee_dir": "FINDASH_SPENDEE_DIR",
    "rates_file": "FINDASH_RATES_FILE",
    "cache_dir": "FINDASH_CACHE_DIR",
    "reference_dir": "FINDASH_REFERENCE_DIR",
    "mono_statements_dir": "FINDASH_MONO_STATEMENTS_DIR",
    "silpo_dir": "FINDASH_SILPO_DIR",
    "gmail_dir": "FINDASH_GMAIL_DIR",
}


@dataclass(frozen=True)
class Settings:
    spendee_dir: Path
    rates_file: Path
    cache_dir: Path
    timezone: str
    reference_dir: Path
    mono_statements_dir: Path | None = None  # Monobank statements; None or missing folder = skip
    mono_wallet: str = "Mono"
    silpo_dir: Path | None = (
        None  # Silpo receipts (receipts.csv, items.csv); None or missing = skip
    )
    silpo_merchant: str = "сільпо|silpo"  # whole Mono merchant name of the chain (regex, any case)
    gmail_dir: Path | None = (
        None  # files prepared from e-mails (findash.gmail); None or missing = skip
    )


def _resolve(value: str) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else REPO_ROOT / path


def load_settings(config_file: Path | None = None) -> Settings:
    """Read settings from config.yaml, then apply environment overrides."""
    values = dict(_DEFAULTS)
    if config_file is None:
        config_file = (
            _resolve(os.environ["FINDASH_CONFIG"])
            if os.environ.get("FINDASH_CONFIG")
            else REPO_ROOT / "config.yaml"
        )
    if config_file.exists():
        with open(config_file, encoding="utf-8") as fh:
            values.update({k: v for k, v in (yaml.safe_load(fh) or {}).items() if v is not None})
    for key, env in _ENV.items():
        if os.environ.get(env):
            values[key] = os.environ[env]
    return Settings(
        spendee_dir=_resolve(values["spendee_dir"]),
        rates_file=_resolve(values["rates_file"]),
        cache_dir=_resolve(values["cache_dir"]),
        reference_dir=_resolve(values["reference_dir"]),
        timezone=values["timezone"],
        mono_statements_dir=_resolve(values["mono_statements_dir"]),
        mono_wallet=values["mono_wallet"],
        silpo_dir=_resolve(values["silpo_dir"]),
        silpo_merchant=values["silpo_merchant"],
        gmail_dir=_resolve(values["gmail_dir"]),
    )
