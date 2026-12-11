# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_project_access
from app.db.session import get_db
from app.engine.mapping_parser import MappingParserError, generate_mapping_template, parse_mapping_document
from app.models.connection import ProjectConnection
from app.models.test_case import TestCase
from app.models.user import User
from app.schemas import MappingParseResponse, TestCaseCreate, TestCaseRead, TestCaseUpdate
from app.services.audit import record_audit_event

router = APIRouter(prefix="/api/v1/test-cases", tags=["test-cases"])


@router.get("/mapping-template")
async def download_mapping_template(
    format: str = Query(default="csv", pattern="^(csv|xlsx)$"),
    current_user: User = Depends(get_current_user),
) -> Response:
    content, media_type, filename = generate_mapping_template(format)
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/parse-mapping", response_model=MappingParseResponse)
async def parse_mapping_file(
    project_id: uuid.UUID = Query(...),
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
) -> MappingParseResponse:
    await require_project_access(project_id, current_user, "tests.crud")
    raw = await file.read(10 * 1024 * 1024 + 1)
    if len(raw) > 10 * 1024 * 1024:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Mapping document exceeds 10 MB limit")
    try:
        parsed = parse_mapping_document(file.filename or "mapping.csv", raw)
        return MappingParseResponse(**parsed)
    except MappingParserError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


async def _ensure_connection_mapped(db: AsyncSession, project_id: uuid.UUID, conn_id: uuid.UUID, role_label: str) -> None:
    mapped = await db.scalar(
        select(ProjectConnection).where(
            ProjectConnection.project_id == project_id,
            ProjectConnection.connection_id == conn_id,
        )
    )
    if not mapped:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{role_label} connection is not mapped to this project",
        )


@router.get("", response_model=list[TestCaseRead])
async def list_test_cases(
    project_id: uuid.UUID = Query(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[TestCase]:
    await require_project_access(project_id, current_user)
    rows = (
        await db.scalars(
            select(TestCase).where(TestCase.project_id == project_id).order_by(TestCase.created_at.desc())
        )
    ).all()
    return list(rows)


@router.post("", response_model=TestCaseRead, status_code=status.HTTP_201_CREATED)
async def create_test_case(
    payload: TestCaseCreate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TestCase:
    await require_project_access(payload.project_id, current_user, "tests.crud")
    await _ensure_connection_mapped(db, payload.project_id, payload.source_connection_id, "Source")
    if payload.test_type == "RECONCILIATION":
        if not payload.target_connection_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="target_connection_id is required for RECONCILIATION")
        await _ensure_connection_mapped(db, payload.project_id, payload.target_connection_id, "Target")
        if not payload.primary_keys_json:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="primary_keys_json is required for RECONCILIATION")

    tc = TestCase(
        project_id=payload.project_id,
        name=payload.name.strip(),
        description=payload.description,
        test_type=payload.test_type,
        source_connection_id=payload.source_connection_id,
        source_config_json=payload.source_config_json,
        target_connection_id=payload.target_connection_id,
        target_config_json=payload.target_config_json,
        column_mappings_json=payload.column_mappings_json,
        primary_keys_json=payload.primary_keys_json,
        validations_json=payload.validations_json,
        dq_rules_json=payload.dq_rules_json,
        alm_config_json=payload.alm_config_json,
        notification_emails_json=payload.notification_emails_json,
        schedule_config_json=payload.schedule_config_json,
        created_by=current_user.id,
    )
    db.add(tc)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A test case with this name already exists in the project")

    await record_audit_event(
        db,
        action="test_case.create",
        resource_type="test_case",
        resource_id=str(tc.id),
        user_id=current_user.id,
        actor_email=current_user.email,
        project_id=tc.project_id,
        details={"name": tc.name, "test_type": tc.test_type},
        ip_address=request.client.host if request.client else "",
    )
    await db.commit()
    await db.refresh(tc)
    return tc


@router.get("/{test_case_id}", response_model=TestCaseRead)
async def get_test_case(
    test_case_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TestCase:
    tc = await db.get(TestCase, test_case_id)
    if not tc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test case not found")
    await require_project_access(tc.project_id, current_user)
    return tc


@router.patch("/{test_case_id}", response_model=TestCaseRead)
async def update_test_case(
    test_case_id: uuid.UUID,
    payload: TestCaseUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TestCase:
    tc = await db.get(TestCase, test_case_id)
    if not tc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test case not found")
    await require_project_access(tc.project_id, current_user, "tests.crud")

    data = payload.model_dump(exclude_unset=True)
    if "source_connection_id" in data and data["source_connection_id"]:
        await _ensure_connection_mapped(db, tc.project_id, data["source_connection_id"], "Source")
    if "target_connection_id" in data and data["target_connection_id"]:
        await _ensure_connection_mapped(db, tc.project_id, data["target_connection_id"], "Target")

    for k, v in data.items():
        setattr(tc, k, v.strip() if isinstance(v, str) and k == "name" else v)

    await record_audit_event(
        db,
        action="test_case.update",
        resource_type="test_case",
        resource_id=str(tc.id),
        user_id=current_user.id,
        actor_email=current_user.email,
        project_id=tc.project_id,
        details={"name": tc.name},
        ip_address=request.client.host if request.client else "",
    )
    await db.commit()
    await db.refresh(tc)
    return tc


@router.delete("/{test_case_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_test_case(
    test_case_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    tc = await db.get(TestCase, test_case_id)
    if not tc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test case not found")
    await require_project_access(tc.project_id, current_user, "tests.crud")

    await record_audit_event(
        db,
        action="test_case.delete",
        resource_type="test_case",
        resource_id=str(tc.id),
        user_id=current_user.id,
        actor_email=current_user.email,
        project_id=tc.project_id,
        details={"name": tc.name},
        ip_address=request.client.host if request.client else "",
    )
    await db.delete(tc)
    await db.commit()
