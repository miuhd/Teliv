"""Milestone 6 test_suites, test_suite_items, suite_runs, and schedules tables.

Revision ID: 0005_m6_suites_and_schedules
Revises: 0004_m4_wizard_fields
Create Date: 2026-12-08
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0005_m6_suites_and_schedules"
down_revision = "0004_m4_wizard_fields"
branch_labels = None
depends_on = None


def upgrade() -> None:
    json_type = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")

    op.create_table(
        "test_suites",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("project_id", sa.Uuid(as_uuid=True), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("execution_mode", sa.String(20), nullable=False, server_default="PARALLEL"),
        sa.Column("stop_on_failure", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("notification_emails_json", json_type, nullable=False),
        sa.Column("created_by", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "name", name="uq_test_suite_project_name"),
    )
    op.create_index("ix_test_suites_project_id", "test_suites", ["project_id"])
    op.create_index("ix_test_suites_name", "test_suites", ["name"])

    op.create_table(
        "test_suite_items",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("suite_id", sa.Uuid(as_uuid=True), sa.ForeignKey("test_suites.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "test_case_id", sa.Uuid(as_uuid=True), sa.ForeignKey("test_cases.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("suite_id", "test_case_id", name="uq_suite_item_case"),
    )
    op.create_index("ix_test_suite_items_suite_id", "test_suite_items", ["suite_id"])
    op.create_index("ix_test_suite_items_test_case_id", "test_suite_items", ["test_case_id"])

    op.create_table(
        "suite_runs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("project_id", sa.Uuid(as_uuid=True), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("suite_id", sa.Uuid(as_uuid=True), sa.ForeignKey("test_suites.id", ondelete="CASCADE"), nullable=False),
        sa.Column("execution_mode", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="QUEUED"),
        sa.Column("total_tests", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("passed_tests", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_tests", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("skipped_tests", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("executed_by", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_suite_runs_project_id", "suite_runs", ["project_id"])
    op.create_index("ix_suite_runs_suite_id", "suite_runs", ["suite_id"])
    op.create_index("ix_suite_runs_status", "suite_runs", ["status"])
    op.create_index("ix_suite_runs_created_at", "suite_runs", ["created_at"])

    # Link test_runs.suite_run_id -> suite_runs.id safely across SQLite and PostgreSQL
    with op.batch_alter_table("test_runs") as batch_op:
        batch_op.create_foreign_key(
            "fk_test_runs_suite_run_id",
            "suite_runs",
            ["suite_run_id"],
            ["id"],
            ondelete="SET NULL",
        )

    op.create_table(
        "schedules",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("project_id", sa.Uuid(as_uuid=True), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("target_type", sa.String(20), nullable=False),
        sa.Column("target_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("frequency", sa.String(20), nullable=False),
        sa.Column("run_time", sa.String(5), nullable=False),
        sa.Column("day_of_week", sa.Integer(), nullable=True),
        sa.Column("timezone", sa.String(64), nullable=False, server_default="UTC"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("notification_emails_json", json_type, nullable=False),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_schedules_project_id", "schedules", ["project_id"])
    op.create_index("ix_schedules_name", "schedules", ["name"])
    op.create_index("ix_schedules_target_id", "schedules", ["target_id"])
    op.create_index("ix_schedules_is_active", "schedules", ["is_active"])
    op.create_index("ix_schedules_next_run_at", "schedules", ["next_run_at"])


def downgrade() -> None:
    op.drop_table("schedules")
    with op.batch_alter_table("test_runs") as batch_op:
        batch_op.drop_constraint("fk_test_runs_suite_run_id", type_="foreignkey")
    op.drop_table("suite_runs")
    op.drop_table("test_suite_items")
    op.drop_table("test_suites")
