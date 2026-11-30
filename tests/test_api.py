"""HTTP surface: settings masking, URL validation, agent auth, MCP mount."""
from __future__ import annotations

import os
import sys
import tempfile

# Configure the app before importing it: the store path and the fixed token.
_TMP = tempfile.mkdtemp(prefix="ea-test-")
os.environ.setdefault("DB_PATH", os.path.join(_TMP, "app.db"))
os.environ.setdefault("SHOT_DIR", os.path.join(_TMP, "shots"))
os.environ["API_TOKEN"] = "test-token"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_status_and_ping(client):
    assert client.get("/api/ping").json() == {"ok": True, "app": "edpuzzle-auto"}
    status = client.get("/api/status").json()
    assert status["ok"] is True
    assert "model_configured" in status
    assert status["extension_version"]


def test_ui_pages_render(client):
    for path in ("/", "/settings"):
        res = client.get(path)
        assert res.status_code == 200
        assert "Edpuzzle Auto" in res.text


def test_job_creation_rejects_non_assignment_links(client):
    res = client.post("/api/jobs", json={"url": "https://example.com/assignments/x/watch"})
    assert res.status_code == 400
    assert "edpuzzle" in res.json()["detail"].lower()

    res = client.post("/api/jobs", json={"url": "https://edpuzzle.com/teacher"})
    assert res.status_code == 400


def test_settings_round_trip_masks_the_key(client):
    res = client.post("/api/settings", json={"llm_model": "gpt-4o-mini", "llm_api_key": "sk-test-123456"})
    body = res.json()
    assert body["llm_api_key_set"] is True
    assert "sk-test" not in str(body)
    assert body["llm_api_key_masked"].startswith("sk-t")

    # A blank key keeps the stored one.
    body2 = client.post("/api/settings", json={"llm_model": "other-model"}).json()
    assert body2["llm_api_key_set"] is True
    assert body2["llm_model"] == "other-model"

    res = client.post("/api/settings", json={"max_minutes": 99999})
    assert res.json()["max_minutes"] == 180


def test_agent_endpoints_need_the_bearer_token(client):
    assert client.post("/agent/solve", json={"url": "https://edpuzzle.com/assignments/a/watch"}).status_code == 401
    assert client.get("/agent/jobs/nope").status_code == 401
    assert client.get("/mcp/").status_code in (401, 405)

    bad = {"Authorization": "Bearer wrong"}
    assert client.post("/agent/solve", json={"url": "https://edpuzzle.com/assignments/a/watch"},
                       headers=bad).status_code == 401


def test_mcp_endpoint_accepts_the_token(client):
    res = client.post("/mcp/", headers={"Authorization": "Bearer test-token"},
                      json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert res.status_code != 401
