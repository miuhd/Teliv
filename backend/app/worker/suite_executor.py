# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import asyncio
import uuid
from datetime import datetime, timezone
from time import perf_counter
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.core.formatters import format_duration_ms
from app.core.mailer import resolve_project_smtp_config, send_run_notification_email
from app.models.test_case import TestCase
from app.models.test_run import TestRun
from app.models.test_suite import SuiteRun, TestSuite
from app.services.audit import record_audit_event
from app.services.progress_hub import progress_hub
from app.services.run_executor import execute_test_run_with_factory, sqlite_write_guard
from app.worker.cancellation import clear_run, is_cancelled, request_cancel


def suite_progress_channel(suite_run_id: str) -> str:
    return f"suite:{suite_run_id}"


async def _publish_suite_snapshot(db: AsyncSession, suite_run: SuiteRun, ordered_runs: list[tuple[TestRun, str]]) -> None:
    passed = sum(1 for r, _ in ordered_runs if r.status == "PASS")
    failed = sum(1 for r, _ in ordered_runs if r.status in ("FAIL", "ERROR"))
    skipped = sum(1 for r, _ in ordered_runs if r.status == "SKIPPED")
    progress_hub.publish_sync(
        suite_progress_channel(str(suite_run.id)),
        {
            "suite_run_id": str(suite_run.id),
            "status": suite_run.status,
            "execution_mode": suite_run.execution_mode,
            "total_tests": len(ordered_runs),
            "passed_tests": passed,
            "failed_tests": failed,
            "skipped_tests": skipped,
            "completed_tests": passed + failed + skipped,
            "items": [
                {
                    "test_run_id": str(r.id),
                    "test_case_id": str(r.test_case_id),
                    "test_case_name": name,
                    "status": r.status,
                    "progress_pct": r.progress_pct,
                    "match_accuracy_pct": r.match_accuracy_pct,
                }
                for r, name in ordered_runs
            ],
        },
    )


async def finalize_suite_run_with_factory(
    suite_run_id_str: str,
    session_factory: async_sessionmaker[AsyncSession],
    *,
    started_monotonic: float | None = None,
    extra_emails: list[str] | None = None,
) -> SuiteRun | None:
    """Aggregate child TestRun results into SuiteRun status/counts and send suite email alert."""
    suite_run_uuid = uuid.UUID(suite_run_id_str)
    async with session_factory() as db:
        suite_run = await db.get(SuiteRun, suite_run_uuid)
        if not suite_run:
            return None
        suite = await db.scalar(
            select(TestSuite).options(selectinload(TestSuite.items)).where(TestSuite.id == suite_run.suite_id)
        )
        child_runs = list(
            (await db.scalars(select(TestRun).where(TestRun.suite_run_id == suite_run_uuid))).all()
        )
        item_order = {it.test_case_id: it.sort_order for it in (suite.items if suite else [])}
        child_runs.sort(key=lambda r: (item_order.get(r.test_case_id, 999999), r.created_at))

        passed = sum(1 for r in child_runs if r.status == "PASS")
        failed = sum(1 for r in child_runs if r.status in ("FAIL", "ERROR"))
        skipped = sum(1 for r in child_runs if r.status == "SKIPPED")
        was_cancelled = is_cancelled(suite_run_id_str) or suite_run.status == "CANCELLED" or any(
            r.status == "CANCELLED" for r in child_runs
        )
        has_error = any(r.status == "ERROR" for r in child_runs)
        has_fail = any(r.status == "FAIL" for r in child_runs)

        final_status = "CANCELLED" if was_cancelled else ("ERROR" if has_error else ("FAIL" if has_fail else "PASS"))
        completed = datetime.now(timezone.utc)
        duration_ms = (
            int((perf_counter() - started_monotonic) * 1000)
            if started_monotonic is not None
            else (
                int((completed - suite_run.started_at).total_seconds() * 1000)
                if suite_run.started_at
                else 0
            )
        )

        async with sqlite_write_guard(db):
            suite_run.status = final_status
            suite_run.total_tests = len(child_runs)
            suite_run.passed_tests = passed
            suite_run.failed_tests = failed
            suite_run.skipped_tests = skipped
            suite_run.completed_at = completed
            suite_run.duration_ms = max(duration_ms, 0)
            await db.commit()

        tc_map: dict[uuid.UUID, str] = {}
        if child_runs:
            tcs = (await db.scalars(select(TestCase).where(TestCase.id.in_([r.test_case_id for r in child_runs])))).all()
            tc_map = {t.id: t.name for t in tcs}

        await _publish_suite_snapshot(db, suite_run, [(r, tc_map.get(r.test_case_id, "Test")) for r in child_runs])

        recipients = list(dict.fromkeys([*(suite.notification_emails_json if suite else []), *(extra_emails or [])]))
        if suite and recipients and final_status != "CANCELLED":
            try:
                accs = [r.match_accuracy_pct for r in child_runs if r.match_accuracy_pct is not None]
                avg_acc = round(sum(accs) / len(accs), 2) if accs else None
                rows = [
                    ("Execution Mode", suite.execution_mode),
                    ("Stop on Failure", "Yes" if suite.stop_on_failure else "No"),
                    ("Total Tests", str(suite_run.total_tests)),
                    ("Passed", str(passed)),
                    ("Failed / Error", str(failed)),
                    ("Skipped", str(skipped)),
                    ("Duration", format_duration_ms(suite_run.duration_ms)),
                ]
                project_smtp = await resolve_project_smtp_config(db, suite_run.project_id)
                mail_res = await send_run_notification_email(
                    recipients=recipients,
                    title=suite.name,
                    kind="Test Suite",
                    status_label=final_status,
                    accuracy_pct=avg_acc,
                    summary_rows=rows,
                    smtp_config=project_smtp,
                )
                if mail_res.get("to"):
                    async with sqlite_write_guard(db):
                        await record_audit_event(
                            db,
                            action="notification.email_sent",
                            resource_type="suite_run",
                            resource_id=str(suite_run.id),
                            project_id=suite_run.project_id,
                            details={
                                "mode": mail_res.get("mode"),
                                "delivered": mail_res.get("delivered"),
                                "recipients": mail_res.get("to"),
                            },
                        )
                        await db.commit()
            except Exception:
                pass

        return suite_run


async def execute_suite_run_with_factory(
    suite_run_id_str: str,
    session_factory: async_sessionmaker[AsyncSession],
    *,
    extra_emails: list[str] | None = None,
) -> None:
    """Execute all child TestRuns of a SuiteRun locally (Parallel asyncio.gather or Sequential stop_on_failure)."""
    suite_run_uuid = uuid.UUID(suite_run_id_str)
    t0 = perf_counter()
    started = datetime.now(timezone.utc)

    async with session_factory() as db:
        suite_run = await db.get(SuiteRun, suite_run_uuid)
        if not suite_run:
            return
        suite = await db.scalar(
            select(TestSuite).options(selectinload(TestSuite.items)).where(TestSuite.id == suite_run.suite_id)
        )
        if not suite:
            async with sqlite_write_guard(db):
                suite_run.status = "ERROR"
                suite_run.completed_at = datetime.now(timezone.utc)
                await db.commit()
            return

        child_runs = list((await db.scalars(select(TestRun).where(TestRun.suite_run_id == suite_run_uuid))).all())
        order_map = {item.test_case_id: item.sort_order for item in suite.items}
        child_runs.sort(key=lambda r: (order_map.get(r.test_case_id, 999999), r.created_at))

        tcs = (await db.scalars(select(TestCase).where(TestCase.id.in_([r.test_case_id for r in child_runs])))).all()
        tc_map = {t.id: t.name for t in tcs}

        async with sqlite_write_guard(db):
            suite_run.status = "RUNNING"
            suite_run.started_at = started
            suite_run.total_tests = len(child_runs)
            await db.commit()

        await _publish_suite_snapshot(db, suite_run, [(r, tc_map.get(r.test_case_id, "Test")) for r in child_runs])
        execution_mode = suite.execution_mode
        stop_on_failure = bool(suite.stop_on_failure)
        run_ids = [str(r.id) for r in child_runs]

    if execution_mode == "PARALLEL":
        await asyncio.gather(*(execute_test_run_with_factory(rid, session_factory) for rid in run_ids))
    else:
        halted = False
        cancel_reason = "Skipped (Stop on Failure)"
        for rid in run_ids:
            if is_cancelled(suite_run_id_str):
                halted = True
                cancel_reason = "Skipped (Suite Cancelled)"
            if halted:
                async with session_factory() as s_db:
                    async with sqlite_write_guard(s_db):
                        skipped_run = await s_db.get(TestRun, uuid.UUID(rid))
                        if skipped_run and skipped_run.status in ("QUEUED", "RUNNING"):
                            skipped_run.status = "SKIPPED"
                            skipped_run.progress_pct = 100
                            skipped_run.current_stage = cancel_reason
                            skipped_run.completed_at = datetime.now(timezone.utc)
                            await s_db.commit()
                continue

            await execute_test_run_with_factory(rid, session_factory)
            async with session_factory() as c_db:
                done_run = await c_db.get(TestRun, uuid.UUID(rid))
                if stop_on_failure and done_run and done_run.status in ("FAIL", "ERROR"):
                    halted = True
                elif done_run and done_run.status == "CANCELLED":
                    halted = True
                    cancel_reason = "Skipped (Suite Cancelled)"

    try:
        await finalize_suite_run_with_factory(
            suite_run_id_str,
            session_factory,
            started_monotonic=t0,
            extra_emails=extra_emails,
        )
    finally:
        for rid in run_ids:
            clear_run(rid)
        clear_run(suite_run_id_str)


async def execute_suite_run_sequential_only(suite_run_id_str: str) -> None:
    """Celery worker sequential entrypoint enforcing stop_on_failure across ordered steps."""
    from app.db.session import AsyncSessionLocal

    await execute_suite_run_with_factory(suite_run_id_str, AsyncSessionLocal)


def prepare_suite_run_children(
    *,
    suite: TestSuite,
    suite_run: SuiteRun,
    executed_by: uuid.UUID | None,
) -> list[TestRun]:
    """Create ordered child TestRun objects attached to a SuiteRun."""
    items = sorted(suite.items, key=lambda it: it.sort_order)
    child_runs: list[TestRun] = []
    for item in items:
        tr = TestRun(
            project_id=suite.project_id,
            test_case_id=item.test_case_id,
            suite_run_id=suite_run.id,
            status="QUEUED",
            progress_pct=0,
            current_stage="Queued in Suite",
            executed_by=executed_by,
        )
        child_runs.append(tr)
    return child_runs
