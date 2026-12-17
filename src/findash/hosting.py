"""Safety checks and password protection for the hosted demo.

The hosted dashboard must only ever show invented data from
``tools/make_demo_data.py``. ``check_demo_only`` refuses to start otherwise:

- ``FINDASH_CONFIG`` must point to a settings file marked ``demo: true``;
- every data path in the settings must be inside the ``demo/`` folder;
- the personal ``data/`` folder and ``config.yaml`` must not exist next to the code.

``add_basic_auth`` asks every visitor for a login and password (HTTP Basic auth).
Both come from environment variables and the app does not start without them.
"""

from __future__ import annotations

import hmac
import os
from pathlib import Path

import yaml
from flask import Flask, Response, request

from .config import REPO_ROOT, Settings, _resolve

DEMO_DIR = REPO_ROOT / "demo"
USER_ENV = "FINDASH_AUTH_USER"
PASSWORD_ENV = "FINDASH_AUTH_PASSWORD"


class NotDemoDataError(RuntimeError):
    """The hosted app was pointed at something other than invented demo data."""


def _inside(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
        return True
    except ValueError:
        return False


def check_demo_only(
    settings: Settings, config_file: Path | None = None, repo_root: Path = REPO_ROOT
) -> None:
    """Raise NotDemoDataError unless the settings describe demo data only."""
    demo_dir = repo_root / "demo"
    if config_file is None:
        if not os.environ.get("FINDASH_CONFIG"):
            raise NotDemoDataError(
                "FINDASH_CONFIG не задано: демо запускається лише з demo/config.yaml"
            )
        config_file = _resolve(os.environ["FINDASH_CONFIG"])
    if not config_file.exists():
        raise NotDemoDataError(f"Немає файла налаштувань {config_file}")
    with open(config_file, encoding="utf-8") as fh:
        values = yaml.safe_load(fh) or {}
    if values.get("demo") is not True:
        raise NotDemoDataError(f"{config_file.name} не позначено як демо (demo: true)")

    paths = {
        "spendee_dir": settings.spendee_dir,
        "rates_file": settings.rates_file,
        "reference_dir": settings.reference_dir,
        "cache_dir": settings.cache_dir,
    }
    if settings.mono_statements_dir is not None:
        paths["mono_statements_dir"] = settings.mono_statements_dir
    if settings.silpo_dir is not None:
        paths["silpo_dir"] = settings.silpo_dir
    if settings.gmail_dir is not None:
        paths["gmail_dir"] = settings.gmail_dir
    outside = [name for name, path in paths.items() if not _inside(path, demo_dir)]
    if outside:
        raise NotDemoDataError("Шляхи поза demo/: " + ", ".join(outside))

    personal = [name for name in ("data", "config.yaml") if (repo_root / name).exists()]
    if personal:
        raise NotDemoDataError("Поруч із кодом є особисті дані: " + ", ".join(personal))


def add_basic_auth(server: Flask, user: str | None = None, password: str | None = None) -> None:
    """Ask for a login and password on every request. Refuse to start without them."""
    user = user if user is not None else os.environ.get(USER_ENV, "")
    password = password if password is not None else os.environ.get(PASSWORD_ENV, "")
    if not user or not password:
        raise RuntimeError(f"Задай {USER_ENV} і {PASSWORD_ENV}: демо не відкривається без пароля")
    expected_user, expected_password = user.encode(), password.encode()

    @server.before_request
    def _require_password():
        auth = request.authorization
        given_user = (auth.username or "").encode() if auth else b""
        given_password = (auth.password or "").encode() if auth else b""
        # Compare both parts every time so the answer takes the same time.
        ok_user = hmac.compare_digest(given_user, expected_user)
        ok_password = hmac.compare_digest(given_password, expected_password)
        if not (ok_user and ok_password):
            return Response(
                "Потрібен пароль",
                401,
                {"WWW-Authenticate": 'Basic realm="Finance demo", charset="UTF-8"'},
            )
        return None
