# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import asyncio
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user, require_project_access
from app.connectors import tester
from app.core.security import decode_access_token, decrypt_secret, scrub_secrets
from app.db.session import AsyncSessionLocal, get_db
from app.engine.duckdb_manager import list_evidence_artifacts, read_parquet_page
from app.engine.report_exporter import (
    export_run_csv,
    export_run_excel,
    export_run_pdf,
    sanitize_content_disposition_filename,
)
from app.models.connection import Connection, ProjectConnection
from app.models.project import ProjectMember
from app.models.test_case import TestCase
from app.models.test_run import TestRun
from app.models.test_suite import SuiteRun, TestSuite
from app.models.user import User
from app.schemas import (
    ActiveRunItem,
    ActiveRunsResponse,
    AlmUploadRequest,
    AlmUploadResponse,
    ArtifactSummary,
    EvidencePageResponse,
    TestRunDetailRead,
    TestRunRead,
)
from app.services.audit import record_audit_event
from app.services.progress_hub import progress_hub
from app.services.run_executor import execute_test_run_with_factory
from app.worker.cancellation import register_run, request_cancel
from app.worker.celery_app import execute_test_run_task, has_active_celery_worker

router = APIRouter(prefix="/api/v1/runs", tags=["runs"])


@router.post("/trigger/{test_case_id}", response_model=TestRunRead, status_code=status.HTTP_202_ACCEPTED)
async def trigger_test_run(
    test_case_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TestRun:
    tc = await db.get(TestCase, test_case_id)
    if not tc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test case not found")
    await require_project_access(tc.project_id, current_user, "tests.execute")

    run = TestRun(
        project_id=tc.project_id,
        test_case_id=tc.id,
        status="QUEUED",
        progress_pct=0,
        current_stage="Queued",
        executed_by=current_user.id,
    )
    db.add(run)
    await db.flush()

    await record_audit_event(
        db,
        action="test_run.trigger",
        resource_type="test_run",
        resource_id=str(run.id),
        user_id=current_user.id,
        actor_email=current_user.email,
        project_id=tc.project_id,
        details={"test_case_id": str(tc.id), "name": tc.name, "test_type": tc.test_type},
        ip_address=request.client.host if request.client else "",
    )
    await db.commit()
    await db.refresh(run)

    run_id_str = str(run.id)
    if has_active_celery_worker():
        task_res = execute_test_run_task.delay(run_id_str)
        register_run(run_id_str, celery_task_id=task_res.id)
    else:
        # Derive an AsyncSession factory bound to the active DB engine (supports pytest temp DB overrides cleanly)
        bound_engine = db.get_bind()
        session_factory = (
            async_sessionmaker(AsyncEngine(bound_engine), expire_on_commit=False, class_=AsyncSession)
            if bound_engine is not None
            else AsyncSessionLocal
        )
        background_tasks.add_task(execute_test_run_with_factory, run_id_str, session_factory)

    return run


def _describe_dataset(conn: Connection | None, cfg: dict[str, Any] | None) -> str:
    if not conn:
        return ""
    c_cfg = dict(conn.config or {})
    filters = dict((cfg or {}).get("filters") or {})
    if conn.connector_type == "postgresql":
        schema = str(filters.get("schema") or c_cfg.get("schema") or "public")
        table = str(filters.get("table") or c_cfg.get("table") or "")
        return f"{conn.name} · {schema}.{table}" if table else conn.name
    fp = str(filters.get("file_path") or c_cfg.get("file_path") or "")
    fname = Path(fp).name if fp else ""
    sheet = str(filters.get("sheet_name") or (cfg or {}).get("sheet_name") or c_cfg.get("sheet_name") or "")
    if fname:
        return f"{conn.name} · {fname}" + (f" [{sheet}]" if sheet else "")
    return conn.name


def _format_dup_key(raw_pk: str) -> str:
    try:
        parsed = json.loads(raw_pk)
        if isinstance(parsed, dict):
            if len(parsed) == 1:
                return str(next(iter(parsed.values())))
            return ", ".join(f"{k}={v}" for k, v in parsed.items())
    except Exception:
        pass
    return str(raw_pk)


def _enrich_metrics(metrics: dict[str, Any] | None) -> dict[str, Any]:
    out = dict(metrics or {})
    if "source_duplicate_breakdown" not in out:
        out["source_duplicate_breakdown"] = [
            {
                "key": _format_dup_key(str(item.get("primary_key", ""))),
                "raw_key": str(item.get("primary_key", "")),
                "count": int(item.get("dup_count", 0)),
            }
            for item in (out.get("source_duplicate_details") or [])
        ]
    if "target_duplicate_breakdown" not in out:
        out["target_duplicate_breakdown"] = [
            {
                "key": _format_dup_key(str(item.get("primary_key", ""))),
                "raw_key": str(item.get("primary_key", "")),
                "count": int(item.get("dup_count", 0)),
            }
            for item in (out.get("target_duplicate_details") or [])
        ]
    return out


async def _load_run_context(db: AsyncSession, run_id: uuid.UUID) -> tuple[TestRun, TestCase | None, Connection | None, Connection | None, User | None]:
    run = await db.get(TestRun, run_id)
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test run not found")
    tc = await db.get(TestCase, run.test_case_id) if run.test_case_id else None
    src_conn = await db.get(Connection, tc.source_connection_id) if (tc and tc.source_connection_id) else None
    tgt_conn = await db.get(Connection, tc.target_connection_id) if (tc and tc.target_connection_id) else None
    executor = await db.get(User, run.executed_by) if run.executed_by else None
    return run, tc, src_conn, tgt_conn, executor


def _serialize_run_read(
    run: TestRun,
    tc: TestCase | None,
    src_conn: Connection | None,
    tgt_conn: Connection | None,
    executor: User | None,
) -> TestRunRead:
    return TestRunRead(
        id=run.id,
        project_id=run.project_id,
        test_case_id=run.test_case_id,
        suite_run_id=run.suite_run_id,
        status=run.status,
        progress_pct=run.progress_pct,
        current_stage=run.current_stage,
        match_accuracy_pct=run.match_accuracy_pct,
        summary_metrics_json=_enrich_metrics(run.summary_metrics_json),
        evidence_dir=run.evidence_dir,
        error_message=scrub_secrets(run.error_message or ""),
        executed_by=run.executed_by,
        started_at=run.started_at,
        completed_at=run.completed_at,
        duration_ms=run.duration_ms,
        created_at=run.created_at,
        test_case_name=tc.name if tc else "",
        test_type=tc.test_type if tc else "RECONCILIATION",
        source_dataset=_describe_dataset(src_conn, tc.source_config_json if tc else None),
        target_dataset=_describe_dataset(tgt_conn, tc.target_config_json if tc else None),
        executed_by_email=executor.email if executor else "",
    )


def _serialize_run_detail(
    run: TestRun,
    tc: TestCase | None,
    src_conn: Connection | None,
    tgt_conn: Connection | None,
    executor: User | None,
) -> TestRunDetailRead:
    base = _serialize_run_read(run, tc, src_conn, tgt_conn, executor)
    artifacts = list_evidence_artifacts(Path(run.evidence_dir)) if run.evidence_dir else []
    return TestRunDetailRead(
        **base.model_dump(),
        alm_config_json=dict(tc.alm_config_json or {}) if tc else {},
        validations_json=dict(tc.validations_json or {}) if tc else {},
        primary_keys_json=list(tc.primary_keys_json or []) if tc else [],
        available_artifacts=[ArtifactSummary(**a) for a in artifacts],
    )


@router.get("", response_model=list[TestRunRead])
async def list_runs(
    project_id: uuid.UUID = Query(...),
    test_case_id: uuid.UUID | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    test_type: str | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[TestRunRead]:
    await require_project_access(project_id, current_user)
    stmt = (
        select(TestRun, TestCase)
        .join(TestCase, TestRun.test_case_id == TestCase.id)
        .where(TestRun.project_id == project_id)
    )
    if test_case_id:
        stmt = stmt.where(TestRun.test_case_id == test_case_id)
    if status_filter and status_filter.strip() and status_filter.upper() != "ALL":
        stmt = stmt.where(TestRun.status == status_filter.strip().upper())
    if test_type and test_type.strip() and test_type.upper() != "ALL":
        stmt = stmt.where(TestCase.test_type == test_type.strip().upper())
    if search and search.strip():
        stmt = stmt.where(TestCase.name.ilike(f"%{search.strip()}%"))
    stmt = stmt.order_by(TestRun.created_at.desc()).limit(limit)

    rows = (await db.execute(stmt)).all()
    if not rows:
        return []

    conn_ids: set[uuid.UUID] = set()
    user_ids: set[uuid.UUID] = set()
    for r, tc in rows:
        if tc.source_connection_id:
            conn_ids.add(tc.source_connection_id)
        if tc.target_connection_id:
            conn_ids.add(tc.target_connection_id)
        if r.executed_by:
            user_ids.add(r.executed_by)

    conns_map: dict[uuid.UUID, Connection] = {}
    if conn_ids:
        for c in (await db.scalars(select(Connection).where(Connection.id.in_(conn_ids)))).all():
            conns_map[c.id] = c

    users_map: dict[uuid.UUID, User] = {}
    if user_ids:
        for u in (await db.scalars(select(User).where(User.id.in_(user_ids)))).all():
            users_map[u.id] = u

    return [
        _serialize_run_read(
            r,
            tc,
            conns_map.get(tc.source_connection_id) if tc.source_connection_id else None,
            conns_map.get(tc.target_connection_id) if tc.target_connection_id else None,
            users_map.get(r.executed_by) if r.executed_by else None,
        )
        for r, tc in rows
    ]


@router.get("/active", response_model=ActiveRunsResponse)
async def list_active_runs(
    project_id: uuid.UUID = Query(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ActiveRunsResponse:
    """Return all currently QUEUED or RUNNING TestRuns and SuiteRuns for project_id."""
    await require_project_access(project_id, current_user)

    active_trs = (
        await db.execute(
            select(TestRun, TestCase)
            .join(TestCase, TestRun.test_case_id == TestCase.id)
            .where(TestRun.project_id == project_id, TestRun.status.in_(("QUEUED", "RUNNING")))
            .order_by(TestRun.created_at.desc())
        )
    ).all()

    active_srs = (
        await db.execute(
            select(SuiteRun, TestSuite)
            .join(TestSuite, SuiteRun.suite_id == TestSuite.id)
            .where(SuiteRun.project_id == project_id, SuiteRun.status.in_(("QUEUED", "RUNNING")))
            .order_by(SuiteRun.created_at.desc())
        )
    ).all()

    items: list[ActiveRunItem] = []
    for sr, suite in active_srs:
        done = sr.passed_tests + sr.failed_tests + sr.skipped_tests
        pct = min(100, int((done / sr.total_tests) * 100)) if sr.total_tests > 0 else 0
        items.append(
            ActiveRunItem(
                id=sr.id,
                kind="SUITE_RUN",
                test_case_name=suite.name,
                test_type=f"SUITE ({sr.execution_mode})",
                status=sr.status,
                progress_pct=pct,
                current_stage=f"{done} / {sr.total_tests} tests settled",
                started_at=sr.started_at,
                created_at=sr.created_at,
                suite_run_id=sr.id,
            )
        )
    for r, tc in active_trs:
        items.append(
            ActiveRunItem(
                id=r.id,
                kind="TEST_RUN",
                test_case_name=tc.name,
                test_type=tc.test_type,
                status=r.status,
                progress_pct=r.progress_pct,
                current_stage=r.current_stage,
                started_at=r.started_at,
                created_at=r.created_at,
                suite_run_id=r.suite_run_id,
            )
        )
    items.sort(key=lambda x: x.created_at, reverse=True)
    return ActiveRunsResponse(items=items)


@router.post("/{run_id}/cancel", response_model=TestRunRead)
async def cancel_test_run(
    run_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TestRunRead:
    """Gracefully cancel a QUEUED or RUNNING TestRun (interrupts active DuckDB + Celery task)."""
    run, tc, src_conn, tgt_conn, executor = await _load_run_context(db, run_id)
    await require_project_access(run.project_id, current_user, "tests.execute")

    if run.status in ("QUEUED", "RUNNING"):
        request_cancel(str(run.id))
        now = datetime.now(timezone.utc)
        run.status = "CANCELLED"
        run.current_stage = "Cancelled by user"
        run.error_message = ""
        run.completed_at = now
        if run.started_at:
            start_dt = run.started_at if run.started_at.tzinfo else run.started_at.replace(tzinfo=timezone.utc)
            run.duration_ms = max(0, int((now - start_dt).total_seconds() * 1000))

        await record_audit_event(
            db,
            action="run.cancelled",
            resource_type="test_run",
            resource_id=str(run.id),
            user_id=current_user.id,
            actor_email=current_user.email,
            project_id=run.project_id,
            details={"test_case_id": str(run.test_case_id), "name": tc.name if tc else ""},
            ip_address=request.client.host if request.client else "",
        )
        await db.commit()
        await db.refresh(run)

        progress_hub.publish_sync(
            str(run.id),
            {
                "run_id": str(run.id),
                "status": "CANCELLED",
                "progress_pct": run.progress_pct,
                "current_stage": "Cancelled by user",
                "match_accuracy_pct": None,
                "error_message": "",
            },
        )

    return _serialize_run_read(run, tc, src_conn, tgt_conn, executor)


@router.get("/{run_id}", response_model=TestRunDetailRead)
async def get_run_detail(
    run_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TestRunDetailRead:
    run, tc, src_conn, tgt_conn, executor = await _load_run_context(db, run_id)
    await require_project_access(run.project_id, current_user)
    return _serialize_run_detail(run, tc, src_conn, tgt_conn, executor)


@router.get("/{run_id}/status", response_model=TestRunRead)
async def get_run_status(
    run_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TestRunRead:
    run, tc, src_conn, tgt_conn, executor = await _load_run_context(db, run_id)
    await require_project_access(run.project_id, current_user)
    return _serialize_run_read(run, tc, src_conn, tgt_conn, executor)


@router.get("/{run_id}/evidence/{artifact}", response_model=EvidencePageResponse)
async def get_run_evidence(
    run_id: uuid.UUID,
    artifact: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=500),
    search: str | None = Query(default=None),
    column: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> EvidencePageResponse:
    run = await db.get(TestRun, run_id)
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test run not found")
    await require_project_access(run.project_id, current_user)
    if not run.evidence_dir:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evidence directory not available for run")
    try:
        page = read_parquet_page(
            Path(run.evidence_dir),
            artifact,
            offset=offset,
            limit=limit,
            search=search,
            column=column,
        )
        return EvidencePageResponse(**page)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/{run_id}/export")
async def export_run_report(
    run_id: uuid.UUID,
    request: Request,
    format: Literal["csv", "xlsx", "pdf"] = Query(default="csv"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    run, tc, src_conn, tgt_conn, executor = await _load_run_context(db, run_id)
    await require_project_access(run.project_id, current_user, "reports.export")

    detail = _serialize_run_detail(run, tc, src_conn, tgt_conn, executor).model_dump()
    safe_base = sanitize_content_disposition_filename(detail.get("test_case_name") or f"run_{run.id}")

    if format == "csv":
        payload_bytes = export_run_csv(detail).encode("utf-8")
        media_type = "text/csv; charset=utf-8"
        ext = "csv"
    elif format == "xlsx":
        payload_bytes = export_run_excel(detail)
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ext = "xlsx"
    else:
        payload_bytes = export_run_pdf(detail)
        media_type = "application/pdf"
        ext = "pdf"

    filename = f"{safe_base}_{str(run.id)[:8]}.{ext}"
    await record_audit_event(
        db,
        action="run.export",
        resource_type="test_run",
        resource_id=str(run.id),
        user_id=current_user.id,
        actor_email=current_user.email,
        project_id=run.project_id,
        details={"format": format, "filename": filename},
        ip_address=request.client.host if request.client else "",
    )
    await db.commit()

    return Response(
        content=payload_bytes,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/{run_id}/upload-alm", response_model=AlmUploadResponse)
async def upload_run_to_alm(
    run_id: uuid.UUID,
    payload: AlmUploadRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AlmUploadResponse:
    run, tc, src_conn, tgt_conn, executor = await _load_run_context(db, run_id)
    await require_project_access(run.project_id, current_user, "reports.export")

    mapped = await db.scalar(
        select(ProjectConnection).where(
            ProjectConnection.project_id == run.project_id,
            ProjectConnection.connection_id == payload.connection_id,
        )
    )
    if not mapped:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Selected ALM connection is not mapped to this project",
        )
    conn = await db.get(Connection, payload.connection_id)
    if not conn or conn.connector_type not in ("jira", "azure_devops"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Connection must be a configured Jira or Azure DevOps integration",
        )

    secrets: dict[str, Any] = {}
    if conn.encrypted_secrets:
        secrets = json.loads(decrypt_secret(conn.encrypted_secrets))

    detail = _serialize_run_detail(run, tc, src_conn, tgt_conn, executor).model_dump()
    safe_base = sanitize_content_disposition_filename(detail.get("test_case_name") or f"run_{run.id}")
    filename = f"{safe_base}_{str(run.id)[:8]}.{payload.report_format}"
    report_bytes = export_run_pdf(detail) if payload.report_format == "pdf" else export_run_excel(detail)

    acc = detail.get("match_accuracy_pct")
    acc_str = f"{acc:.2f}%" if acc is not None else "N/A"
    metrics = detail.get("summary_metrics_json") or {}
    if detail.get("test_type") == "DATA_QUALITY":
        summary_line = (
            f"Teliv Data Quality Execution: {detail['test_case_name']} | "
            f"Status: {detail['status']} ({acc_str}) | "
            f"Passed Rules: {metrics.get('passed_rules', 0)}/{metrics.get('total_rules', 0)}"
        )
    else:
        summary_line = (
            f"Teliv Reconciliation Execution: {detail['test_case_name']} | "
            f"Status: {detail['status']} ({acc_str}) | "
            f"Exact Matches: {metrics.get('exact_match_count', 0)}, "
            f"Mismatches: {metrics.get('mismatched_key_count', 0)}, "
            f"Orphans: {int(metrics.get('source_orphan_count', 0)) + int(metrics.get('target_orphan_count', 0))}"
        )

    try:
        result = await tester.upload_alm_report(
            connector_type=conn.connector_type,
            config=dict(conn.config or {}),
            secrets=secrets,
            ticket_id=payload.ticket_id,
            filename=filename,
            report_bytes=report_bytes,
            report_format=payload.report_format,
            summary_text=summary_line,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=scrub_secrets(str(exc)),
        ) from exc

    await record_audit_event(
        db,
        action="run.upload_alm",
        resource_type="test_run",
        resource_id=str(run.id),
        user_id=current_user.id,
        actor_email=current_user.email,
        project_id=run.project_id,
        details={
            "connection_id": str(conn.id),
            "connector_type": conn.connector_type,
            "ticket_id": result["ticket_id"],
            "filename": result["filename"],
            "simulated": result["simulated"],
        },
        ip_address=request.client.host if request.client else "",
    )
    await db.commit()
    return AlmUploadResponse(**result)


async def _authenticate_ws_user(websocket: WebSocket, db: AsyncSession) -> User | None:
    token = websocket.query_params.get("token", "")
    if not token:
        auth_header = websocket.headers.get("authorization", "")
        if auth_header.lower().startswith("bearer "):
            token = auth_header[7:].strip()
    if not token:
        return None
    try:
        payload = decode_access_token(token)
        user_id = uuid.UUID(payload["sub"])
    except (ValueError, KeyError):
        return None
    stmt = (
        select(User)
        .options(
            selectinload(User.memberships).selectinload(ProjectMember.role),
        )
        .where(User.id == user_id)
    )
    user = await db.scalar(stmt)
    if not user or not user.is_active:
        return None
    return user


@router.websocket("/{run_id}/ws")
async def stream_run_progress(
    websocket: WebSocket,
    run_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> None:
    user = await _authenticate_ws_user(websocket, db)
    if not user:
        await websocket.close(code=4401)
        return

    run = await db.get(TestRun, run_id)
    if not run:
        await websocket.close(code=4404)
        return

    try:
        await require_project_access(run.project_id, user)
    except HTTPException:
        await websocket.close(code=4403)
        return

    await websocket.accept()
    run_id_str = str(run_id)
    snapshot = {
        "run_id": run_id_str,
        "status": run.status,
        "progress_pct": run.progress_pct,
        "current_stage": run.current_stage,
        "match_accuracy_pct": run.match_accuracy_pct,
        "error_message": run.error_message,
    }
    await websocket.send_text(json.dumps(snapshot))

    if run.status in ("PASS", "FAIL", "ERROR", "CANCELLED"):
        await websocket.close()
        return

    queue = progress_hub.subscribe(run_id_str)
    try:
        while True:
            try:
                msg = await asyncio.wait_for(queue.get(), timeout=1.0)
            except asyncio.TimeoutError:
                await db.refresh(run)
                msg = {
                    "run_id": run_id_str,
                    "status": run.status,
                    "progress_pct": run.progress_pct,
                    "current_stage": run.current_stage,
                    "match_accuracy_pct": run.match_accuracy_pct,
                    "error_message": run.error_message,
                }
            await websocket.send_text(json.dumps(msg))
            if msg.get("status") in ("PASS", "FAIL", "ERROR", "CANCELLED"):
                break
    except WebSocketDisconnect:
        pass
    finally:
        progress_hub.unsubscribe(run_id_str, queue)
        try:
            await websocket.close()
        except Exception:
            pass
