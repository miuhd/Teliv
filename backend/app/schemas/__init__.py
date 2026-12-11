# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1)


class ProjectMembershipBrief(BaseModel):
    project_id: uuid.UUID
    project_name: str
    project_slug: str
    role_id: uuid.UUID
    role_name: str
    permissions: dict[str, bool]


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    full_name: str
    is_superadmin: bool
    is_active: bool
    created_at: datetime


class UserWithMemberships(UserRead):
    memberships: list[ProjectMembershipBrief] = []


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserWithMemberships


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=150)
    password: str = Field(min_length=8, max_length=128)
    is_superadmin: bool = False
    project_id: uuid.UUID | None = None
    role_id: uuid.UUID | None = None


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=150)
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)


class RoleCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    description: str = Field(default="", max_length=500)
    permissions: dict[str, bool] = Field(default_factory=dict)


class RoleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    permissions: dict[str, bool] | None = None


class RoleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str
    is_system: bool
    permissions: dict[str, bool]
    created_at: datetime


class ProjectCreate(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    slug: str | None = Field(default=None, min_length=2, max_length=150)
    description: str = Field(default="", max_length=500)
    default_alert_emails: list[EmailStr] = Field(default_factory=list)


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = Field(default=None, max_length=500)
    default_alert_emails: list[EmailStr] | None = None
    is_active: bool | None = None


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    description: str
    default_alert_emails: list[str]
    is_active: bool
    created_at: datetime


class ProjectMemberAssign(BaseModel):
    user_id: uuid.UUID
    role_id: uuid.UUID


class ProjectMemberRead(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    user_id: uuid.UUID
    user_email: EmailStr
    user_full_name: str
    role_id: uuid.UUID
    role_name: str
    created_at: datetime


class AuditLogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID | None
    user_id: uuid.UUID | None
    actor_email: str
    action: str
    resource_type: str
    resource_id: str
    details: dict[str, Any]
    ip_address: str
    created_at: datetime


class AuditLogPage(BaseModel):
    total: int
    items: list[AuditLogRead]


class AnalyticsSummary(BaseModel):
    total_events: int
    active_users: int
    project_members: int
    action_breakdown: dict[str, int]
    user_activity: list[dict[str, Any]]
    timeline: list[dict[str, Any]]


class ConnectionCreate(BaseModel):
    name: str | None = Field(default=None, max_length=150)
    category: str = Field(min_length=2, max_length=50)
    connector_type: str = Field(min_length=2, max_length=60)
    config: dict[str, Any] = Field(default_factory=dict)
    secrets: dict[str, str] = Field(default_factory=dict)
    project_ids: list[uuid.UUID] = Field(default_factory=list)


class ConnectionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    config: dict[str, Any] | None = None
    secrets: dict[str, str] | None = None
    project_ids: list[uuid.UUID] | None = None


class ConnectionRead(BaseModel):
    id: uuid.UUID
    name: str
    category: str
    connector_type: str
    is_stub: bool
    config: dict[str, Any]
    secret_fields_set: list[str]
    project_ids: list[uuid.UUID]
    last_tested_at: datetime | None
    last_test_status: str
    last_test_message: str
    created_at: datetime
    updated_at: datetime


class ConnectionTestRequest(BaseModel):
    category: str
    connector_type: str
    config: dict[str, Any] = Field(default_factory=dict)
    secrets: dict[str, str] = Field(default_factory=dict)


class ConnectionTestResponse(BaseModel):
    success: bool
    is_stub: bool = False
    simulated: bool = False
    message: str
    row_count_preview: int | None = None
    available_tables: list[str] = Field(default_factory=list)
    columns: list[dict[str, str]] = Field(default_factory=list)
    sample_rows: list[dict[str, Any]] = Field(default_factory=list)


class ProjectConnectionSync(BaseModel):
    connection_ids: list[uuid.UUID]


# --- Milestone 3: TestCases & TestRuns ---
class TestCaseCreate(BaseModel):
    project_id: uuid.UUID
    name: str = Field(min_length=2, max_length=200)
    description: str = ""
    test_type: str = Field(pattern="^(RECONCILIATION|DATA_QUALITY)$")
    source_connection_id: uuid.UUID
    source_config_json: dict[str, Any] = Field(default_factory=dict)
    target_connection_id: uuid.UUID | None = None
    target_config_json: dict[str, Any] = Field(default_factory=dict)
    column_mappings_json: list[dict[str, Any]] = Field(default_factory=list)
    primary_keys_json: list[Any] = Field(default_factory=list)
    validations_json: dict[str, bool] = Field(
        default_factory=lambda: {
            "count": True,
            "unique": True,
            "duplicates": True,
            "orphans": True,
            "mismatch": True,
            "null": True,
        }
    )
    dq_rules_json: list[dict[str, Any]] = Field(default_factory=list)
    alm_config_json: dict[str, Any] = Field(default_factory=dict)
    notification_emails_json: list[str] = Field(default_factory=list)
    schedule_config_json: dict[str, Any] = Field(
        default_factory=lambda: {"frequency": "NONE", "time": "", "day_of_week": "", "timezone": "UTC"}
    )


class TestCaseUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = None
    source_connection_id: uuid.UUID | None = None
    source_config_json: dict[str, Any] | None = None
    target_connection_id: uuid.UUID | None = None
    target_config_json: dict[str, Any] | None = None
    column_mappings_json: list[dict[str, Any]] | None = None
    primary_keys_json: list[Any] | None = None
    validations_json: dict[str, bool] | None = None
    dq_rules_json: list[dict[str, Any]] | None = None
    alm_config_json: dict[str, Any] | None = None
    notification_emails_json: list[str] | None = None
    schedule_config_json: dict[str, Any] | None = None


class TestCaseRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    description: str
    test_type: str
    source_connection_id: uuid.UUID
    source_config_json: dict[str, Any]
    target_connection_id: uuid.UUID | None
    target_config_json: dict[str, Any]
    column_mappings_json: list[dict[str, Any]]
    primary_keys_json: list[Any]
    validations_json: dict[str, bool]
    dq_rules_json: list[dict[str, Any]]
    alm_config_json: dict[str, Any]
    notification_emails_json: list[str]
    schedule_config_json: dict[str, Any]
    created_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class TestRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    test_case_id: uuid.UUID
    suite_run_id: uuid.UUID | None
    status: str
    progress_pct: int
    current_stage: str
    match_accuracy_pct: float | None
    summary_metrics_json: dict[str, Any]
    evidence_dir: str
    error_message: str
    executed_by: uuid.UUID | None
    started_at: datetime | None
    completed_at: datetime | None
    duration_ms: int | None
    created_at: datetime
    # Enriched metadata for Run History (populated by runs API)
    test_case_name: str = ""
    test_type: str = "RECONCILIATION"
    source_dataset: str = ""
    target_dataset: str = ""
    executed_by_email: str = ""


class ArtifactSummary(BaseModel):
    artifact: str
    row_count: int


class TestRunDetailRead(TestRunRead):
    alm_config_json: dict[str, Any] = Field(default_factory=dict)
    validations_json: dict[str, bool] = Field(default_factory=dict)
    primary_keys_json: list[Any] = Field(default_factory=list)
    available_artifacts: list[ArtifactSummary] = Field(default_factory=list)


class AlmUploadRequest(BaseModel):
    connection_id: uuid.UUID
    ticket_id: str = Field(min_length=1, max_length=100)
    report_format: Literal["pdf", "xlsx"] = "pdf"


class AlmUploadResponse(BaseModel):
    uploaded: bool
    ticket_id: str
    filename: str
    comment_posted: bool = False
    simulated: bool = False
    url: str = ""
    message: str = ""


class EvidencePageResponse(BaseModel):
    artifact: str
    total_rows: int
    offset: int
    limit: int
    columns: list[str]
    rows: list[dict[str, Any]]


# --- Milestone 4: Wizard, Mapping Parser & ALM Ticket Verification ---
class MappingParseResponse(BaseModel):
    column_mappings: list[dict[str, Any]]
    primary_keys: list[str]
    warnings: list[str]


class TicketVerifyRequest(BaseModel):
    ticket_id: str = Field(min_length=1, max_length=100)


class TicketVerifyResponse(BaseModel):
    verified: bool
    ticket_id: str
    title: str = ""
    status: str = ""
    url: str = ""
    simulated: bool = False
    message: str = ""


class ConnectionColumnInfo(BaseModel):
    name: str
    type: str
    is_primary_key: bool = False


class ConnectionColumnsResponse(BaseModel):
    columns: list[ConnectionColumnInfo]
    primary_keys: list[str]


# --- Milestone 6: Test Suites, Schedules & Live Overview ---
class TestSuiteItemRead(BaseModel):
    id: uuid.UUID
    test_case_id: uuid.UUID
    sort_order: int
    test_case_name: str = ""
    test_type: str = "RECONCILIATION"


class TestSuiteCreate(BaseModel):
    project_id: uuid.UUID
    name: str = Field(min_length=2, max_length=200)
    description: str = ""
    execution_mode: Literal["PARALLEL", "SEQUENTIAL"] = "PARALLEL"
    stop_on_failure: bool = False
    notification_emails_json: list[str] = Field(default_factory=list)
    test_case_ids: list[uuid.UUID] = Field(min_length=1)


class TestSuiteUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = None
    execution_mode: Literal["PARALLEL", "SEQUENTIAL"] | None = None
    stop_on_failure: bool | None = None
    notification_emails_json: list[str] | None = None
    test_case_ids: list[uuid.UUID] | None = Field(default=None, min_length=1)


class SuiteRunChildRead(BaseModel):
    id: uuid.UUID
    test_case_id: uuid.UUID
    test_case_name: str = ""
    test_type: str = "RECONCILIATION"
    status: str
    progress_pct: int
    match_accuracy_pct: float | None = None
    duration_ms: int | None = None


class SuiteRunRead(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    suite_id: uuid.UUID
    suite_name: str = ""
    execution_mode: str
    status: str
    total_tests: int
    passed_tests: int
    failed_tests: int
    skipped_tests: int
    executed_by: uuid.UUID | None
    executed_by_email: str = ""
    started_at: datetime | None
    completed_at: datetime | None
    duration_ms: int | None
    created_at: datetime
    test_runs: list[SuiteRunChildRead] = Field(default_factory=list)


class TestSuiteRead(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    description: str
    execution_mode: str
    stop_on_failure: bool
    notification_emails_json: list[str]
    items: list[TestSuiteItemRead] = Field(default_factory=list)
    last_run: SuiteRunRead | None = None
    created_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class ScheduleCreate(BaseModel):
    project_id: uuid.UUID
    name: str = Field(min_length=2, max_length=200)
    target_type: Literal["TEST_CASE", "TEST_SUITE"]
    target_id: uuid.UUID
    frequency: Literal["ONCE", "DAILY", "WEEKLY"]
    run_time: str = Field(pattern=r"^\d{2}:\d{2}$")
    day_of_week: int | None = Field(default=None, ge=0, le=6)
    timezone: str = Field(default="UTC", min_length=2, max_length=64)
    notification_emails_json: list[str] = Field(default_factory=list)
    is_active: bool = True


class ScheduleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    target_type: Literal["TEST_CASE", "TEST_SUITE"] | None = None
    target_id: uuid.UUID | None = None
    frequency: Literal["ONCE", "DAILY", "WEEKLY"] | None = None
    run_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    day_of_week: int | None = Field(default=None, ge=0, le=6)
    timezone: str | None = Field(default=None, min_length=2, max_length=64)
    notification_emails_json: list[str] | None = None
    is_active: bool | None = None


class ScheduleRead(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    target_type: str
    target_id: uuid.UUID
    target_name: str = ""
    frequency: str
    run_time: str
    day_of_week: int | None
    timezone: str
    is_active: bool
    notification_emails_json: list[str]
    next_run_at: datetime | None
    last_run_at: datetime | None
    created_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class ProjectOverviewResponse(BaseModel):
    total_runs: int
    pass_rate_pct: float | None
    active_suites: int
    active_schedules: int
    recent_runs: list[TestRunRead] = Field(default_factory=list)


class ChunkUploadInitRequest(BaseModel):
    project_id: uuid.UUID
    filename: str = Field(min_length=1, max_length=255)
    total_size_bytes: int = Field(ge=0)
    total_chunks: int = Field(ge=1)


class ChunkUploadInitResponse(BaseModel):
    upload_id: str
    filename: str
    chunk_size_bytes: int


class ChunkUploadChunkResponse(BaseModel):
    upload_id: str
    chunk_index: int
    bytes_written: int


class ChunkUploadCompleteRequest(BaseModel):
    upload_id: str = Field(min_length=32, max_length=32)


class ChunkUploadCompleteResponse(BaseModel):
    file_path: str
    filename: str
    size_bytes: int


class LocalFileItem(BaseModel):
    file_path: str
    name: str
    size_bytes: int
    size_human: str
    directory: str


class ActiveRunItem(BaseModel):
    id: uuid.UUID
    kind: Literal["TEST_RUN", "SUITE_RUN"] = "TEST_RUN"
    test_case_name: str
    test_type: str
    status: str
    progress_pct: int
    current_stage: str
    started_at: datetime | None = None
    created_at: datetime
    suite_run_id: uuid.UUID | None = None


class ActiveRunsResponse(BaseModel):
    items: list[ActiveRunItem] = Field(default_factory=list)



