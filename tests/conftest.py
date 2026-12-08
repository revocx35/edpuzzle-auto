"""Shared test setup: temp paths, token, and one app client for the whole run.

The MCP session manager can only be started once per process, so every HTTP test
reuses one session-scoped client (and therefore one app instance).
"""
from __future__ import annotations

import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="rubikon-test-")
os.environ.setdefault("DB_PATH", os.path.join(_TMP, "app.db"))
os.environ.setdefault("SHOT_DIR", os.path.join(_TMP, "shots"))
os.environ.setdefault("UPLOAD_DIR", os.path.join(_TMP, "uploads"))
os.environ["API_TOKEN"] = "test-token"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as instance:
        yield instance
