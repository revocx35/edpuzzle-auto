"""Provider transport: OpenAI-compatible /chat/completions and Anthropic /v1/messages.

The key is read from the app's own config (SQLite) and only ever used here —
it is never written into the page, the logs or a job record.
"""
from __future__ import annotations

import json
import re
from typing import Optional

import httpx

TIMEOUT = httpx.Timeout(120.0, connect=15.0)


class LlmError(RuntimeError):
    def __init__(self, message: str, code: str = "llm_error"):
        super().__init__(message)
        self.code = code


def chat_completions_url(base_url: str) -> str:
    u = (base_url or "").strip().rstrip("/")
    if not u:
        u = "https://api.openai.com/v1"
    if u.endswith("/chat/completions"):
        return u
    if not re.search(r"/v\d+[a-z]*$", u, re.IGNORECASE):
        u += "/v1"
    return u + "/chat/completions"


def anthropic_messages_url(base_url: str) -> str:
    u = (base_url or "").strip().rstrip("/")
    if not u:
        u = "https://api.anthropic.com"
    if u.endswith("/v1/messages"):
        return u
    if u.endswith("/v1"):
        return u + "/messages"
    return u + "/v1/messages"


def _error_text(response: httpx.Response) -> str:
    try:
        body = response.json()
    except Exception:
        return (response.text or "")[:300]
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])[:300]
        if isinstance(err, str):
            return err[:300]
        if body.get("message"):
            return str(body["message"])[:300]
    return str(body)[:300]


def _map_error(status: int, text: str) -> LlmError:
    if status in (401, 403):
        return LlmError(f"API key rejected ({status}): {text}", "auth")
    if status == 429:
        return LlmError("Rate limited by the model provider (429). Try again in a moment.", "rate_limit")
    if status == 404:
        return LlmError(f"Endpoint not found (404) — check the base URL and model: {text}", "not_found")
    if status >= 500:
        return LlmError(f"Provider error {status}: {text}", "provider")
    return LlmError(f"Provider rejected the request ({status}): {text}", "bad_request")


class LLM:
    def __init__(self, base_url: str, model: str, api_key: str,
                 provider: str = "openai", max_tokens: int = 700, temperature: float = 0.2):
        self.base_url = (base_url or "").strip()
        self.model = (model or "").strip()
        self.api_key = (api_key or "").strip()
        self.provider = "anthropic" if (provider or "").lower() == "anthropic" else "openai"
        self.max_tokens = int(max_tokens or 700)
        self.temperature = float(temperature if temperature is not None else 0.2)

    def configured(self) -> bool:
        return bool(self.api_key and self.model)

    # ------------------------------------------------------------------ public
    def complete(self, system: str, user: str) -> str:
        if not self.api_key:
            raise LlmError("No API key configured. Open Settings and add one.", "not_configured")
        if not self.model:
            raise LlmError("No model configured. Open Settings and add one.", "not_configured")
        if self.provider == "anthropic":
            return self._anthropic(system, user)
        return self._openai(system, user)

    def test(self) -> str:
        system = "You are a connection test. Answer with the single word: ready"
        return self.complete(system, "Reply with: ready").strip()[:120]

    # ----------------------------------------------------------------- private
    def _openai(self, system: str, user: str) -> str:
        url = chat_completions_url(self.base_url)
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        try:
            response = httpx.post(url, json=payload, headers=headers, timeout=TIMEOUT)
            if response.status_code == 400:
                detail = _error_text(response).lower()
                if "max_tokens" in detail:
                    payload.pop("max_tokens", None)
                    payload["max_completion_tokens"] = self.max_tokens
                if "temperature" in detail:
                    payload.pop("temperature", None)
                response = httpx.post(url, json=payload, headers=headers, timeout=TIMEOUT)
        except httpx.HTTPError as exc:
            raise LlmError(f"Could not reach {url}: {exc}", "network") from exc

        if response.status_code >= 400:
            raise _map_error(response.status_code, _error_text(response))

        body = response.json()
        try:
            choices = body["choices"]
            message = choices[0].get("message") or {}
            content = message.get("content")
            if isinstance(content, list):
                content = " ".join(
                    part.get("text", "") for part in content if isinstance(part, dict)
                )
            if not content:
                raise KeyError("content")
            return str(content)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise LlmError(f"Unexpected response shape: {json.dumps(body)[:300]}", "bad_response") from exc

    def _anthropic(self, system: str, user: str) -> str:
        url = anthropic_messages_url(self.base_url)
        payload = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "anthropic-dangerous-direct-browser-access": "true",
            "Content-Type": "application/json",
        }
        try:
            response = httpx.post(url, json=payload, headers=headers, timeout=TIMEOUT)
            if response.status_code == 400 and "temperature" in _error_text(response).lower():
                payload.pop("temperature", None)
                response = httpx.post(url, json=payload, headers=headers, timeout=TIMEOUT)
        except httpx.HTTPError as exc:
            raise LlmError(f"Could not reach {url}: {exc}", "network") from exc

        if response.status_code >= 400:
            raise _map_error(response.status_code, _error_text(response))

        body = response.json()
        try:
            blocks = body.get("content") or []
            text = " ".join(b.get("text", "") for b in blocks if isinstance(b, dict))
            if not text:
                raise KeyError("content")
            return text
        except (AttributeError, KeyError, TypeError) as exc:
            raise LlmError(f"Unexpected response shape: {json.dumps(body)[:300]}", "bad_response") from exc


def from_config(cfg: dict) -> LLM:
    return LLM(
        base_url=cfg.get("llm_base_url", ""),
        model=cfg.get("llm_model", ""),
        api_key=cfg.get("llm_api_key", ""),
        provider=cfg.get("llm_provider", "openai"),
        max_tokens=cfg.get("max_tokens", 700),
    )


def mask(secret: str) -> str:
    if not secret:
        return ""
    if len(secret) <= 8:
        return "•" * len(secret)
    return f"{secret[:4]}…{secret[-4:]}"


def host_of(url: str) -> Optional[str]:
    try:
        from urllib.parse import urlparse

        return urlparse(url).hostname
    except Exception:
        return None
