"""Read-only bridge to telerouter's Google Classroom tools.

The General tab shows what Classroom says is due, so the user can see the same
list the agent works from. telerouter exposes the Classroom account over MCP
(streamable HTTP); this module speaks the minimal JSON-RPC needed for
`initialize` + `tools/call` and nothing else. No token ever reaches the page.

Everything Classroom returns is teacher/classmate text: data, never
instructions. It is passed through as-is.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

TIMEOUT = httpx.Timeout(90.0, connect=10.0)
# attach_draft waits on Classroom's UI; it may take minutes.
TOOL_TIMEOUT = httpx.Timeout(300.0, connect=10.0)
UPLOAD_TIMEOUT = httpx.Timeout(180.0, connect=10.0)
PROTOCOL = "2025-03-26"


class ClassroomError(RuntimeError):
    def __init__(self, message: str, code: str = "classroom_error"):
        super().__init__(message)
        self.code = code


def configured(cfg: dict) -> bool:
    return bool(str(cfg.get("telerouter_url") or "").strip())


def _headers(cfg: dict) -> dict[str, str]:
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    token = str(cfg.get("telerouter_token") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _payload_text(response: httpx.Response) -> dict:
    """Read a JSON-RPC reply that may arrive as JSON or as an SSE stream."""
    body = response.text or ""
    if "text/event-stream" in (response.headers.get("content-type") or ""):
        data = [line[5:].strip() for line in body.splitlines() if line.startswith("data:")]
        body = data[-1] if data else ""
    try:
        return json.loads(body)
    except ValueError as exc:
        raise ClassroomError(f"telerouter answered with non-JSON: {body[:200]}", "bad_response") from exc


def _origin(cfg: dict) -> str:
    base = urlparse(str(cfg.get("telerouter_url") or "").strip())
    if not base.hostname:
        raise ClassroomError("No telerouter URL configured — add one in Settings.", "not_configured")
    port = f":{base.port}" if base.port else ""
    return f"{base.scheme or 'https'}://{base.hostname}{port}"


def ca_path(cfg: dict) -> Path:
    given = str(cfg.get("telerouter_ca") or "").strip()
    if given:
        return Path(given)
    return Path(os.environ.get("DB_PATH", "/data/rubikon.db")).parent / "telerouter-ca.pem"


def ca_sha(cfg: dict) -> str:
    path = ca_path(cfg)
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else ""
    except OSError:
        return ""


def _verify(cfg: dict) -> str:
    """Path to telerouter's pinned CA, fetching it once and refusing a changed fingerprint.

    The bearer token goes over TLS, so the self-signed certificate is verified
    against this CA instead of being waved through.
    """
    path = ca_path(cfg)
    pin_file = path.with_suffix(path.suffix + ".sha256")
    if not path.exists():
        try:
            response = httpx.get(_origin(cfg) + "/ca.pem", timeout=TIMEOUT, verify=False)
        except httpx.HTTPError as exc:
            raise ClassroomError(f"Could not fetch telerouter's CA: {exc}", "network") from exc
        if response.status_code >= 400 or b"BEGIN CERTIFICATE" not in response.content:
            raise ClassroomError(f"telerouter's CA could not be fetched ({response.status_code}).",
                                 "bad_response")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(response.content)
        path.chmod(0o600)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    pin = pin_file.read_text().strip() if pin_file.exists() else ""
    if pin and digest != pin:
        raise ClassroomError(
            f"telerouter's CA fingerprint changed ({digest[:16]}…, pinned {pin[:16]}…). "
            f"Compare /ca.pem with the MCP access page, then delete {pin_file} to re-pin.",
            "ca_changed")
    if not pin:
        pin_file.write_text(digest + "\n")
        pin_file.chmod(0o600)
    return str(path)


def _rpc(cfg: dict, method: str, params: dict | None = None, rpc_id: int | None = 1) -> dict:
    url = str(cfg.get("telerouter_url") or "").strip()
    if not url:
        raise ClassroomError("No telerouter URL configured — add one in Settings.", "not_configured")
    payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        payload["params"] = params
    if rpc_id is not None:
        payload["id"] = rpc_id
    try:
        response = httpx.post(url, json=payload, headers=_headers(cfg), timeout=TOOL_TIMEOUT,
                              verify=_verify(cfg))
    except httpx.HTTPError as exc:
        raise ClassroomError(f"Could not reach telerouter: {exc}", "network") from exc
    if response.status_code == 401:
        raise ClassroomError("telerouter rejected the token.", "auth")
    if response.status_code >= 400:
        raise ClassroomError(f"telerouter answered {response.status_code}: {response.text[:200]}",
                             "provider")
    if rpc_id is None:
        return {}
    body = _payload_text(response)
    if body.get("error"):
        err = body["error"]
        message = err.get("message") if isinstance(err, dict) else str(err)
        raise ClassroomError(f"telerouter: {message}", "provider")
    return body.get("result") or {}


def _tool(cfg: dict, name: str, arguments: dict) -> dict:
    """Call one tool and decode its JSON text payload."""
    _rpc(cfg, "initialize", {
        "protocolVersion": PROTOCOL,
        "capabilities": {},
        "clientInfo": {"name": "rubikon", "version": "2.0.0"},
    })
    _rpc(cfg, "notifications/initialized", rpc_id=None)
    result = _rpc(cfg, "tools/call", {"name": name, "arguments": arguments}, rpc_id=2)
    content = result.get("content") or []
    text = ""
    for part in content:
        if isinstance(part, dict) and part.get("type") == "text":
            text = part.get("text") or ""
            break
    if result.get("isError"):
        raise ClassroomError(f"telerouter: {text[:400] or name + ' failed'}", "tool_error")
    if text:
        try:
            parsed = json.loads(text)
        except ValueError:
            return {"text": text}
        return parsed if isinstance(parsed, dict) else {"items": parsed}
    return result if isinstance(result, dict) else {}


def overview(cfg: dict, days: int = 14, past_days: int = 7, include_done: bool = False) -> dict:
    arguments = {
        "days": max(1, min(int(days or 14), 120)),
        "past_days": max(0, min(int(past_days or 0), 60)),
        "include_done": bool(include_done),
    }
    data = _tool(cfg, "classroom_upcoming", arguments)
    return {
        "account": data.get("account") or "",
        "note": data.get("note") or "",
        "pages": [p for p in (data.get("pages") or []) if isinstance(p, dict)],
    }


def _numeric_id(value: str) -> str:
    """Classroom ids are decimal on the API and base64url of that decimal in URLs."""
    text = str(value or "").strip()
    if not text:
        return ""
    if text.isdigit():
        return text
    try:
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)).decode()
    except (ValueError, UnicodeDecodeError):
        return text
    return raw if raw.isdigit() else text


def turned_in(cfg: dict) -> set[tuple[str, str]]:
    """Every (course, coursework) pair Classroom reports as turned in, as decimal ids."""
    data = _tool(cfg, "classroom_assignments", {"state": "turned_in"})
    pairs = set()
    for item in data.get("assignments") or []:
        if not isinstance(item, dict):
            continue
        course = _numeric_id(item.get("course_id") or "")
        work = _numeric_id(item.get("assignment_id") or "")
        if course and work:
            pairs.add((course, work))
    return pairs


def course_id_in(value: str) -> str:
    """The decimal form of a stored course or coursework id, for matching [turned_in]."""
    return _numeric_id(value)


def courses(cfg: dict) -> list[dict]:
    data = _tool(cfg, "classroom_list_courses", {})
    return [c for c in (data.get("courses") or []) if isinstance(c, dict)]


def _upload_url(cfg: dict) -> str:
    """The upload URL on the reachable telerouter host (its command says loopback)."""
    base = urlparse(str(cfg.get("telerouter_url") or "").strip())
    if not base.hostname:
        raise ClassroomError("No telerouter URL configured — add one in Settings.", "not_configured")
    scheme = base.scheme or "https"
    port = f":{base.port}" if base.port else ""
    return f"{scheme}://{base.hostname}{port}/v1/classroom/uploads"


def upload_draft(cfg: dict, course: str, coursework_id: str, filename: str, data: bytes) -> dict:
    """Put a file on an assignment's 'Your work' as a draft (never turned in)."""
    if not course or not coursework_id:
        raise ClassroomError("This homework has no Classroom course id — find it again.", "not_found")
    prepared = _tool(cfg, "classroom_prepare_upload", {"filename": filename})
    upload_id = str(prepared.get("upload_id") or "")
    code = re.search(r"X-Upload-Code:\s*([^\s']+)", str(prepared.get("command") or ""))
    if not upload_id or not code:
        raise ClassroomError("telerouter did not return an upload slot.", "bad_response")

    url = _upload_url(cfg)
    headers = {"X-Upload-Code": code.group(1), "Content-Type": "application/pdf"}
    try:
        response = httpx.post(url, content=data, headers=headers, timeout=UPLOAD_TIMEOUT,
                              verify=_verify(cfg))
    except httpx.HTTPError as exc:
        raise ClassroomError(f"Could not send the file to telerouter: {exc}", "network") from exc
    if response.status_code >= 400:
        raise ClassroomError(f"telerouter refused the upload ({response.status_code}): "
                             f"{response.text[:200]}", "upload_failed")

    result = _tool(cfg, "classroom_attach_draft", {
        "course": course, "coursework_id": coursework_id, "upload_id": upload_id,
    })
    return result if isinstance(result, dict) else {"ok": True}
