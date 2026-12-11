import io
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.test_run import TestRun as TestRunModel
from app.models.test_suite import SuiteRun


async def _login(client: AsyncClient, email: str, password: str) -> str:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


async def _setup_test_case_and_suite(client: AsyncClient, headers: dict[str, str], project_id: str) -> dict:
    up = await client.post(
        "/api/v1/connections/upload",
        headers=headers,
        files={"file": ("cancel_test.csv", io.BytesIO(b"id,name,amt\n1,alice,100\n2,bob,200\n"), "text/csv")},
    )
    assert up.status_code == 200
    conn = (
        await client.post(
            "/api/v1/connections",
            headers=headers,
            json={
                "category": "files",
                "connector_type": "csv_txt",
                "config": {"file_path": up.json()["file_path"], "delimiter": ",", "has_header": True},
                "project_ids": [project_id],
            },
        )
    ).json()

    tc1 = (
        await client.post(
            "/api/v1/test-cases",
            headers=headers,
            json={
                "project_id": project_id,
                "name": "Cancelable DQ Job 1",
                "test_type": "DATA_QUALITY",
                "source_connection_id": conn["id"],
                "dq_rules_json": [{"id": "r1", "column": "name", "rule_type": "NOT_NULL"}],
                "notification_emails_json": ["alerts@teliv.io"],
            },
        )
    ).json()

    tc2 = (
        await client.post(
            "/api/v1/test-cases",
            headers=headers,
            json={
                "project_id": project_id,
                "name": "Cancelable DQ Job 2",
                "test_type": "DATA_QUALITY",
                "source_connection_id": conn["id"],
                "dq_rules_json": [{"id": "r2", "column": "amt", "rule_type": "NOT_NULL"}],
            },
        )
    ).json()

    suite = (
        await client.post(
            "/api/v1/suites",
            headers=headers,
            json={
                "project_id": project_id,
                "name": "Cancelable Suite",
                "execution_mode": "SEQUENTIAL",
                "stop_on_failure": False,
                "notification_emails_json": ["suite-alerts@teliv.io"],
                "test_case_ids": [tc1["id"], tc2["id"]],
            },
        )
    ).json()
    return {"conn": conn, "tc1": tc1, "tc2": tc2, "suite": suite}


@pytest.mark.asyncio
async def test_cancel_running_test_run_audit_no_email_and_active_endpoint(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    from app.core.mailer import clear_outbox, get_outbox

    clear_outbox()
    admin_token = await _login(client, settings.bootstrap_admin_email, settings.bootstrap_admin_password)
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    beta_token = await _login(client, "tester.beta@teliv.io", "TelivBeta#2026!")
    beta_headers = {"Authorization": f"Bearer {beta_token}"}

    projects = (await client.get("/api/v1/projects", headers=admin_headers)).json()
    alpha_id = next(p["id"] for p in projects if p["slug"] == "project-alpha")
    beta_id = next(p["id"] for p in projects if p["slug"] == "project-beta")
    ctx = await _setup_test_case_and_suite(client, admin_headers, alpha_id)

    # Seed an active RUNNING TestRun in Project Alpha + a finished PASS run
    active_run = TestRunModel(
        project_id=uuid.UUID(alpha_id),
        test_case_id=uuid.UUID(ctx["tc1"]["id"]),
        status="RUNNING",
        progress_pct=55,
        current_stage="Duplicate validation in progress...",
    )
    done_run = TestRunModel(
        project_id=uuid.UUID(alpha_id),
        test_case_id=uuid.UUID(ctx["tc2"]["id"]),
        status="PASS",
        progress_pct=100,
        current_stage="Completed",
    )
    db_session.add_all([active_run, done_run])
    await db_session.commit()

    # 1. GET /api/v1/runs/active returns ONLY QUEUED/RUNNING runs scoped to project_id
    act_alpha = await client.get(f"/api/v1/runs/active?project_id={alpha_id}", headers=admin_headers)
    assert act_alpha.status_code == 200, act_alpha.text
    items = act_alpha.json()["items"]
    assert [it["id"] for it in items] == [str(active_run.id)]
    assert items[0]["test_case_name"] == "Cancelable DQ Job 1"
    assert items[0]["progress_pct"] == 55

    # Beta user gets 0 items in Beta and 403 on Alpha /active and Alpha /cancel
    assert (await client.get(f"/api/v1/runs/active?project_id={beta_id}", headers=beta_headers)).json()["items"] == []
    assert (await client.get(f"/api/v1/runs/active?project_id={alpha_id}", headers=beta_headers)).status_code == 403
    assert (
        await client.post(f"/api/v1/runs/{active_run.id}/cancel", headers=beta_headers)
    ).status_code == 403

    # 2. Cancel the active run
    cancel_resp = await client.post(f"/api/v1/runs/{active_run.id}/cancel", headers=admin_headers)
    assert cancel_resp.status_code == 200, cancel_resp.text
    body = cancel_resp.json()
    assert body["status"] == "CANCELLED"
    assert body["current_stage"] == "Cancelled by user"

    # Active runs now empty, run.cancelled logged, zero alert emails sent
    act_after = (await client.get(f"/api/v1/runs/active?project_id={alpha_id}", headers=admin_headers)).json()
    assert act_after["items"] == []
    assert get_outbox() == []

    logs = (await client.get(f"/api/v1/analytics/audit-logs?project_id={alpha_id}", headers=admin_headers)).json()
    assert any(l["action"] == "run.cancelled" and l["resource_id"] == str(active_run.id) for l in logs["items"])


@pytest.mark.asyncio
async def test_cancel_suite_run_marks_cancelled_and_skips_queued_children(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    admin_token = await _login(client, settings.bootstrap_admin_email, settings.bootstrap_admin_password)
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    beta_token = await _login(client, "tester.beta@teliv.io", "TelivBeta#2026!")
    beta_headers = {"Authorization": f"Bearer {beta_token}"}

    projects = (await client.get("/api/v1/projects", headers=admin_headers)).json()
    alpha_id = next(p["id"] for p in projects if p["slug"] == "project-alpha")
    ctx = await _setup_test_case_and_suite(client, admin_headers, alpha_id)

    sr = SuiteRun(
        project_id=uuid.UUID(alpha_id),
        suite_id=uuid.UUID(ctx["suite"]["id"]),
        execution_mode="SEQUENTIAL",
        status="RUNNING",
        total_tests=2,
    )
    db_session.add(sr)
    await db_session.flush()

    r1 = TestRunModel(
        project_id=uuid.UUID(alpha_id),
        test_case_id=uuid.UUID(ctx["tc1"]["id"]),
        suite_run_id=sr.id,
        status="RUNNING",
        progress_pct=40,
        current_stage="Evaluating DQ rules...",
    )
    r2 = TestRunModel(
        project_id=uuid.UUID(alpha_id),
        test_case_id=uuid.UUID(ctx["tc2"]["id"]),
        suite_run_id=sr.id,
        status="QUEUED",
        progress_pct=0,
        current_stage="Queued in Suite",
    )
    db_session.add_all([r1, r2])
    await db_session.commit()

    # Cross-project RBAC blocked
    assert (await client.post(f"/api/v1/suites/runs/{sr.id}/cancel", headers=beta_headers)).status_code == 403

    # Cancel suite run
    c_resp = await client.post(f"/api/v1/suites/runs/{sr.id}/cancel", headers=admin_headers)
    assert c_resp.status_code == 200, c_resp.text
    sr_data = c_resp.json()
    assert sr_data["status"] == "CANCELLED"
    assert sr_data["skipped_tests"] == 1
    statuses = {str(tr["test_case_id"]): tr["status"] for tr in sr_data["test_runs"]}
    assert statuses[ctx["tc1"]["id"]] == "CANCELLED"
    assert statuses[ctx["tc2"]["id"]] == "SKIPPED"


def test_engine_mid_run_cancellation_raises_and_interrupts_duckdb(tmp_path) -> None:
    from app.engine.recon_engine import run_reconciliation
    from app.worker.cancellation import RunCancelledError, clear_run, request_cancel

    src = tmp_path / "s.csv"
    tgt = tmp_path / "t.csv"
    src.write_text("id,val\n1,a\n2,b\n", encoding="utf-8")
    tgt.write_text("id,val\n1,a\n2,b\n", encoding="utf-8")
    ev = tmp_path / "ev"

    run_id = str(uuid.uuid4())

    def cancel_on_stage(pct: int, _stage: str) -> None:
        if pct >= 25:
            request_cancel(run_id)

    try:
        with pytest.raises(RunCancelledError):
            run_reconciliation(
                {"connector_type": "csv_txt", "config": {"file_path": str(src), "delimiter": ",", "has_header": True}},
                {"connector_type": "csv_txt", "config": {"file_path": str(tgt), "delimiter": ",", "has_header": True}},
                {"primary_keys": ["id"], "column_mappings": [{"source_col": "val", "target_col": "val"}]},
                ev,
                progress_callback=cancel_on_stage,
                extra_allowed_roots=[tmp_path],
                run_id=run_id,
            )
    finally:
        clear_run(run_id)
