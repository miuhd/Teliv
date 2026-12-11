# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import threading
from typing import Any

from app.core.config import settings


class RunCancelledError(Exception):
    """Raised when an execution is cancelled gracefully by the user."""


_LOCK = threading.Lock()
_RUN_REGISTRY: dict[str, dict[str, Any]] = {}


def _get_or_create_entry_locked(run_id: str) -> dict[str, Any]:
    entry = _RUN_REGISTRY.get(run_id)
    if entry is None:
        entry = {
            "cancel_event": threading.Event(),
            "duckdb_conn": None,
            "celery_task_id": None,
        }
        _RUN_REGISTRY[run_id] = entry
    return entry


def register_run(run_id: str, celery_task_id: str | None = None) -> None:
    """Register a run entry cleanly without clearing any pre-existing cancel signal."""
    with _LOCK:
        entry = _get_or_create_entry_locked(run_id)
        if celery_task_id:
            entry["celery_task_id"] = celery_task_id


def register_duckdb_conn(run_id: str | None, con: Any) -> None:
    """Bind an active DuckDB connection so request_cancel can interrupt running SQL immediately."""
    if not run_id:
        return
    with _LOCK:
        entry = _get_or_create_entry_locked(run_id)
        entry["duckdb_conn"] = con
        already_cancelled = entry["cancel_event"].is_set()
    if already_cancelled or _redis_is_cancelled(run_id):
        try:
            con.interrupt()
        except Exception:
            pass


def unregister_duckdb_conn(run_id: str | None) -> None:
    """Detach DuckDB connection before closing."""
    if not run_id:
        return
    with _LOCK:
        entry = _RUN_REGISTRY.get(run_id)
        if entry is not None:
            entry["duckdb_conn"] = None


def _redis_set_cancel(run_id: str) -> None:
    if not settings.use_celery or settings.app_env == "test" or not settings.redis_url:
        return
    try:
        import redis

        client = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=0.3, socket_timeout=0.3)
        client.setex(f"teliv:cancel:{run_id}", 3600, "1")
        client.close()
    except Exception:
        pass


def _redis_is_cancelled(run_id: str) -> bool:
    if not settings.use_celery or settings.app_env == "test" or not settings.redis_url:
        return False
    try:
        import redis

        client = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=0.3, socket_timeout=0.3)
        exists = bool(client.exists(f"teliv:cancel:{run_id}"))
        client.close()
        return exists
    except Exception:
        return False


def _redis_clear_cancel(run_id: str) -> None:
    if not settings.use_celery or settings.app_env == "test" or not settings.redis_url:
        return
    try:
        import redis

        client = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=0.3, socket_timeout=0.3)
        client.delete(f"teliv:cancel:{run_id}")
        client.close()
    except Exception:
        pass


def is_cancelled(run_id: str | None) -> bool:
    """Return True if a cancellation has been requested for run_id."""
    if not run_id:
        return False
    with _LOCK:
        entry = _RUN_REGISTRY.get(run_id)
        if entry is not None and entry["cancel_event"].is_set():
            return True
    return _redis_is_cancelled(run_id)


def check_not_cancelled(run_id: str | None) -> None:
    """Raise RunCancelledError if execution was cancelled."""
    if is_cancelled(run_id):
        raise RunCancelledError("Cancelled by user")


def request_cancel(run_id: str) -> None:
    """Signal cancellation, interrupt any active DuckDB session, and revoke Celery task if present."""
    with _LOCK:
        entry = _get_or_create_entry_locked(run_id)
        entry["cancel_event"].set()
        con = entry.get("duckdb_conn")
        task_id = entry.get("celery_task_id")

    _redis_set_cancel(run_id)

    if con is not None:
        try:
            con.interrupt()
        except Exception:
            pass

    if task_id and settings.app_env != "test":
        try:
            from app.worker.celery_app import celery_app

            celery_app.control.revoke(task_id, terminate=True)
        except Exception:
            pass


def clear_run(run_id: str | None) -> None:
    """Clean up cancellation state once the run executor reaches terminal state."""
    if not run_id:
        return
    with _LOCK:
        _RUN_REGISTRY.pop(run_id, None)
    _redis_clear_cancel(run_id)
