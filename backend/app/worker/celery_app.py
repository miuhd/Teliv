# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import asyncio
import threading
from datetime import datetime, timezone
from time import monotonic

from celery import Celery, chain, chord, group

from app.core.config import settings

celery_app = Celery(
    "teliv",
    broker=settings.redis_url,
    backend=settings.redis_url,
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry=False,
    broker_connection_retry_on_startup=False,
    broker_connection_max_retries=0,
    broker_transport_options={
        "socket_connect_timeout": 0.3,
        "retry_on_timeout": False,
        "max_retries": 0,
    },
    redis_socket_connect_timeout=0.3,
    beat_schedule={
        "teliv-dispatch-due-schedules": {
            "task": "teliv.dispatch_due_schedules",
            "schedule": 60.0,
        }
    },
)


@celery_app.task(name="teliv.execute_test_run")
def execute_test_run_task(run_id: str) -> dict[str, str]:
    """Execute a reconciliation or Data Quality TestRun in an isolated Celery worker process."""
    from app.services.run_executor import execute_test_run_by_id

    asyncio.run(execute_test_run_by_id(run_id))
    return {"run_id": run_id, "status": "completed"}


@celery_app.task(name="teliv.finalize_suite_run")
def finalize_suite_run_task(_results, suite_run_id: str) -> dict[str, str]:
    """Aggregate child TestRun statuses into the parent SuiteRun and send notifications."""
    from app.db.session import AsyncSessionLocal
    from app.worker.suite_executor import finalize_suite_run_with_factory

    asyncio.run(finalize_suite_run_with_factory(suite_run_id, AsyncSessionLocal))
    return {"suite_run_id": suite_run_id, "status": "finalized"}


@celery_app.task(name="teliv.execute_suite_sequential")
def execute_suite_sequential_task(suite_run_id: str) -> dict[str, str]:
    """Execute a sequential SuiteRun respecting sort_order and stop_on_failure."""
    from app.worker.suite_executor import execute_suite_run_sequential_only

    asyncio.run(execute_suite_run_sequential_only(suite_run_id))
    return {"suite_run_id": suite_run_id, "status": "completed"}


@celery_app.task(name="teliv.dispatch_due_schedules")
def dispatch_due_schedules_task() -> dict[str, int]:
    """Periodic Celery Beat task (every 60s) firing due TestCase & TestSuite schedules."""
    from app.db.session import AsyncSessionLocal
    from app.worker.scheduler import dispatch_due_schedules

    async def _run() -> int:
        async with AsyncSessionLocal() as db:
            return await dispatch_due_schedules(
                db,
                now=datetime.now(timezone.utc),
                execute_inline=False,
                session_factory=AsyncSessionLocal,
            )

    count = asyncio.run(_run())
    return {"triggered": count}


def dispatch_suite_celery_workflow(
    *,
    suite_run_id: str,
    run_ids: list[str],
    execution_mode: str,
    stop_on_failure: bool,
) -> None:
    """Dispatch a SuiteRun onto Celery workers using group/chord (Parallel) or chain/sequential runner."""
    if not run_ids:
        finalize_suite_run_task.delay([], suite_run_id)
        return
    if execution_mode == "PARALLEL":
        chord(group(execute_test_run_task.si(rid) for rid in run_ids))(
            finalize_suite_run_task.s(suite_run_id)
        )
    elif stop_on_failure:
        execute_suite_sequential_task.delay(suite_run_id)
    else:
        chain(
            *(execute_test_run_task.si(rid) for rid in run_ids),
            finalize_suite_run_task.si([], suite_run_id),
        ).apply_async()


_WORKER_CACHE_TTL_SEC = 30.0
_WORKER_CACHE_LOCK = threading.Lock()
_WORKER_CACHE: dict[str, float | bool] = {"checked_at": 0.0, "available": False}


def reset_celery_worker_cache() -> None:
    """Clear the cached Celery worker availability state."""
    with _WORKER_CACHE_LOCK:
        _WORKER_CACHE["checked_at"] = 0.0
        _WORKER_CACHE["available"] = False


def has_active_celery_worker() -> bool:
    """Return True if USE_CELERY is enabled and at least one Celery worker responds (30s TTL cache)."""
    if settings.app_env == "test" or not settings.use_celery:
        return False

    now = monotonic()
    with _WORKER_CACHE_LOCK:
        checked_at = float(_WORKER_CACHE["checked_at"])
        if checked_at > 0.0 and (now - checked_at) < _WORKER_CACHE_TTL_SEC:
            return bool(_WORKER_CACHE["available"])

    available = False
    try:
        inspect = celery_app.control.inspect(timeout=0.3)
        ping = inspect.ping()
        available = bool(ping)
    except Exception:
        available = False

    with _WORKER_CACHE_LOCK:
        _WORKER_CACHE["checked_at"] = monotonic()
        _WORKER_CACHE["available"] = available
    return available
