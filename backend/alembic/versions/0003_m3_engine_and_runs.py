"""Milestone 3 test_cases and test_runs tables.

Revision ID: 0003_m3_engine_and_runs
Revises: 0002_m2_connections
Create Date: 2026-12-06
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003_m3_engine_and_runs"
down_revision = "0002_m2_connections"
branch_labels = None
depends_on = None


def upgrade() -> None:
    json_type = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")

    op.create_table(
        "test_cases",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("project_id", sa.Uuid(as_uuid=True), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("test_type", sa.String(30), nullable=False),
        sa.Column("source_connection_id", sa.Uuid(as_uuid=True), sa.ForeignKey("connections.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("source_config_json", json_type, nullable=False),
        sa.Column("target_connection_id", sa.Uuid(as_uuid=True), sa.ForeignKey("connections.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("target_config_json", json_type, nullable=False),
        sa.Column("column_mappings_json", json_type, nullable=False),
        sa.Column("primary_keys_json", json_type, nullable=False),
        sa.Column("validations_json", json_type, nullable=False),
        sa.Column("dq_rules_json", json_type, nullable=False),
        sa.Column("alm_config_json", json_type, nullable=False),
        sa.Column("notification_emails_json", json_type, nullable=False),
        sa.Column("created_by", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "name", name="uq_test_case_project_name"),
    )
    op.create_index("ix_test_cases_project_id", "test_cases", ["project_id"])
    op.create_index("ix_test_cases_name", "test_cases", ["name"])
    op.create_index("ix_test_cases_test_type", "test_cases", ["test_type"])

    op.create_table(
        "test_runs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("project_id", sa.Uuid(as_uuid=True), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("test_case_id", sa.Uuid(as_uuid=True), sa.ForeignKey("test_cases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("suite_run_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="QUEUED"),
        sa.Column("progress_pct", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("current_stage", sa.String(255), nullable=False, server_default="Queued"),
        sa.Column("match_accuracy_pct", sa.Float(), nullable=True),
        sa.Column("summary_metrics_json", json_type, nullable=False),
        sa.Column("evidence_dir", sa.String(500), nullable=False, server_default=""),
        sa.Column("error_message", sa.Text(), nullable=False, server_default=""),
        sa.Column("executed_by", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_test_runs_project_id", "test_runs", ["project_id"])
    op.create_index("ix_test_runs_test_case_id", "test_runs", ["test_case_id"])
    op.create_index("ix_test_runs_suite_run_id", "test_runs", ["suite_run_id"])
    op.create_index("ix_test_runs_status", "test_runs", ["status"])
    op.create_index("ix_test_runs_created_at", "test_runs", ["created_at"])


def downgrade() -> None:
    op.drop_table("test_runs")
    op.drop_table("test_cases")
