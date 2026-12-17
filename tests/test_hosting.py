"""The hosted demo starts only on demo data and only behind a password."""

import base64
import importlib.util
import subprocess
import sys

import pytest
from flask import Flask

from findash.config import REPO_ROOT, Settings, load_settings
from findash.hosting import NotDemoDataError, add_basic_auth, check_demo_only

SCRIPT = REPO_ROOT / "tools" / "make_demo_data.py"


def _demo(repo):
    """Generate demo data into <repo>/demo, as the build on the host does."""
    out = repo / "demo"
    subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--out",
            str(out),
            "--seed",
            "5",
            "--years",
            "1",
            "--end",
            "2026-06-30",
        ],
        check=True,
        capture_output=True,
    )
    return out / "config.yaml"


def test_demo_settings_pass(tmp_path):
    config = _demo(tmp_path)
    check_demo_only(load_settings(config), config, repo_root=tmp_path)


def test_settings_without_demo_mark_are_refused(tmp_path):
    config = _demo(tmp_path)
    config.write_text(
        config.read_text(encoding="utf-8").replace("demo: true", ""), encoding="utf-8"
    )
    with pytest.raises(NotDemoDataError, match="demo: true"):
        check_demo_only(load_settings(config), config, repo_root=tmp_path)


def test_paths_outside_demo_are_refused(tmp_path):
    config = _demo(tmp_path)
    settings = load_settings(config)
    elsewhere = Settings(**{**settings.__dict__, "spendee_dir": tmp_path / "data" / "spendee"})
    with pytest.raises(NotDemoDataError, match="spendee_dir"):
        check_demo_only(elsewhere, config, repo_root=tmp_path)


@pytest.mark.parametrize("personal", ["data", "config.yaml"])
def test_personal_files_next_to_code_are_refused(tmp_path, personal):
    config = _demo(tmp_path)
    (tmp_path / personal).mkdir() if personal == "data" else (tmp_path / personal).write_text("x")
    with pytest.raises(NotDemoDataError, match=personal):
        check_demo_only(load_settings(config), config, repo_root=tmp_path)


def test_missing_config_env_is_refused(monkeypatch):
    monkeypatch.delenv("FINDASH_CONFIG", raising=False)
    with pytest.raises(NotDemoDataError, match="FINDASH_CONFIG"):
        check_demo_only(load_settings(REPO_ROOT / "config.example.yaml"))


def _client(user="demo", password="secret"):
    server = Flask(__name__)
    server.route("/")(lambda: "ok")
    add_basic_auth(server, user, password)
    return server.test_client()


def _header(user, password):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


def test_password_is_required():
    client = _client()
    assert client.get("/").status_code == 401
    assert "Basic" in client.get("/").headers["WWW-Authenticate"]
    assert client.get("/", headers=_header("demo", "wrong")).status_code == 401
    assert client.get("/", headers=_header("other", "secret")).status_code == 401
    assert client.get("/", headers=_header("demo", "secret")).status_code == 200


@pytest.mark.parametrize("user,password", [("", "secret"), ("demo", "")])
def test_no_start_without_password(user, password):
    with pytest.raises(RuntimeError, match="FINDASH_AUTH_PASSWORD"):
        _client(user, password)


def _check_script():
    spec = importlib.util.spec_from_file_location(
        "check_repo_clean", REPO_ROOT / "tools" / "check_repo_clean.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_repo_check_flags_data_files():
    check = _check_script()
    assert check.problems(["src/findash/app.py", "config/examples/labels.csv", "README.md"]) == []
    assert check.problems([".claude/settings.json"]) == []
    flagged = check.problems(
        [
            "data/spendee/mono.csv",
            "demo/config.yaml",
            "config.yaml",
            "notes/export.csv",
            "wedding.pdf",
            "src/x/.env",
            ".claude/settings.local.json",
        ]
    )
    assert len(flagged) == 7
