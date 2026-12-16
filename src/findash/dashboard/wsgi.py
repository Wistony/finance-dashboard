"""Hosted demo: gunicorn findash.dashboard.wsgi:server

Runs only on invented data from tools/make_demo_data.py (see findash.hosting)
and asks for the login and password from FINDASH_AUTH_USER / FINDASH_AUTH_PASSWORD.
"""

from __future__ import annotations

from ..config import load_settings
from ..hosting import add_basic_auth, check_demo_only
from ..pipeline import build
from .app import create_app

_settings = load_settings()
check_demo_only(_settings)
app = create_app(build(_settings))
add_basic_auth(app.server)
server = app.server
