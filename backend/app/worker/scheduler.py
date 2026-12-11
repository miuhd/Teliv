# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.models.schedule import Schedule
from app.models.test_case import TestCase
from app.models.test_run import TestRun
from app.models.test_suite import SuiteRun, TestSuite
from app.services.audit import record_audit_event
from app.services.run_executor import execute_test_run_with_factory, sqlite_write_guard
from app.worker.celery_app import (
    dispatch_suite_celery_workflow,
    execute_test_run_task,
    has_active_celery_worker,
)
from app.worker.suite_executor import execute_suite_run_with_factory, prepare_suite_run_children


def parse_run_time(run_time: str) -> tuple[int, int]:
    parts = (run_time or "").strip().split(":")
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
        raise ValueError("run_time must be in HH:MM 24-hour format")
    hour, minute = int(parts[0]), int(parts[1])
    if hour < 0 or hour > 23 or minute < 0 or minute > 59:
        raise ValueError("run_time hour must be 00-23 and minute 00-59")
    return hour, minute


def compute_next_run_at(
    frequency: str,
    run_time: str,
    day_of_week: int | None,
    tz_name: str,
    from_dt: datetime | None = None,
) -> datetime:
    """Compute the next UTC trigger datetime cleanly across DST/timezones."""
    try:
        tz = ZoneInfo(tz_name or "UTC")
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unknown timezone: {tz_name}") from exc

    hour, minute = parse_run_time(run_time)
    freq = (frequency or "").upper()
    if freq not in ("ONCE", "DAILY", "WEEKLY"):
        raise ValueError("frequency must be ONCE, DAILY, or WEEKLY")
    if freq == "WEEKLY" and (day_of_week is None or day_of_week < 0 or day_of_week > 6):
        raise ValueError("day_of_week (0=Mon .. 6=Sun) is required for WEEKLY frequency")

    ref_utc = (from_dt or datetime.now(timezone.utc)).astimezone(timezone.utc)
    local_now = ref_utc.astimezone(tz)
    base_local = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)

    if freq in ("ONCE", "DAILY"):
        candidate = base_local
        if candidate <= local_now:
            candidate = candidate + timedelta(days=1)
        return candidate.astimezone(timezone.utc)

    # WEEKLY
    assert day_of_week is not None
    delta_days = (day_of_week - local_now.weekday()) % 7
    candidate = base_local + timedelta(days=delta_days)
    if candidate <= local_now:
        candidate = candidate + timedelta(days=7)
    return candidate.astimezone(timezone.utc)


async def dispatch_due_schedules(
    db: AsyncSession,
    *,
    now: datetime | None = None,
    execute_inline: bool = False,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> int:
    """Trigger all active schedules whose next_run_at <= now and advance or retire them."""
    current_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    due = list(
        (
            await db.scalars(
                select(Schedule)
                .where(
                    Schedule.is_active.is_(True),
                    Schedule.next_run_at.is_not(None),
                    Schedule.next_run_at <= current_now,
                )
                .order_by(Schedule.next_run_at.asc())
            )
        ).all()
    )
    if not due:
        return 0

    if session_factory is None:
        bind = db.get_bind()
        session_factory = (
            async_sessionmaker(AsyncEngine(bind), expire_on_commit=False, class_=AsyncSession)
            if bind is not None
            else None
        )

    use_celery = (not execute_inline) and has_active_celery_worker()
    triggered = 0
    inline_tasks: list[tuple[str, str, list[str]]] = []

    for sched in due:
        extra_emails = list(sched.notification_emails_json or [])
        if sched.target_type == "TEST_CASE":
            tc = await db.get(TestCase, sched.target_id)
            if not tc:
                continue
            run = TestRun(
                project_id=sched.project_id,
                test_case_id=tc.id,
                status="QUEUED",
                progress_pct=0,
                current_stage="Triggered by Schedule",
                executed_by=sched.created_by,
            )
            db.add(run)
            await db.flush()
            if use_celery:
                execute_test_run_task.delay(str(run.id))
            else:
                inline_tasks.append(("TEST_CASE", str(run.id), extra_emails))
            res_id = str(run.id)
        else:
            suite = await db.scalar(
                select(TestSuite).options(selectinload(TestSuite.items)).where(TestSuite.id == sched.target_id)
            )
            if not suite:
                continue
            suite_run = SuiteRun(
                project_id=sched.project_id,
                suite_id=suite.id,
                execution_mode=suite.execution_mode,
                status="QUEUED",
                total_tests=len(suite.items),
                executed_by=sched.created_by,
            )
            db.add(suite_run)
            await db.flush()
            children = prepare_suite_run_children(suite=suite, suite_run=suite_run, executed_by=sched.created_by)
            for child in children:
                db.add(child)
            await db.flush()
            if use_celery:
                dispatch_suite_celery_workflow(
                    suite_run_id=str(suite_run.id),
                    run_ids=[str(c.id) for c in children],
                    execution_mode=suite.execution_mode,
                    stop_on_failure=bool(suite.stop_on_failure),
                )
            else:
                inline_tasks.append(("TEST_SUITE", str(suite_run.id), extra_emails))
            res_id = str(suite_run.id)

        sched.last_run_at = current_now
        if sched.frequency == "ONCE":
            sched.is_active = False
            sched.next_run_at = None
        else:
            sched.next_run_at = compute_next_run_at(
                sched.frequency,
                sched.run_time,
                sched.day_of_week,
                sched.timezone,
                from_dt=current_now,
            )

        await record_audit_event(
            db,
            action="schedule.triggered",
            resource_type="schedule",
            resource_id=str(sched.id),
            project_id=sched.project_id,
            details={"target_type": sched.target_type, "run_id": res_id, "frequency": sched.frequency},
        )
        triggered += 1

    async with sqlite_write_guard(db):
        await db.commit()

    if not use_celery:
        for kind, rid, emails in inline_tasks:
            if kind == "TEST_CASE":
                await execute_test_run_with_factory(rid, session_factory)
            else:
                await execute_suite_run_with_factory(rid, session_factory, extra_emails=emails)

    return triggered
