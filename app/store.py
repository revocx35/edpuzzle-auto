"""SQLite store: jobs, job events, and key/value config.

One connection, guarded by a lock: the worker thread and the API threads share
this process, and SQLite handles concurrent readers but not concurrent writers.
"""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
import threading
import time
import uuid
from typing import Any, Optional

DEFAULT_CONFIG = {
    # LLM used by the bundled browser extension.
    "llm_provider": "openai",
    "llm_base_url": "https://api.openai.com/v1",
    "llm_model": "gpt-4o-mini",
    "llm_api_key": "",
    "max_tokens": 700,
    # Job limits.
    "max_minutes": 45,
    "start_delay_ms": 1500,
    # Bearer token for agents hitting /mcp and /agent/*.
    "api_token": "",
    # Hash of the settings last pushed into the extension.
    "applied_hash": "",
}

TERMINAL_STATES = ("succeeded", "failed", "cancelled")


class Store:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.RLock()
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._migrate()
        self._ensure_token()

    # ------------------------------------------------------------------ schema
    def _migrate(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    url TEXT NOT NULL,
                    label TEXT NOT NULL DEFAULT '',
                    state TEXT NOT NULL,
                    message TEXT NOT NULL DEFAULT '',
                    progress TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT 'ui',
                    screenshot TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    started_at REAL,
                    finished_at REAL
                );
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL,
                    at REAL NOT NULL,
                    level TEXT NOT NULL DEFAULT 'info',
                    message TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS config (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS events_job ON events(job_id, id);
                CREATE INDEX IF NOT EXISTS jobs_created ON jobs(created_at DESC);
                """
            )
            for key, value in DEFAULT_CONFIG.items():
                self._conn.execute(
                    "INSERT OR IGNORE INTO config(key, value) VALUES (?, ?)",
                    (key, json.dumps(value)),
                )

    def _ensure_token(self) -> None:
        if os.environ.get("API_TOKEN"):
            return
        if not self.get("api_token"):
            self.set("api_token", secrets.token_urlsafe(32))

    # ------------------------------------------------------------------ config
    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._conn.execute("SELECT value FROM config WHERE key=?", (key,)).fetchone()
        if row is None:
            return DEFAULT_CONFIG.get(key, default)
        try:
            return json.loads(row["value"])
        except (TypeError, ValueError):
            return row["value"]

    def set(self, key: str, value: Any) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO config(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, json.dumps(value)),
            )

    def config(self) -> dict:
        out = dict(DEFAULT_CONFIG)
        with self._lock:
            rows = self._conn.execute("SELECT key, value FROM config").fetchall()
        for row in rows:
            try:
                out[row["key"]] = json.loads(row["value"])
            except (TypeError, ValueError):
                out[row["key"]] = row["value"]
        return out

    def token(self) -> str:
        return os.environ.get("API_TOKEN") or str(self.get("api_token") or "")

    # -------------------------------------------------------------------- jobs
    def create_job(self, url: str, label: str = "", source: str = "ui") -> dict:
        job_id = uuid.uuid4().hex[:12]
        now = time.time()
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO jobs(id, url, label, state, source, created_at) "
                "VALUES (?, ?, ?, 'queued', ?, ?)",
                (job_id, url, label, source, now),
            )
        return self.job(job_id)

    def job(self, job_id: str) -> Optional[dict]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return dict(row) if row else None

    def jobs(self, limit: int = 50) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (max(1, limit),)
            ).fetchall()
        return [dict(r) for r in rows]

    def update_job(self, job_id: str, **fields: Any) -> None:
        if not fields:
            return
        allowed = {
            "state", "message", "progress", "started_at", "finished_at", "screenshot", "label",
        }
        patch = {k: v for k, v in fields.items() if k in allowed}
        if not patch:
            return
        cols = ", ".join(f"{k}=?" for k in patch)
        with self._lock, self._conn:
            self._conn.execute(f"UPDATE jobs SET {cols} WHERE id=?", (*patch.values(), job_id))

    def next_queued(self) -> Optional[dict]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM jobs WHERE state='queued' ORDER BY created_at LIMIT 1"
            ).fetchone()
        return dict(row) if row else None

    def requeue_running(self) -> int:
        """Called at boot: a container restart leaves jobs 'running' forever."""
        with self._lock, self._conn:
            cur = self._conn.execute(
                "UPDATE jobs SET state='failed', message='interrupted by a restart', "
                "finished_at=? WHERE state IN ('running','starting')",
                (time.time(),),
            )
            return cur.rowcount or 0

    def cancel(self, job_id: str) -> bool:
        job = self.job(job_id)
        if not job or job["state"] in TERMINAL_STATES:
            return False
        self.update_job(job_id, state="cancelled", finished_at=time.time(), message="cancelled")
        self.event(job_id, "cancelled by request", level="warn")
        return True

    # ------------------------------------------------------------------ events
    def event(self, job_id: str, message: str, level: str = "info") -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO events(job_id, at, level, message) VALUES (?, ?, ?, ?)",
                (job_id, time.time(), level, message),
            )

    def events(self, job_id: str, limit: int = 200) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM events WHERE job_id=? ORDER BY id DESC LIMIT ?",
                (job_id, max(1, limit)),
            ).fetchall()
        return [dict(r) for r in rows][::-1]
