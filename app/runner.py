"""Job queue and the single browser worker.

One Firefox, one job at a time: the live view is shared, and a second job would
fight over the same tab. Jobs run in strict FIFO order.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Optional

from . import llm as llm_mod
from . import quiz as quiz_mod
from .driver import Driver
from .solver import Cancelled, JobError, Limits, Solver

log = logging.getLogger("ea.runner")

SHOT_DIR = os.environ.get("SHOT_DIR", "/data/shots")


class Runner:
    def __init__(self, store):
        self.store = store
        self._queue_lock = threading.Lock()
        self._driver_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.current_job_id: Optional[str] = None
        self.current_message = ""

    # ------------------------------------------------------------------ boot
    def start(self) -> None:
        dropped = self.store.requeue_running()
        if dropped:
            log.info("marked %s interrupted job(s) as failed", dropped)
        os.makedirs(SHOT_DIR, exist_ok=True)
        self._thread = threading.Thread(target=self._loop, name="ea-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    # ------------------------------------------------------------------- api
    def enqueue(self, url: str, label: str = "", source: str = "ui") -> dict:
        job = self.store.create_job(url=url, label=label, source=source)
        self.store.event(job["id"], "queued", level="info")
        return job

    def cancel(self, job_id: str) -> bool:
        return self.store.cancel(job_id)

    @property
    def busy(self) -> bool:
        return self.current_job_id is not None

    # -------------------------------------------------------------- live view
    def driver_session(self):
        """Context manager giving exclusive use of Firefox (API calls only)."""
        return _DriverSession(self._driver_lock)

    # ---------------------------------------------------------------- worker
    def _loop(self) -> None:
        while not self._stop.is_set():
            job = self.store.next_queued()
            if not job:
                time.sleep(1.0)
                continue
            try:
                self._run(job)
            except Exception as exc:  # noqa: BLE001 - the worker must never die
                log.exception("job %s crashed", job.get("id"))
                self.store.update_job(job["id"], state="failed", message=f"internal error: {exc}",
                                      finished_at=time.time())
            finally:
                self.current_job_id = None
                self.current_message = ""

    def _event(self, job_id: str, message: str, level: str, data: dict) -> None:
        self.current_message = message
        self.store.event(job_id, message, level=level)
        progress = ""
        if data:
            answered = data.get("answered")
            submitted = data.get("submitted")
            if answered is not None:
                progress = f"{answered} answered · {submitted or 0} submitted"
        self.store.update_job(job_id, message=message, progress=progress)

    def _run(self, job: dict) -> None:
        job_id = job["id"]
        self.current_job_id = job_id
        cfg = self.store.config()

        self.store.update_job(job_id, state="starting", started_at=time.time(),
                              message="connecting to Firefox")
        self.store.event(job_id, "Starting the browser session.", level="info")

        def should_stop() -> bool:
            current = self.store.job(job_id) or {}
            return current.get("state") == "cancelled"

        def on_event(message: str, level: str = "info", data: Optional[dict] = None) -> None:
            self._event(job_id, message, level, data or {})

        driver = Driver(port=int(os.environ.get("MARIONETTE_PORT", "2828")))
        try:
            driver.connect(attempts=20, delay=1.0)
            self.store.update_job(job_id, state="running", message="opening the assignment")

            limits = Limits(
                max_seconds=max(300, int(cfg.get("max_minutes", 45)) * 60),
            )
            solver = Solver(
                page=driver,
                llm=llm_mod.from_config(cfg),
                on_event=on_event,
                should_stop=should_stop,
                limits=limits,
                debug_path=os.path.join(SHOT_DIR, f"{job_id}-card.html"),
            )

            shot = os.path.join(SHOT_DIR, f"{job_id}.png")
            # The rehearsal page has no Edpuzzle API behind it.
            fetch = None if job.get("source") == "selftest" else quiz_mod.fetch
            result = solver.run(job["url"], fetch_quiz=fetch)
            driver.screenshot(shot)
            self.store.update_job(
                job_id,
                state="succeeded",
                message=result.get("message", "done"),
                progress=f"{result.get('answered', 0)} answered · "
                         f"{result.get('submitted', 0)} submitted",
                finished_at=time.time(),
                screenshot=os.path.basename(shot),
            )
            self.store.event(job_id, "Job finished.", level="ok")

        except Cancelled:
            self.store.update_job(job_id, state="cancelled", message="cancelled",
                                  finished_at=time.time())
        except JobError as exc:
            level = "warn" if exc.code in ("login_required",) else "error"
            self.store.update_job(job_id, state="failed", message=str(exc),
                                  finished_at=time.time())
            self.store.event(job_id, str(exc), level=level)
        except Exception as exc:  # noqa: BLE001
            log.exception("job %s failed", job_id)
            self.store.update_job(job_id, state="failed",
                                  message=f"unexpected error: {exc}", finished_at=time.time())
            self.store.event(job_id, f"unexpected error: {exc}", level="error")
        finally:
            try:
                driver.close()
            except Exception:  # noqa: BLE001
                pass


class _DriverSession:
    """Exclusive, short-lived Firefox access for the UI (live view, login)."""

    def __init__(self, lock: threading.Lock):
        self._lock = lock
        self.driver: Optional[Driver] = None

    def __enter__(self) -> Driver:
        if not self._lock.acquire(timeout=5):
            raise RuntimeError("browser is busy with a job")
        self.driver = Driver(port=int(os.environ.get("MARIONETTE_PORT", "2828")))
        self.driver.connect(attempts=10, delay=0.5)
        return self.driver

    def __exit__(self, *exc) -> None:
        try:
            if self.driver:
                self.driver.close()
        finally:
            self._lock.release()
