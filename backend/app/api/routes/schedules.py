# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_project_access
from app.core.mailer import sanitize_email_addresses
from app.db.session import get_db
from app.models.schedule import Schedule
from app.models.test_case import TestCase
from app.models.test_suite import TestSuite
from app.models.user import User
from app.schemas import ScheduleCreate, ScheduleRead, ScheduleUpdate
from app.services.audit import record_audit_event
from app.worker.scheduler import compute_next_run_at

router = APIRouter(prefix="/api/v1/schedules", tags=["schedules"])


async def _validate_schedule_target(
    db: AsyncSession,
    project_id: uuid.UUID,
    target_type: str,
    target_id: uuid.UUID,
) -> str:
    if target_type == "TEST_CASE":
        tc = await db.get(TestCase, target_id)
        if not tc or tc.project_id != project_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Target TestCase does not exist in this project",
            )
        return tc.name
    suite = await db.get(TestSuite, target_id)
    if not suite or suite.project_id != project_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Target TestSuite does not exist in this project",
        )
    return suite.name


async def _serialize_schedules(db: AsyncSession, rows: list[Schedule]) -> list[ScheduleRead]:
    if not rows:
        return []
    tc_ids = [r.target_id for r in rows if r.target_type == "TEST_CASE"]
    suite_ids = [r.target_id for r in rows if r.target_type == "TEST_SUITE"]
    tc_map: dict[uuid.UUID, str] = {}
    suite_map: dict[uuid.UUID, str] = {}
    if tc_ids:
        tcs = (await db.scalars(select(TestCase).where(TestCase.id.in_(tc_ids)))).all()
        tc_map = {t.id: t.name for t in tcs}
    if suite_ids:
        suites = (await db.scalars(select(TestSuite).where(TestSuite.id.in_(suite_ids)))).all()
        suite_map = {s.id: s.name for s in suites}

    out: list[ScheduleRead] = []
    for r in rows:
        target_name = tc_map.get(r.target_id, "") if r.target_type == "TEST_CASE" else suite_map.get(r.target_id, "")
        out.append(
            ScheduleRead(
                id=r.id,
                project_id=r.project_id,
                name=r.name,
                target_type=r.target_type,
                target_id=r.target_id,
                target_name=target_name,
                frequency=r.frequency,
                run_time=r.run_time,
                day_of_week=r.day_of_week,
                timezone=r.timezone,
                is_active=r.is_active,
                notification_emails_json=list(r.notification_emails_json or []),
                next_run_at=r.next_run_at,
                last_run_at=r.last_run_at,
                created_by=r.created_by,
                created_at=r.created_at,
                updated_at=r.updated_at,
            )
        )
    return out


@router.get("", response_model=list[ScheduleRead])
async def list_schedules(
    project_id: uuid.UUID = Query(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ScheduleRead]:
    await require_project_access(project_id, current_user)
    rows = list(
        (
            await db.scalars(
                select(Schedule).where(Schedule.project_id == project_id).order_by(Schedule.created_at.desc())
            )
        ).all()
    )
    return await _serialize_schedules(db, rows)


@router.post("", response_model=ScheduleRead, status_code=status.HTTP_201_CREATED)
async def create_schedule(
    payload: ScheduleCreate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ScheduleRead:
    await require_project_access(payload.project_id, current_user, "suites.schedule")
    await _validate_schedule_target(db, payload.project_id, payload.target_type, payload.target_id)

    valid_emails, rejected = sanitize_email_addresses(payload.notification_emails_json)
    if rejected:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid notification email address(es): {', '.join(rejected)}",
        )

    try:
        next_run = (
            compute_next_run_at(
                payload.frequency,
                payload.run_time,
                payload.day_of_week,
                payload.timezone,
                from_dt=datetime.now(timezone.utc),
            )
            if payload.is_active
            else None
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    sched = Schedule(
        project_id=payload.project_id,
        name=payload.name.strip(),
        target_type=payload.target_type,
        target_id=payload.target_id,
        frequency=payload.frequency,
        run_time=payload.run_time,
        day_of_week=payload.day_of_week if payload.frequency == "WEEKLY" else None,
        timezone=payload.timezone.strip(),
        is_active=bool(payload.is_active),
        notification_emails_json=valid_emails,
        next_run_at=next_run,
        created_by=current_user.id,
    )
    db.add(sched)
    await db.flush()

    await record_audit_event(
        db,
        action="schedule.create",
        resource_type="schedule",
        resource_id=str(sched.id),
        user_id=current_user.id,
        actor_email=current_user.email,
        project_id=sched.project_id,
        details={"name": sched.name, "frequency": sched.frequency, "target_type": sched.target_type},
        ip_address=request.client.host if request.client else "",
    )
    await db.commit()
    await db.refresh(sched)
    return (await _serialize_schedules(db, [sched]))[0]


@router.put("/{schedule_id}", response_model=ScheduleRead)
async def update_schedule(
    schedule_id: uuid.UUID,
    payload: ScheduleUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ScheduleRead:
    sched = await db.get(Schedule, schedule_id)
    if not sched:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found")
    await require_project_access(sched.project_id, current_user, "suites.schedule")

    new_target_type = payload.target_type or sched.target_type
    new_target_id = payload.target_id or sched.target_id
    await _validate_schedule_target(db, sched.project_id, new_target_type, new_target_id)

    if payload.name is not None:
        sched.name = payload.name.strip()
    sched.target_type = new_target_type
    sched.target_id = new_target_id
    if payload.frequency is not None:
        sched.frequency = payload.frequency
    if payload.run_time is not None:
        sched.run_time = payload.run_time
    if payload.day_of_week is not None or sched.frequency != "WEEKLY":
        sched.day_of_week = payload.day_of_week if sched.frequency == "WEEKLY" else None
    if payload.timezone is not None:
        sched.timezone = payload.timezone.strip()
    if payload.is_active is not None:
        sched.is_active = bool(payload.is_active)
    if payload.notification_emails_json is not None:
        valid_emails, rejected = sanitize_email_addresses(payload.notification_emails_json)
        if rejected:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid notification email address(es): {', '.join(rejected)}",
            )
        sched.notification_emails_json = valid_emails

    try:
        sched.next_run_at = (
            compute_next_run_at(
                sched.frequency,
                sched.run_time,
                sched.day_of_week,
                sched.timezone,
                from_dt=datetime.now(timezone.utc),
            )
            if sched.is_active
            else None
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    await record_audit_event(
        db,
        action="schedule.update",
        resource_type="schedule",
        resource_id=str(sched.id),
        user_id=current_user.id,
        actor_email=current_user.email,
        project_id=sched.project_id,
        details={"name": sched.name, "frequency": sched.frequency, "is_active": sched.is_active},
        ip_address=request.client.host if request.client else "",
    )
    await db.commit()
    await db.refresh(sched)
    return (await _serialize_schedules(db, [sched]))[0]


@router.patch("/{schedule_id}/toggle", response_model=ScheduleRead)
async def toggle_schedule(
    schedule_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ScheduleRead:
    sched = await db.get(Schedule, schedule_id)
    if not sched:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found")
    await require_project_access(sched.project_id, current_user, "suites.schedule")

    sched.is_active = not sched.is_active
    if sched.is_active:
        sched.next_run_at = compute_next_run_at(
            sched.frequency,
            sched.run_time,
            sched.day_of_week,
            sched.timezone,
            from_dt=datetime.now(timezone.utc),
        )
    else:
        sched.next_run_at = None

    await record_audit_event(
        db,
        action="schedule.toggle",
        resource_type="schedule",
        resource_id=str(sched.id),
        user_id=current_user.id,
        actor_email=current_user.email,
        project_id=sched.project_id,
        details={"is_active": sched.is_active},
        ip_address=request.client.host if request.client else "",
    )
    await db.commit()
    await db.refresh(sched)
    return (await _serialize_schedules(db, [sched]))[0]


@router.delete("/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_schedule(
    schedule_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    sched = await db.get(Schedule, schedule_id)
    if not sched:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found")
    await require_project_access(sched.project_id, current_user, "suites.schedule")

    await record_audit_event(
        db,
        action="schedule.delete",
        resource_type="schedule",
        resource_id=str(sched.id),
        user_id=current_user.id,
        actor_email=current_user.email,
        project_id=sched.project_id,
        details={"name": sched.name},
        ip_address=request.client.host if request.client else "",
    )
    await db.delete(sched)
    await db.commit()
