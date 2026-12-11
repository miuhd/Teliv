# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import asyncio
import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user, require_project_access
from app.core.mailer import sanitize_email_addresses
from app.core.security import decode_access_token
from app.db.session import AsyncSessionLocal, get_db
from app.models.project import ProjectMember
from app.models.test_case import TestCase
from app.models.test_run import TestRun
from app.models.test_suite import SuiteRun, TestSuite, TestSuiteItem
from app.models.user import User
from app.schemas import (
    SuiteRunChildRead,
    SuiteRunRead,
    TestSuiteCreate,
    TestSuiteItemRead,
    TestSuiteRead,
    TestSuiteUpdate,
)
from app.services.audit import record_audit_event
from app.services.progress_hub import progress_hub
from app.worker.cancellation import request_cancel
from app.worker.celery_app import dispatch_suite_celery_workflow, has_active_celery_worker
from app.worker.suite_executor import (
    execute_suite_run_with_factory,
    prepare_suite_run_children,
    suite_progress_channel,
)

router = APIRouter(prefix="/api/v1/suites", tags=["suites"])


async def _validate_suite_test_cases(
    db: AsyncSession,
    project_id: uuid.UUID,
    test_case_ids: list[uuid.UUID],
) -> list[uuid.UUID]:
    deduped = list(dict.fromkeys(test_case_ids))
    if not deduped:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="At least one test case is required")
    found = (
        await db.scalars(
            select(TestCase.id).where(TestCase.project_id == project_id, TestCase.id.in_(deduped))
        )
    ).all()
    if len(found) != len(deduped):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="All test cases in a suite must belong to the target project",
        )
    return deduped


async def _serialize_suite_runs(db: AsyncSession, suite_runs: list[SuiteRun]) -> list[SuiteRunRead]:
    if not suite_runs:
        return []
    suite_ids = list({sr.suite_id for sr in suite_runs})
    run_ids = [sr.id for sr in suite_runs]
    user_ids = list({sr.executed_by for sr in suite_runs if sr.executed_by})

    suites = (
        await db.scalars(select(TestSuite).options(selectinload(TestSuite.items)).where(TestSuite.id.in_(suite_ids)))
    ).all()
    suite_map = {s.id: s for s in suites}

    children = (await db.scalars(select(TestRun).where(TestRun.suite_run_id.in_(run_ids)))).all()
    tc_ids = list({c.test_case_id for c in children})
    tcs = (await db.scalars(select(TestCase).where(TestCase.id.in_(tc_ids)))).all() if tc_ids else []
    tc_map = {t.id: t for t in tcs}

    user_map: dict[uuid.UUID, str] = {}
    if user_ids:
        users = (await db.scalars(select(User).where(User.id.in_(user_ids)))).all()
        user_map = {u.id: u.email for u in users}

    by_sr: dict[uuid.UUID, list[TestRun]] = {sr.id: [] for sr in suite_runs}
    for ch in children:
        if ch.suite_run_id in by_sr:
            by_sr[ch.suite_run_id].append(ch)

    result: list[SuiteRunRead] = []
    for sr in suite_runs:
        suite = suite_map.get(sr.suite_id)
        order_map = {it.test_case_id: it.sort_order for it in (suite.items if suite else [])}
        sr_children = sorted(by_sr.get(sr.id, []), key=lambda c: (order_map.get(c.test_case_id, 999999), c.created_at))
        child_reads = [
            SuiteRunChildRead(
                id=c.id,
                test_case_id=c.test_case_id,
                test_case_name=tc_map[c.test_case_id].name if c.test_case_id in tc_map else "",
                test_type=tc_map[c.test_case_id].test_type if c.test_case_id in tc_map else "RECONCILIATION",
                status=c.status,
                progress_pct=c.progress_pct,
                match_accuracy_pct=c.match_accuracy_pct,
                duration_ms=c.duration_ms,
            )
            for c in sr_children
        ]
        result.append(
            SuiteRunRead(
                id=sr.id,
                project_id=sr.project_id,
                suite_id=sr.suite_id,
                suite_name=suite.name if suite else "",
                execution_mode=sr.execution_mode,
                status=sr.status,
                total_tests=sr.total_tests,
                passed_tests=sr.passed_tests,
                failed_tests=sr.failed_tests,
                skipped_tests=sr.skipped_tests,
                executed_by=sr.executed_by,
                executed_by_email=user_map.get(sr.executed_by, "") if sr.executed_by else "",
                started_at=sr.started_at,
                completed_at=sr.completed_at,
                duration_ms=sr.duration_ms,
                created_at=sr.created_at,
                test_runs=child_reads,
            )
        )
    return result


async def _serialize_suites(db: AsyncSession, suites: list[TestSuite]) -> list[TestSuiteRead]:
    if not suites:
        return []
    suite_ids = [s.id for s in suites]
    tc_ids = list({it.test_case_id for s in suites for it in s.items})
    tcs = (await db.scalars(select(TestCase).where(TestCase.id.in_(tc_ids)))).all() if tc_ids else []
    tc_map = {t.id: t for t in tcs}

    runs = (
        await db.scalars(
            select(SuiteRun).where(SuiteRun.suite_id.in_(suite_ids)).order_by(SuiteRun.created_at.desc())
        )
    ).all()
    latest_by_suite: dict[uuid.UUID, SuiteRun] = {}
    for r in runs:
        if r.suite_id not in latest_by_suite:
            latest_by_suite[r.suite_id] = r
    serialized_latest = await _serialize_suite_runs(db, list(latest_by_suite.values()))
    latest_map = {lr.suite_id: lr for lr in serialized_latest}

    out: list[TestSuiteRead] = []
    for s in suites:
        items_sorted = sorted(s.items, key=lambda it: it.sort_order)
        out.append(
            TestSuiteRead(
                id=s.id,
                project_id=s.project_id,
                name=s.name,
                description=s.description,
                execution_mode=s.execution_mode,
                stop_on_failure=s.stop_on_failure,
                notification_emails_json=list(s.notification_emails_json or []),
                items=[
                    TestSuiteItemRead(
                        id=it.id,
                        test_case_id=it.test_case_id,
                        sort_order=it.sort_order,
                        test_case_name=tc_map[it.test_case_id].name if it.test_case_id in tc_map else "",
                        test_type=tc_map[it.test_case_id].test_type if it.test_case_id in tc_map else "RECONCILIATION",
                    )
                    for it in items_sorted
                ],
                last_run=latest_map.get(s.id),
                created_by=s.created_by,
                created_at=s.created_at,
                updated_at=s.updated_at,
            )
        )
    return out


@router.get("", response_model=list[TestSuiteRead])
async def list_suites(
    project_id: uuid.UUID = Query(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[TestSuiteRead]:
    await require_project_access(project_id, current_user)
    suites = list(
        (
            await db.scalars(
                select(TestSuite)
                .options(selectinload(TestSuite.items))
                .where(TestSuite.project_id == project_id)
                .order_by(TestSuite.created_at.desc())
            )
        ).all()
    )
    return await _serialize_suites(db, suites)


@router.post("", response_model=TestSuiteRead, status_code=status.HTTP_201_CREATED)
async def create_suite(
    payload: TestSuiteCreate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TestSuiteRead:
    await require_project_access(payload.project_id, current_user, "tests.crud")
    valid_emails, rejected = sanitize_email_addresses(payload.notification_emails_json)
    if rejected:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid notification email address(es): {', '.join(rejected)}",
        )
    ordered_tc_ids = await _validate_suite_test_cases(db, payload.project_id, payload.test_case_ids)

    suite = TestSuite(
        project_id=payload.project_id,
        name=payload.name.strip(),
        description=payload.description.strip(),
        execution_mode=payload.execution_mode,
        stop_on_failure=bool(payload.stop_on_failure) if payload.execution_mode == "SEQUENTIAL" else False,
        notification_emails_json=valid_emails,
        created_by=current_user.id,
    )
    db.add(suite)
    try:
        await db.flush()
        for idx, tc_id in enumerate(ordered_tc_ids):
            db.add(TestSuiteItem(suite_id=suite.id, test_case_id=tc_id, sort_order=idx))
        await record_audit_event(
            db,
            action="test_suite.create",
            resource_type="test_suite",
            resource_id=str(suite.id),
            user_id=current_user.id,
            actor_email=current_user.email,
            project_id=suite.project_id,
            details={"name": suite.name, "mode": suite.execution_mode, "count": len(ordered_tc_ids)},
            ip_address=request.client.host if request.client else "",
        )
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A test suite with this name already exists in the project",
        ) from exc

    reloaded = await db.scalar(select(TestSuite).options(selectinload(TestSuite.items)).where(TestSuite.id == suite.id))
    assert reloaded is not None
    return (await _serialize_suites(db, [reloaded]))[0]


@router.put("/{suite_id}", response_model=TestSuiteRead)
async def update_suite(
    suite_id: uuid.UUID,
    payload: TestSuiteUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TestSuiteRead:
    suite = await db.scalar(select(TestSuite).options(selectinload(TestSuite.items)).where(TestSuite.id == suite_id))
    if not suite:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test suite not found")
    await require_project_access(suite.project_id, current_user, "tests.crud")

    if payload.name is not None:
        suite.name = payload.name.strip()
    if payload.description is not None:
        suite.description = payload.description.strip()
    if payload.execution_mode is not None:
        suite.execution_mode = payload.execution_mode
    if payload.stop_on_failure is not None:
        suite.stop_on_failure = bool(payload.stop_on_failure)
    if suite.execution_mode != "SEQUENTIAL":
        suite.stop_on_failure = False

    if payload.notification_emails_json is not None:
        valid_emails, rejected = sanitize_email_addresses(payload.notification_emails_json)
        if rejected:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid notification email address(es): {', '.join(rejected)}",
            )
        suite.notification_emails_json = valid_emails

    if payload.test_case_ids is not None:
        ordered_tc_ids = await _validate_suite_test_cases(db, suite.project_id, payload.test_case_ids)
        suite.items.clear()
        await db.flush()
        for idx, tc_id in enumerate(ordered_tc_ids):
            suite.items.append(TestSuiteItem(suite_id=suite.id, test_case_id=tc_id, sort_order=idx))

    await record_audit_event(
        db,
        action="test_suite.update",
        resource_type="test_suite",
        resource_id=str(suite.id),
        user_id=current_user.id,
        actor_email=current_user.email,
        project_id=suite.project_id,
        details={"name": suite.name, "mode": suite.execution_mode},
        ip_address=request.client.host if request.client else "",
    )
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Duplicate suite name in project") from exc

    reloaded = await db.scalar(select(TestSuite).options(selectinload(TestSuite.items)).where(TestSuite.id == suite.id))
    assert reloaded is not None
    return (await _serialize_suites(db, [reloaded]))[0]


@router.delete("/{suite_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_suite(
    suite_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    suite = await db.get(TestSuite, suite_id)
    if not suite:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test suite not found")
    await require_project_access(suite.project_id, current_user, "tests.crud")

    await record_audit_event(
        db,
        action="test_suite.delete",
        resource_type="test_suite",
        resource_id=str(suite.id),
        user_id=current_user.id,
        actor_email=current_user.email,
        project_id=suite.project_id,
        details={"name": suite.name},
        ip_address=request.client.host if request.client else "",
    )
    await db.delete(suite)
    await db.commit()


@router.get("/runs", response_model=list[SuiteRunRead])
async def list_suite_runs(
    project_id: uuid.UUID = Query(...),
    limit: int = Query(default=40, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[SuiteRunRead]:
    await require_project_access(project_id, current_user)
    rows = list(
        (
            await db.scalars(
                select(SuiteRun)
                .where(SuiteRun.project_id == project_id)
                .order_by(SuiteRun.created_at.desc())
                .limit(limit)
            )
        ).all()
    )
    return await _serialize_suite_runs(db, rows)


@router.get("/runs/{suite_run_id}", response_model=SuiteRunRead)
async def get_suite_run(
    suite_run_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SuiteRunRead:
    sr = await db.get(SuiteRun, suite_run_id)
    if not sr:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Suite run not found")
    await require_project_access(sr.project_id, current_user)
    return (await _serialize_suite_runs(db, [sr]))[0]


@router.post("/{suite_id}/run", response_model=SuiteRunRead, status_code=status.HTTP_202_ACCEPTED)
async def trigger_suite_run(
    suite_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SuiteRunRead:
    suite = await db.scalar(select(TestSuite).options(selectinload(TestSuite.items)).where(TestSuite.id == suite_id))
    if not suite:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test suite not found")
    await require_project_access(suite.project_id, current_user, "tests.execute")

    suite_run = SuiteRun(
        project_id=suite.project_id,
        suite_id=suite.id,
        execution_mode=suite.execution_mode,
        status="QUEUED",
        total_tests=len(suite.items),
        executed_by=current_user.id,
    )
    db.add(suite_run)
    await db.flush()

    children = prepare_suite_run_children(suite=suite, suite_run=suite_run, executed_by=current_user.id)
    for child in children:
        db.add(child)
    await db.flush()

    await record_audit_event(
        db,
        action="test_suite.run",
        resource_type="suite_run",
        resource_id=str(suite_run.id),
        user_id=current_user.id,
        actor_email=current_user.email,
        project_id=suite.project_id,
        details={"suite_id": str(suite.id), "name": suite.name, "mode": suite.execution_mode},
        ip_address=request.client.host if request.client else "",
    )
    await db.commit()
    await db.refresh(suite_run)

    sr_id_str = str(suite_run.id)
    if has_active_celery_worker():
        dispatch_suite_celery_workflow(
            suite_run_id=sr_id_str,
            run_ids=[str(c.id) for c in children],
            execution_mode=suite.execution_mode,
            stop_on_failure=bool(suite.stop_on_failure),
        )
    else:
        bound_engine = db.get_bind()
        session_factory = (
            async_sessionmaker(AsyncEngine(bound_engine), expire_on_commit=False, class_=AsyncSession)
            if bound_engine is not None
            else AsyncSessionLocal
        )
        background_tasks.add_task(execute_suite_run_with_factory, sr_id_str, session_factory)

    return (await _serialize_suite_runs(db, [suite_run]))[0]


@router.post("/runs/{suite_run_id}/cancel", response_model=SuiteRunRead)
async def cancel_suite_run(
    suite_run_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SuiteRunRead:
    """Cancel an active SuiteRun: interrupts running child runs and skips remaining queued items."""
    sr = await db.get(SuiteRun, suite_run_id)
    if not sr:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Suite run not found")
    await require_project_access(sr.project_id, current_user, "tests.execute")

    if sr.status in ("QUEUED", "RUNNING"):
        request_cancel(str(sr.id))
        now = datetime.now(timezone.utc)
        children = list((await db.scalars(select(TestRun).where(TestRun.suite_run_id == sr.id))).all())
        for child in children:
            if child.status == "RUNNING":
                request_cancel(str(child.id))
                child.status = "CANCELLED"
                child.current_stage = "Cancelled by user"
                child.error_message = ""
                child.completed_at = now
                progress_hub.publish_sync(
                    str(child.id),
                    {
                        "run_id": str(child.id),
                        "status": "CANCELLED",
                        "progress_pct": child.progress_pct,
                        "current_stage": "Cancelled by user",
                        "match_accuracy_pct": None,
                        "error_message": "",
                    },
                )
            elif child.status == "QUEUED":
                request_cancel(str(child.id))
                child.status = "SKIPPED"
                child.progress_pct = 100
                child.current_stage = "Skipped (Suite Cancelled)"
                child.completed_at = now

        sr.status = "CANCELLED"
        sr.passed_tests = sum(1 for c in children if c.status == "PASS")
        sr.failed_tests = sum(1 for c in children if c.status in ("FAIL", "ERROR"))
        sr.skipped_tests = sum(1 for c in children if c.status == "SKIPPED")
        sr.completed_at = now
        if sr.started_at:
            start_dt = sr.started_at if sr.started_at.tzinfo else sr.started_at.replace(tzinfo=timezone.utc)
            sr.duration_ms = max(0, int((now - start_dt).total_seconds() * 1000))

        await record_audit_event(
            db,
            action="run.cancelled",
            resource_type="suite_run",
            resource_id=str(sr.id),
            user_id=current_user.id,
            actor_email=current_user.email,
            project_id=sr.project_id,
            details={"suite_id": str(sr.suite_id)},
            ip_address=request.client.host if request.client else "",
        )
        await db.commit()

    serialized = (await _serialize_suite_runs(db, [sr]))[0]
    progress_hub.publish_sync(
        suite_progress_channel(str(sr.id)),
        {
            "suite_run_id": str(sr.id),
            "status": serialized.status,
            "execution_mode": serialized.execution_mode,
            "total_tests": serialized.total_tests,
            "passed_tests": serialized.passed_tests,
            "failed_tests": serialized.failed_tests,
            "skipped_tests": serialized.skipped_tests,
            "completed_tests": serialized.passed_tests + serialized.failed_tests + serialized.skipped_tests,
            "items": [
                {
                    "test_run_id": str(it.id),
                    "test_case_id": str(it.test_case_id),
                    "test_case_name": it.test_case_name,
                    "status": it.status,
                    "progress_pct": it.progress_pct,
                    "match_accuracy_pct": it.match_accuracy_pct,
                }
                for it in serialized.test_runs
            ],
        },
    )
    return serialized


@router.websocket("/runs/{suite_run_id}/ws")
async def stream_suite_run_progress(
    websocket: WebSocket,
    suite_run_id: uuid.UUID,
    token: str = Query(default=""),
    db: AsyncSession = Depends(get_db),
) -> None:
    try:
        payload = decode_access_token(token)
        user_id = uuid.UUID(str(payload.get("sub")))
    except Exception:
        await websocket.close(code=4401)
        return

    user = await db.get(User, user_id)
    sr = await db.get(SuiteRun, suite_run_id)
    if not user or not user.is_active or not sr:
        await websocket.close(code=4404)
        return

    if not user.is_superadmin:
        member = await db.scalar(
            select(ProjectMember).where(
                ProjectMember.project_id == sr.project_id,
                ProjectMember.user_id == user.id,
            )
        )
        if not member:
            await websocket.close(code=4403)
            return

    await websocket.accept()
    channel = suite_progress_channel(str(suite_run_id))
    queue = progress_hub.subscribe(channel)
    try:
        initial = (await _serialize_suite_runs(db, [sr]))[0]
        await websocket.send_text(
            json.dumps(
                {
                    "suite_run_id": str(sr.id),
                    "status": initial.status,
                    "execution_mode": initial.execution_mode,
                    "total_tests": initial.total_tests,
                    "passed_tests": initial.passed_tests,
                    "failed_tests": initial.failed_tests,
                    "skipped_tests": initial.skipped_tests,
                    "completed_tests": initial.passed_tests + initial.failed_tests + initial.skipped_tests,
                    "items": [
                        {
                            "test_run_id": str(it.id),
                            "test_case_id": str(it.test_case_id),
                            "test_case_name": it.test_case_name,
                            "status": it.status,
                            "progress_pct": it.progress_pct,
                            "match_accuracy_pct": it.match_accuracy_pct,
                        }
                        for it in initial.test_runs
                    ],
                }
            )
        )
        if sr.status in ("PASS", "FAIL", "ERROR", "CANCELLED"):
            return

        while True:
            try:
                msg = await asyncio.wait_for(queue.get(), timeout=1.5)
                await websocket.send_text(json.dumps(msg))
                if msg.get("status") in ("PASS", "FAIL", "ERROR", "CANCELLED"):
                    break
            except asyncio.TimeoutError:
                await db.expire_all()
                fresh = await db.get(SuiteRun, suite_run_id)
                if fresh and fresh.status in ("PASS", "FAIL", "ERROR", "CANCELLED"):
                    snap = (await _serialize_suite_runs(db, [fresh]))[0]
                    await websocket.send_text(
                        json.dumps(
                            {
                                "suite_run_id": str(fresh.id),
                                "status": snap.status,
                                "execution_mode": snap.execution_mode,
                                "total_tests": snap.total_tests,
                                "passed_tests": snap.passed_tests,
                                "failed_tests": snap.failed_tests,
                                "skipped_tests": snap.skipped_tests,
                                "completed_tests": snap.passed_tests + snap.failed_tests + snap.skipped_tests,
                                "items": [
                                    {
                                        "test_run_id": str(it.id),
                                        "test_case_id": str(it.test_case_id),
                                        "test_case_name": it.test_case_name,
                                        "status": it.status,
                                        "progress_pct": it.progress_pct,
                                        "match_accuracy_pct": it.match_accuracy_pct,
                                    }
                                    for it in snap.test_runs
                                ],
                            }
                        )
                    )
                    break
    except WebSocketDisconnect:
        pass
    finally:
        progress_hub.unsubscribe(channel, queue)
