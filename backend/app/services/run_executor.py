# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import asyncio
import json
import uuid
import weakref
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.formatters import format_duration_ms
from app.core.mailer import resolve_project_smtp_config, send_run_notification_email
from app.core.security import decrypt_secret, scrub_secrets
from app.engine.dq_engine import run_data_quality
from app.engine.duckdb_manager import resolve_evidence_dir
from app.engine.recon_engine import run_reconciliation
from app.engine.report_exporter import export_run_pdf, sanitize_content_disposition_filename
from app.models.connection import Connection
from app.models.test_case import TestCase
from app.models.test_run import TestRun
from app.services.audit import record_audit_event
from app.services.progress_hub import progress_hub
from app.worker.cancellation import RunCancelledError, clear_run, is_cancelled

_SQLITE_LOOP_LOCKS: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = weakref.WeakKeyDictionary()


def _get_sqlite_write_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _SQLITE_LOOP_LOCKS.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _SQLITE_LOOP_LOCKS[loop] = lock
    return lock


@asynccontextmanager
async def sqlite_write_guard(db: AsyncSession):
    """Serialize SQLite commits across concurrent asyncio tasks to avoid 'database is locked'."""
    bind = db.get_bind()
    is_sqlite = bool(bind is not None and bind.dialect.name == "sqlite")
    if is_sqlite:
        async with _get_sqlite_write_lock():
            yield
    else:
        yield


def _decrypt_conn_secrets(conn: Connection) -> dict[str, str]:
    if not conn.encrypted_secrets:
        return {}
    return json.loads(decrypt_secret(conn.encrypted_secrets))


def _build_dataset_spec(conn: Connection, ds_cfg: dict[str, Any]) -> dict[str, Any]:
    merged_cfg = dict(conn.config or {})
    filters = dict(ds_cfg.get("filters") or {})
    # Allow dataset-level file/table overrides while preserving encrypted connection credentials
    for key in ("table", "schema", "sheet_name"):
        if ds_cfg.get(key):
            merged_cfg[key] = ds_cfg[key]
    return {
        "connector_type": conn.connector_type,
        "is_stub": conn.is_stub,
        "config": merged_cfg,
        "secrets": _decrypt_conn_secrets(conn),
        "filters": filters,
    }


async def execute_test_run_with_factory(
    run_id_str: str,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Execute a TestRun using the provided AsyncSession factory (DB override safe)."""
    run_uuid = uuid.UUID(run_id_str)
    loop = asyncio.get_running_loop()
    started = datetime.now(timezone.utc)
    t0 = perf_counter()

    async with session_factory() as db:
        run = await db.get(TestRun, run_uuid)
        if not run:
            return
        tc = await db.get(TestCase, run.test_case_id)
        if not tc:
            run.status = "ERROR"
            run.error_message = "Parent TestCase no longer exists"
            await db.commit()
            return

        src_conn = await db.get(Connection, tc.source_connection_id)
        tgt_conn = await db.get(Connection, tc.target_connection_id) if tc.target_connection_id else None
        if not src_conn:
            run.status = "ERROR"
            run.error_message = "Source connection missing"
            await db.commit()
            return

        evidence_dir = resolve_evidence_dir(run.project_id, run.id)
        async with sqlite_write_guard(db):
            run.status = "RUNNING"
            run.started_at = started
            run.evidence_dir = str(evidence_dir)
            run.progress_pct = 5
            run.current_stage = "Initializing isolated DuckDB session..."
            await db.commit()

        progress_hub.publish_sync(
            run_id_str,
            {
                "run_id": run_id_str,
                "status": "RUNNING",
                "progress_pct": 5,
                "current_stage": run.current_stage,
                "match_accuracy_pct": None,
                "error_message": "",
            },
        )

        async def _persist_progress(pct: int, stage: str) -> None:
            async with session_factory() as p_db:
                async with sqlite_write_guard(p_db):
                    p_run = await p_db.get(TestRun, run_uuid)
                    if p_run:
                        p_run.progress_pct = pct
                        p_run.current_stage = stage
                        await p_db.commit()
            progress_hub.publish_sync(
                run_id_str,
                {
                    "run_id": run_id_str,
                    "status": "RUNNING",
                    "progress_pct": pct,
                    "current_stage": stage,
                    "match_accuracy_pct": None,
                    "error_message": "",
                },
            )

        def progress_cb(pct: int, stage: str) -> None:
            fut = asyncio.run_coroutine_threadsafe(_persist_progress(pct, stage), loop)
            fut.result(timeout=10)

        try:
            if run.status == "CANCELLED" or is_cancelled(run_id_str):
                raise RunCancelledError("Cancelled by user")
            src_spec = _build_dataset_spec(src_conn, tc.source_config_json or {})
            if tc.test_type == "DATA_QUALITY":
                result = await asyncio.to_thread(
                    run_data_quality,
                    src_spec,
                    list(tc.dq_rules_json or []),
                    evidence_dir,
                    progress_cb,
                    None,
                    run_id_str,
                )
            else:
                if not tgt_conn:
                    raise ValueError("Target connection is required for RECONCILIATION tests")
                tgt_spec = _build_dataset_spec(tgt_conn, tc.target_config_json or {})
                recon_cfg = {
                    "primary_keys": tc.primary_keys_json or [],
                    "column_mappings": tc.column_mappings_json or [],
                    "validations": tc.validations_json or {},
                }
                result = await asyncio.to_thread(
                    run_reconciliation,
                    src_spec,
                    tgt_spec,
                    recon_cfg,
                    evidence_dir,
                    progress_cb,
                    None,
                    run_id_str,
                )

            completed = datetime.now(timezone.utc)
            async with sqlite_write_guard(db):
                run = await db.scalar(select(TestRun).where(TestRun.id == run_uuid))
                if run:
                    run.status = result["status"]
                    run.progress_pct = 100
                    run.current_stage = "Completed"
                    run.match_accuracy_pct = result["match_accuracy_pct"]
                    run.summary_metrics_json = result["summary_metrics"]
                    run.completed_at = completed
                    run.duration_ms = int((perf_counter() - t0) * 1000)
                    await db.commit()

            if run:
                progress_hub.publish_sync(
                    run_id_str,
                    {
                        "run_id": run_id_str,
                        "status": run.status,
                        "progress_pct": 100,
                        "current_stage": "Completed",
                        "match_accuracy_pct": run.match_accuracy_pct,
                        "error_message": "",
                    },
                )
                # Send completion email for standalone TestCase runs safely (never alters run status on SMTP error)
                if run.suite_run_id is None and tc.notification_emails_json:
                    await _notify_standalone_run(db, tc, run)
        except RunCancelledError:
            completed = datetime.now(timezone.utc)
            async with sqlite_write_guard(db):
                run = await db.scalar(select(TestRun).where(TestRun.id == run_uuid))
                if run:
                    run.status = "CANCELLED"
                    run.current_stage = "Cancelled by user"
                    run.error_message = ""
                    run.completed_at = run.completed_at or completed
                    run.duration_ms = run.duration_ms or int((perf_counter() - t0) * 1000)
                    await db.commit()
            if run:
                progress_hub.publish_sync(
                    run_id_str,
                    {
                        "run_id": run_id_str,
                        "status": "CANCELLED",
                        "progress_pct": run.progress_pct,
                        "current_stage": "Cancelled by user",
                        "match_accuracy_pct": None,
                        "error_message": "",
                    },
                )
        except Exception as exc:
            completed = datetime.now(timezone.utc)
            if is_cancelled(run_id_str):
                async with sqlite_write_guard(db):
                    run = await db.scalar(select(TestRun).where(TestRun.id == run_uuid))
                    if run:
                        run.status = "CANCELLED"
                        run.current_stage = "Cancelled by user"
                        run.error_message = ""
                        run.completed_at = run.completed_at or completed
                        run.duration_ms = run.duration_ms or int((perf_counter() - t0) * 1000)
                        await db.commit()
                if run:
                    progress_hub.publish_sync(
                        run_id_str,
                        {
                            "run_id": run_id_str,
                            "status": "CANCELLED",
                            "progress_pct": run.progress_pct,
                            "current_stage": "Cancelled by user",
                            "match_accuracy_pct": None,
                            "error_message": "",
                        },
                    )
                return

            safe_err = scrub_secrets(str(exc))[:1000] or "Engine execution failed"
            async with sqlite_write_guard(db):
                run = await db.scalar(select(TestRun).where(TestRun.id == run_uuid))
                if run:
                    run.status = "ERROR"
                    run.current_stage = "Failed"
                    run.error_message = safe_err
                    run.completed_at = completed
                    run.duration_ms = int((perf_counter() - t0) * 1000)
                    await db.commit()

            if run:
                progress_hub.publish_sync(
                    run_id_str,
                    {
                        "run_id": run_id_str,
                        "status": "ERROR",
                        "progress_pct": run.progress_pct,
                        "current_stage": "Failed",
                        "match_accuracy_pct": None,
                        "error_message": safe_err,
                    },
                )
                if run.suite_run_id is None and tc.notification_emails_json:
                    await _notify_standalone_run(db, tc, run)
        finally:
            clear_run(run_id_str)


async def _notify_standalone_run(db: AsyncSession, tc: TestCase, run: TestRun) -> None:
    try:
        metrics = run.summary_metrics_json or {}
        run_data = {
            "id": str(run.id),
            "test_case_name": tc.name,
            "test_type": tc.test_type,
            "status": run.status,
            "match_accuracy_pct": run.match_accuracy_pct,
            "source_dataset": "",
            "target_dataset": "",
            "duration_ms": run.duration_ms,
            "completed_at": run.completed_at,
            "created_at": run.created_at,
            "evidence_dir": run.evidence_dir,
            "error_message": run.error_message,
            "summary_metrics_json": metrics,
        }
        pdf_bytes = None
        pdf_name = None
        try:
            pdf_bytes = export_run_pdf(run_data)
            pdf_name = sanitize_content_disposition_filename(f"{tc.name}_{str(run.id)[:8]}.pdf", "report.pdf")
        except Exception:
            pdf_bytes = None

        if tc.test_type == "DATA_QUALITY":
            rows = [
                ("Test Type", "Data Quality"),
                ("Total Dataset Rows", str(metrics.get("total_rows", 0))),
                ("Total Rules", str(metrics.get("total_rules", 0))),
                ("Passed Rules", str(metrics.get("passed_rules", 0))),
                ("Failed Rules", str(metrics.get("failed_rules", 0))),
                ("Duration", format_duration_ms(run.duration_ms)),
            ]
        else:
            rows = [
                ("Test Type", "Reconciliation"),
                ("Source Total Count", str(metrics.get("source_total_count", 0))),
                ("Target Total Count", str(metrics.get("target_total_count", 0))),
                ("Exact Matches", str(metrics.get("exact_match_count", 0))),
                ("Mismatched Keys", str(metrics.get("mismatched_key_count", 0))),
                (
                    "Orphans (Src / Tgt)",
                    f"{metrics.get('source_orphan_count', 0)} / {metrics.get('target_orphan_count', 0)}",
                ),
                ("Duration", format_duration_ms(run.duration_ms)),
            ]

        project_smtp = await resolve_project_smtp_config(db, run.project_id)
        mail_res = await send_run_notification_email(
            recipients=list(tc.notification_emails_json or []),
            title=tc.name,
            kind="Test Case",
            status_label=run.status,
            accuracy_pct=run.match_accuracy_pct,
            summary_rows=rows,
            attachment_name=pdf_name,
            attachment_bytes=pdf_bytes,
            smtp_config=project_smtp,
        )
        if mail_res.get("to"):
            async with sqlite_write_guard(db):
                await record_audit_event(
                    db,
                    action="notification.email_sent",
                    resource_type="test_run",
                    resource_id=str(run.id),
                    project_id=run.project_id,
                    details={
                        "mode": mail_res.get("mode"),
                        "delivered": mail_res.get("delivered"),
                        "recipients": mail_res.get("to"),
                    },
                )
                await db.commit()
    except Exception:
        # Notification failures must never alter completed test run status
        pass


async def execute_test_run_by_id(run_id_str: str) -> None:
    """Default entrypoint for Celery worker processes."""
    from app.db.session import AsyncSessionLocal

    await execute_test_run_with_factory(run_id_str, AsyncSessionLocal)
