import io
import uuid
from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings


async def _login(client: AsyncClient, email: str, password: str) -> str:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


async def _setup_m6_project_and_tests(client: AsyncClient, admin_headers: dict[str, str], project_id: str) -> dict:
    pass_src_csv = b"id,name,amt\n1,alice,100\n2,bob,200\n"
    pass_tgt_csv = b"id,name,amt\n1,alice,100\n2,bob,200\n"
    fail_dq_csv = b"id,name,amt\n1,alice,100\n2,,200\n"

    up1 = await client.post(
        "/api/v1/connections/upload",
        headers=admin_headers,
        files={"file": ("m6_pass_src.csv", io.BytesIO(pass_src_csv), "text/csv")},
    )
    up2 = await client.post(
        "/api/v1/connections/upload",
        headers=admin_headers,
        files={"file": ("m6_pass_tgt.csv", io.BytesIO(pass_tgt_csv), "text/csv")},
    )
    up3 = await client.post(
        "/api/v1/connections/upload",
        headers=admin_headers,
        files={"file": ("m6_fail_dq.csv", io.BytesIO(fail_dq_csv), "text/csv")},
    )
    assert up1.status_code == 200 and up2.status_code == 200 and up3.status_code == 200

    c_src = (
        await client.post(
            "/api/v1/connections",
            headers=admin_headers,
            json={
                "name": "M6 Pass Src",
                "category": "files",
                "connector_type": "csv_txt",
                "config": {"file_path": up1.json()["file_path"], "delimiter": ",", "has_header": True},
                "project_ids": [project_id],
            },
        )
    ).json()
    c_tgt = (
        await client.post(
            "/api/v1/connections",
            headers=admin_headers,
            json={
                "name": "M6 Pass Tgt",
                "category": "files",
                "connector_type": "csv_txt",
                "config": {"file_path": up2.json()["file_path"], "delimiter": ",", "has_header": True},
                "project_ids": [project_id],
            },
        )
    ).json()
    c_dq_bad = (
        await client.post(
            "/api/v1/connections",
            headers=admin_headers,
            json={
                "name": "M6 Fail DQ Src",
                "category": "files",
                "connector_type": "csv_txt",
                "config": {"file_path": up3.json()["file_path"], "delimiter": ",", "has_header": True},
                "project_ids": [project_id],
            },
        )
    ).json()

    tc_pass_recon = (
        await client.post(
            "/api/v1/test-cases",
            headers=admin_headers,
            json={
                "project_id": project_id,
                "name": "M6 Recon Pass Job",
                "test_type": "RECONCILIATION",
                "source_connection_id": c_src["id"],
                "target_connection_id": c_tgt["id"],
                "primary_keys_json": ["id"],
                "column_mappings_json": [
                    {"source_col": "id", "target_col": "id"},
                    {"source_col": "name", "target_col": "name"},
                    {"source_col": "amt", "target_col": "amt"},
                ],
                "notification_emails_json": ["lead@teliv.io"],
            },
        )
    ).json()

    tc_pass_dq = (
        await client.post(
            "/api/v1/test-cases",
            headers=admin_headers,
            json={
                "project_id": project_id,
                "name": "M6 DQ Pass Job",
                "test_type": "DATA_QUALITY",
                "source_connection_id": c_src["id"],
                "dq_rules_json": [{"id": "r_pass", "column": "name", "rule_type": "NOT_NULL"}],
            },
        )
    ).json()

    tc_fail_dq = (
        await client.post(
            "/api/v1/test-cases",
            headers=admin_headers,
            json={
                "project_id": project_id,
                "name": "M6 DQ Fail Job",
                "test_type": "DATA_QUALITY",
                "source_connection_id": c_dq_bad["id"],
                "dq_rules_json": [{"id": "r_fail", "column": "name", "rule_type": "NOT_NULL"}],
            },
        )
    ).json()

    return {
        "tc_pass_recon": tc_pass_recon,
        "tc_pass_dq": tc_pass_dq,
        "tc_fail_dq": tc_fail_dq,
    }


def test_compute_next_run_at_timezones() -> None:
    from app.worker.scheduler import compute_next_run_at

    # 2026-12-08 01:00 UTC is 06:30 IST (+05:30)
    now_utc = datetime(2026, 12, 8, 1, 0, tzinfo=timezone.utc)

    # Daily at 08:00 Asia/Kolkata -> same day 02:30 UTC
    next_daily = compute_next_run_at("DAILY", "08:00", None, "Asia/Kolkata", from_dt=now_utc)
    assert next_daily == datetime(2026, 12, 8, 2, 30, tzinfo=timezone.utc)

    # Daily at 05:00 Asia/Kolkata already passed today (06:30 IST) -> next day 23:30 UTC on Dec 8
    next_daily_tomorrow = compute_next_run_at("DAILY", "05:00", None, "Asia/Kolkata", from_dt=now_utc)
    assert next_daily_tomorrow == datetime(2026, 12, 8, 23, 30, tzinfo=timezone.utc)

    # Weekly on Friday (day_of_week=4) at 09:00 America/New_York (EST = UTC-5 in December)
    # 2026-12-08 is Tuesday -> Dec 11 is Friday, 09:00 EST = 14:00 UTC
    next_weekly = compute_next_run_at("WEEKLY", "09:00", 4, "America/New_York", from_dt=now_utc)
    assert next_weekly == datetime(2026, 12, 11, 14, 0, tzinfo=timezone.utc)

    # Once at 03:00 UTC on same day
    next_once = compute_next_run_at("ONCE", "03:00", None, "UTC", from_dt=now_utc)
    assert next_once == datetime(2026, 12, 8, 3, 0, tzinfo=timezone.utc)


@pytest.mark.asyncio
async def test_m6_parallel_and_sequential_suites_and_mailer(client: AsyncClient) -> None:
    from app.core.mailer import clear_outbox, get_outbox

    clear_outbox()
    admin_token = await _login(client, settings.bootstrap_admin_email, settings.bootstrap_admin_password)
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    projects = (await client.get("/api/v1/projects", headers=admin_headers)).json()
    alpha_id = next(p["id"] for p in projects if p["slug"] == "project-alpha")
    setup = await _setup_m6_project_and_tests(client, admin_headers, alpha_id)

    # 1. Parallel suite with 2 passing tests + email notifications
    par_suite = (
        await client.post(
            "/api/v1/suites",
            headers=admin_headers,
            json={
                "project_id": alpha_id,
                "name": "Parallel Nightly Suite",
                "description": "Runs both passing jobs in parallel",
                "execution_mode": "PARALLEL",
                "stop_on_failure": False,
                "notification_emails_json": ["qa-suite@teliv.io"],
                "test_case_ids": [setup["tc_pass_recon"]["id"], setup["tc_pass_dq"]["id"]],
            },
        )
    )
    assert par_suite.status_code == 201, par_suite.text
    par_id = par_suite.json()["id"]

    run_par = await client.post(f"/api/v1/suites/{par_id}/run", headers=admin_headers)
    assert run_par.status_code == 202, run_par.text
    par_run_id = run_par.json()["id"]

    par_detail = (await client.get(f"/api/v1/suites/runs/{par_run_id}", headers=admin_headers)).json()
    assert par_detail["status"] == "PASS"
    assert par_detail["total_tests"] == 2
    assert par_detail["passed_tests"] == 2
    assert par_detail["failed_tests"] == 0
    assert par_detail["skipped_tests"] == 0
    assert len(par_detail["test_runs"]) == 2
    assert all(tr["status"] == "PASS" for tr in par_detail["test_runs"])

    # Outbox captured suite notification email & audit log recorded notification.email_sent
    outbox = get_outbox()
    assert any("qa-suite@teliv.io" in msg["to"] and "Parallel Nightly Suite" in msg["subject"] for msg in outbox)
    logs = (await client.get(f"/api/v1/analytics/audit-logs?project_id={alpha_id}", headers=admin_headers)).json()
    assert any(log["action"] == "notification.email_sent" for log in logs["items"])

    # 2. Sequential suite WITH stop_on_failure=True: [fail, pass1, pass2] -> skips 2
    seq_stop_suite = (
        await client.post(
            "/api/v1/suites",
            headers=admin_headers,
            json={
                "project_id": alpha_id,
                "name": "Sequential Stop Suite",
                "execution_mode": "SEQUENTIAL",
                "stop_on_failure": True,
                "test_case_ids": [
                    setup["tc_fail_dq"]["id"],
                    setup["tc_pass_recon"]["id"],
                    setup["tc_pass_dq"]["id"],
                ],
            },
        )
    )
    assert seq_stop_suite.status_code == 201, seq_stop_suite.text
    run_stop = await client.post(f"/api/v1/suites/{seq_stop_suite.json()['id']}/run", headers=admin_headers)
    assert run_stop.status_code == 202
    stop_detail = (await client.get(f"/api/v1/suites/runs/{run_stop.json()['id']}", headers=admin_headers)).json()
    assert stop_detail["status"] == "FAIL"
    assert stop_detail["total_tests"] == 3
    assert stop_detail["failed_tests"] == 1
    assert stop_detail["passed_tests"] == 0
    assert stop_detail["skipped_tests"] == 2
    assert [tr["status"] for tr in stop_detail["test_runs"]] == ["FAIL", "SKIPPED", "SKIPPED"]

    # 3. Sequential suite WITHOUT stop_on_failure: all 3 execute
    seq_continue_suite = (
        await client.post(
            "/api/v1/suites",
            headers=admin_headers,
            json={
                "project_id": alpha_id,
                "name": "Sequential Continue Suite",
                "execution_mode": "SEQUENTIAL",
                "stop_on_failure": False,
                "test_case_ids": [
                    setup["tc_fail_dq"]["id"],
                    setup["tc_pass_recon"]["id"],
                    setup["tc_pass_dq"]["id"],
                ],
            },
        )
    )
    assert seq_continue_suite.status_code == 201
    run_cont = await client.post(f"/api/v1/suites/{seq_continue_suite.json()['id']}/run", headers=admin_headers)
    assert run_cont.status_code == 202
    cont_detail = (await client.get(f"/api/v1/suites/runs/{run_cont.json()['id']}", headers=admin_headers)).json()
    assert cont_detail["status"] == "FAIL"
    assert cont_detail["failed_tests"] == 1
    assert cont_detail["passed_tests"] == 2
    assert cont_detail["skipped_tests"] == 0
    assert [tr["status"] for tr in cont_detail["test_runs"]] == ["FAIL", "PASS", "PASS"]

    # 4. Overview KPIs reflect executed runs and active suites
    overview = (await client.get(f"/api/v1/analytics/overview?project_id={alpha_id}", headers=admin_headers)).json()
    assert overview["total_runs"] >= 8
    assert overview["active_suites"] >= 3
    assert len(overview["recent_runs"]) >= 1

    # 5. Standalone TestCase completion with failing SMTP delivery still stays PASS
    clear_outbox()
    with patch("app.core.mailer.smtplib.SMTP", side_effect=ConnectionError("smtp unreachable")), patch.object(
        settings, "smtp_host", "smtp.invalid.local"
    ):
        tr_resp = await client.post(f"/api/v1/runs/trigger/{setup['tc_pass_recon']['id']}", headers=admin_headers)
        assert tr_resp.status_code == 202
        tr_detail = (await client.get(f"/api/v1/runs/{tr_resp.json()['id']}", headers=admin_headers)).json()
        assert tr_detail["status"] == "PASS"


@pytest.mark.asyncio
async def test_m6_schedules_dispatch_mailer_security_and_rbac(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    from app.core.mailer import sanitize_email_addresses
    from app.models.schedule import Schedule
    from app.worker.scheduler import dispatch_due_schedules

    # Header-injection emails rejected/stripped
    valid_emails, rejected = sanitize_email_addresses(
        ["good.user@teliv.io", "evil@example.com\r\nBcc: hack@attacker.com", "not-an-email"]
    )
    assert valid_emails == ["good.user@teliv.io"]
    assert len(rejected) == 2

    admin_token = await _login(client, settings.bootstrap_admin_email, settings.bootstrap_admin_password)
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    projects = (await client.get("/api/v1/projects", headers=admin_headers)).json()
    alpha_id = next(p["id"] for p in projects if p["slug"] == "project-alpha")
    beta_id = next(p["id"] for p in projects if p["slug"] == "project-beta")
    setup = await _setup_m6_project_and_tests(client, admin_headers, alpha_id)

    # Create ONCE and DAILY schedules
    s_once = await client.post(
        "/api/v1/schedules",
        headers=admin_headers,
        json={
            "project_id": alpha_id,
            "name": "One-off Recon Run",
            "target_type": "TEST_CASE",
            "target_id": setup["tc_pass_recon"]["id"],
            "frequency": "ONCE",
            "run_time": "03:00",
            "timezone": "UTC",
            "notification_emails_json": ["ops@teliv.io"],
        },
    )
    assert s_once.status_code == 201, s_once.text

    s_daily = await client.post(
        "/api/v1/schedules",
        headers=admin_headers,
        json={
            "project_id": alpha_id,
            "name": "Daily DQ Run",
            "target_type": "TEST_CASE",
            "target_id": setup["tc_pass_dq"]["id"],
            "frequency": "DAILY",
            "run_time": "04:00",
            "timezone": "UTC",
        },
    )
    assert s_daily.status_code == 201, s_daily.text

    # Force both schedules due in the past and run dispatch_due_schedules
    past = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)
    now = datetime(2026, 12, 8, 5, 0, tzinfo=timezone.utc)
    once_row = await db_session.get(Schedule, uuid.UUID(s_once.json()["id"]))
    daily_row = await db_session.get(Schedule, uuid.UUID(s_daily.json()["id"]))
    assert once_row and daily_row
    once_row.next_run_at = past
    daily_row.next_run_at = past
    await db_session.commit()

    triggered_count = await dispatch_due_schedules(db_session, now=now, execute_inline=True)
    assert triggered_count == 2

    await db_session.refresh(once_row)
    await db_session.refresh(daily_row)
    assert once_row.is_active is False
    assert once_row.next_run_at is None
    assert once_row.last_run_at is not None

    assert daily_row.is_active is True
    assert daily_row.next_run_at is not None
    next_utc = (
        daily_row.next_run_at.replace(tzinfo=timezone.utc)
        if daily_row.next_run_at.tzinfo is None
        else daily_row.next_run_at.astimezone(timezone.utc)
    )
    assert next_utc > now
    assert daily_row.last_run_at is not None

    # Pause & resume toggle works
    toggled = await client.patch(f"/api/v1/schedules/{daily_row.id}/toggle", headers=admin_headers)
    assert toggled.status_code == 200
    assert toggled.json()["is_active"] is False

    # RBAC: Tester (no suites.schedule) & Beta user cross-project isolation
    roles = (await client.get("/api/v1/roles", headers=admin_headers)).json()
    tester_role_id = next(r["id"] for r in roles if r["name"] == "Tester")

    beta_user = await client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "email": "m6.beta@teliv.io",
            "full_name": "M6 Beta Tester",
            "password": "StrongPassword#123",
            "project_assignments": [{"project_id": beta_id, "role_id": tester_role_id}],
        },
    )
    assert beta_user.status_code == 201
    beta_token = await _login(client, "m6.beta@teliv.io", "StrongPassword#123")
    beta_headers = {"Authorization": f"Bearer {beta_token}"}

    # Cross-project blocked on alpha suites & schedules
    assert (await client.get(f"/api/v1/suites?project_id={alpha_id}", headers=beta_headers)).status_code == 403
    assert (await client.get(f"/api/v1/schedules?project_id={alpha_id}", headers=beta_headers)).status_code == 403

    # Tester role in beta does NOT have suites.schedule -> 403 on schedule creation
    no_sched_perm = await client.post(
        "/api/v1/schedules",
        headers=beta_headers,
        json={
            "project_id": beta_id,
            "name": "Unauthorized Schedule",
            "target_type": "TEST_CASE",
            "target_id": setup["tc_pass_recon"]["id"],
            "frequency": "DAILY",
            "run_time": "01:00",
            "timezone": "UTC",
        },
    )
    assert no_sched_perm.status_code == 403
