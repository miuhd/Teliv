import io
from unittest.mock import AsyncMock, patch

import openpyxl
import pytest
from httpx import AsyncClient

from app.core.config import settings


async def _login(client: AsyncClient, email: str, password: str) -> str:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


async def _setup_recon_and_dq_runs(client: AsyncClient, admin_headers: dict[str, str], alpha_id: str) -> dict:
    # Include formula injection payloads AND a genuine negative number (-150.50)
    src_csv = (
        "id,name,amt,note\n"
        "1,alice,-150.50,=SUM(A1)\n"
        "2,bob,200,+cmd|' /C calc'!A0\n"
        "3,charlie,300,-1+1\n"
        "3,charlie,300,@SUM(1+1)\n"
        "5,erin,500,\t=9+9\n"
    ).encode("utf-8")
    tgt_csv = (
        "id,name,amt,note\n"
        "1,alice,-150.50,=SUM(A1)\n"
        "2,bob,275.25,-150.50\n"
        '4,dave,400,"\r=2+2"\n'
        "4,dave,400,normal\n"
        "6,frank,-150.50,safe\n"
    ).encode("utf-8")

    up_src = await client.post(
        "/api/v1/connections/upload",
        headers=admin_headers,
        files={"file": ("m5_src.csv", io.BytesIO(src_csv), "text/csv")},
    )
    up_tgt = await client.post(
        "/api/v1/connections/upload",
        headers=admin_headers,
        files={"file": ("m5_tgt.csv", io.BytesIO(tgt_csv), "text/csv")},
    )
    assert up_src.status_code == 200 and up_tgt.status_code == 200

    c_src = (
        await client.post(
            "/api/v1/connections",
            headers=admin_headers,
            json={
                "name": "M5 Source CSV",
                "category": "files",
                "connector_type": "csv_txt",
                "config": {"file_path": up_src.json()["file_path"], "delimiter": ",", "has_header": True},
                "project_ids": [alpha_id],
            },
        )
    ).json()
    c_tgt = (
        await client.post(
            "/api/v1/connections",
            headers=admin_headers,
            json={
                "name": "M5 Target CSV",
                "category": "files",
                "connector_type": "csv_txt",
                "config": {"file_path": up_tgt.json()["file_path"], "delimiter": ",", "has_header": True},
                "project_ids": [alpha_id],
            },
        )
    ).json()
    c_jira = (
        await client.post(
            "/api/v1/connections",
            headers=admin_headers,
            json={
                "name": "M5 Mock Jira",
                "category": "external_tools",
                "connector_type": "jira",
                "config": {"base_url": "https://jira.example.com", "email": "qa@teliv.io", "mock_mode": True},
                "secrets": {"api_token": "jira-secret-token-m5"},
                "project_ids": [alpha_id],
            },
        )
    ).json()
    c_ado = (
        await client.post(
            "/api/v1/connections",
            headers=admin_headers,
            json={
                "name": "M5 Mock ADO",
                "category": "external_tools",
                "connector_type": "azure_devops",
                "config": {"org_url": "https://dev.azure.com/teliv", "project": "Core", "mock_mode": True},
                "secrets": {"pat": "ado-pat-secret-m5"},
                "project_ids": [alpha_id],
            },
        )
    ).json()

    tc_recon = (
        await client.post(
            "/api/v1/test-cases",
            headers=admin_headers,
            json={
                "project_id": alpha_id,
                "name": 'M5 Recon "Orders" ../Danger',
                "description": "Milestone 5 recon verification",
                "test_type": "RECONCILIATION",
                "source_connection_id": c_src["id"],
                "source_config_json": {"filters": {}},
                "target_connection_id": c_tgt["id"],
                "target_config_json": {"filters": {}},
                "primary_keys_json": ["id"],
                "column_mappings_json": [
                    {"source_col": "name", "target_col": "name"},
                    {"source_col": "amt", "target_col": "amt"},
                    {"source_col": "note", "target_col": "note"},
                ],
                "validations_json": {
                    "count": True,
                    "unique": True,
                    "duplicates": True,
                    "orphans": True,
                    "mismatch": True,
                    "null": True,
                },
                "alm_config_json": {"connection_id": c_jira["id"], "ticket_id": "TELIV-501"},
            },
        )
    ).json()

    tc_dq = (
        await client.post(
            "/api/v1/test-cases",
            headers=admin_headers,
            json={
                "project_id": alpha_id,
                "name": "M5 DQ Rule Check",
                "description": "Milestone 5 DQ check",
                "test_type": "DATA_QUALITY",
                "source_connection_id": c_src["id"],
                "source_config_json": {"filters": {}},
                "dq_rules_json": [
                    {"id": "pos_amt", "name": "Positive Amount", "rule_type": "MIN_MAX_RANGE", "column": "amt", "params": {"min": 0}},
                ],
            },
        )
    ).json()

    run_recon = (await client.post(f"/api/v1/runs/trigger/{tc_recon['id']}", headers=admin_headers)).json()
    run_dq = (await client.post(f"/api/v1/runs/trigger/{tc_dq['id']}", headers=admin_headers)).json()
    return {
        "run_recon_id": run_recon["id"],
        "run_dq_id": run_dq["id"],
        "jira_conn_id": c_jira["id"],
        "ado_conn_id": c_ado["id"],
        "tc_recon": tc_recon,
    }


def test_exporter_formula_sanitization_preserves_negative_numbers() -> None:
    from app.engine.report_exporter import sanitize_content_disposition_filename, sanitize_spreadsheet_cell

    # True numeric types stay numeric for Excel; strings starting with dangerous chars get prefixed
    assert sanitize_spreadsheet_cell(-150.50, for_excel=True) == -150.50
    assert sanitize_spreadsheet_cell(-150.50, for_excel=False) == "-150.5"
    assert sanitize_spreadsheet_cell("=SUM(A1)", for_excel=True) == "'=SUM(A1)"
    assert sanitize_spreadsheet_cell("+cmd|' /C calc'!A0", for_excel=False) == "'+cmd|' /C calc'!A0"
    assert sanitize_spreadsheet_cell("-1+1", for_excel=True) == "'-1+1"
    assert sanitize_spreadsheet_cell("@SUM(1+1)", for_excel=False) == "'@SUM(1+1)"
    assert sanitize_spreadsheet_cell("\t=1+1", for_excel=False) == "'\t=1+1"
    assert sanitize_spreadsheet_cell("\r=1+1", for_excel=False) == "'\r=1+1"
    # Filename sanitization strips path traversal, quotes, and CRLF
    safe = sanitize_content_disposition_filename('M5 "Orders"\r\n../../evil.csv')
    assert '"' not in safe and "/" not in safe and "\\" not in safe and "\r" not in safe and "\n" not in safe


@pytest.mark.asyncio
async def test_m5_run_detail_filtering_and_exports_csv_xlsx_pdf(client: AsyncClient) -> None:
    admin_token = await _login(client, settings.bootstrap_admin_email, settings.bootstrap_admin_password)
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    projects = (await client.get("/api/v1/projects", headers=admin_headers)).json()
    alpha = next(p for p in projects if p["slug"] == "project-alpha")

    ctx = await _setup_recon_and_dq_runs(client, admin_headers, alpha["id"])
    run_id = ctx["run_recon_id"]
    dq_run_id = ctx["run_dq_id"]

    # 1. Filtered Run History listing
    hist = await client.get(
        f"/api/v1/runs?project_id={alpha['id']}&status=FAIL&test_type=RECONCILIATION&search=Orders",
        headers=admin_headers,
    )
    assert hist.status_code == 200, hist.text
    hist_rows = hist.json()
    assert any(r["id"] == run_id for r in hist_rows)
    matched_hist = next(r for r in hist_rows if r["id"] == run_id)
    assert "Orders" in matched_hist["test_case_name"]
    assert matched_hist["test_type"] == "RECONCILIATION"
    assert matched_hist["source_dataset"]
    assert matched_hist["target_dataset"]

    # 2. Rich Run Detail endpoint
    detail_resp = await client.get(f"/api/v1/runs/{run_id}", headers=admin_headers)
    assert detail_resp.status_code == 200, detail_resp.text
    detail = detail_resp.json()
    assert detail["status"] == "FAIL"
    assert detail["test_case_name"] == ctx["tc_recon"]["name"]
    assert detail["alm_config_json"]["ticket_id"] == "TELIV-501"
    assert "mismatches" in [a["artifact"] for a in detail["available_artifacts"]]
    metrics = detail["summary_metrics_json"]
    assert len(metrics.get("source_duplicate_breakdown", [])) >= 1
    assert "key" in metrics["source_duplicate_breakdown"][0]
    assert metrics["source_duplicate_breakdown"][0]["count"] == 2

    # Column-filtered evidence pagination
    ev_amt = await client.get(
        f"/api/v1/runs/{run_id}/evidence/mismatches?column=amt&offset=0&limit=10",
        headers=admin_headers,
    )
    assert ev_amt.status_code == 200, ev_amt.text
    assert ev_amt.json()["total_rows"] >= 1

    # 3. CSV Export + Formula Injection neutralization + Filename sanitization
    csv_resp = await client.get(f"/api/v1/runs/{run_id}/export?format=csv", headers=admin_headers)
    assert csv_resp.status_code == 200, csv_resp.text
    assert "text/csv" in csv_resp.headers["content-type"]
    cd = csv_resp.headers.get("content-disposition", "")
    assert ".." not in cd and "\r" not in cd and "\n" not in cd
    csv_text = csv_resp.text
    assert "'+cmd|' /C calc'!A0" in csv_text or "'+cmd" in csv_text
    assert "'-1+1" in csv_text
    assert "'@SUM(1+1)" in csv_text

    # 4. Excel Export + multi-sheet verification + negative number preservation
    xlsx_resp = await client.get(f"/api/v1/runs/{run_id}/export?format=xlsx", headers=admin_headers)
    assert xlsx_resp.status_code == 200, xlsx_resp.text
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_resp.content))
    for expected_sheet in [
        "Summary",
        "Cell Mismatches",
        "Source Orphans",
        "Target Orphans",
        "Source Duplicates",
        "Target Duplicates",
        "Matched Sample",
        "Null Summary",
    ]:
        assert expected_sheet in wb.sheetnames
    mm_ws = wb["Cell Mismatches"]
    mm_values = [cell.value for row in mm_ws.iter_rows(values_only=False) for cell in row]
    assert any(isinstance(v, str) and v.startswith("'+cmd") for v in mm_values)
    assert any(v == -150.5 or v == "-150.50" or v == "-150.5" for v in mm_values)

    # Check Matched Sample keeps -150.5 unmangled (no leading quote) while neutralizing formulas
    ms_ws = wb["Matched Sample"]
    ms_vals = [cell.value for row in ms_ws.iter_rows(values_only=False) for cell in row]
    assert any(v in (-150.5, "-150.5", "-150.50") for v in ms_vals)
    assert not any(isinstance(v, str) and v.startswith("'-150") for v in ms_vals)
    assert any(isinstance(v, str) and v == "'=SUM(A1)" for v in ms_vals)

    # Excel export for DQ run has DQ Results sheet and keeps negative -150.50 unmangled (no leading quote)
    dq_xlsx_resp = await client.get(f"/api/v1/runs/{dq_run_id}/export?format=xlsx", headers=admin_headers)
    assert dq_xlsx_resp.status_code == 200
    dq_wb = openpyxl.load_workbook(io.BytesIO(dq_xlsx_resp.content))
    assert "DQ Results" in dq_wb.sheetnames
    fail_sheet = next(s for s in dq_wb.sheetnames if s.startswith("Fail_"))
    fail_vals = [cell.value for row in dq_wb[fail_sheet].iter_rows(values_only=False) for cell in row]
    assert any(
        (isinstance(v, (int, float)) and not isinstance(v, bool) and v == pytest.approx(-150.5))
        or v in ("-150.5", "-150.50")
        for v in fail_vals
    )
    assert not any(isinstance(v, str) and v.startswith("'-150") for v in fail_vals)

    # 5. PDF Export (%PDF- magic bytes) for both Recon & DQ
    pdf_resp = await client.get(f"/api/v1/runs/{run_id}/export?format=pdf", headers=admin_headers)
    assert pdf_resp.status_code == 200, pdf_resp.text
    assert "application/pdf" in pdf_resp.headers["content-type"]
    assert pdf_resp.content.startswith(b"%PDF-")
    assert len(pdf_resp.content) > 800

    dq_pdf_resp = await client.get(f"/api/v1/runs/{dq_run_id}/export?format=pdf", headers=admin_headers)
    assert dq_pdf_resp.status_code == 200
    assert dq_pdf_resp.content.startswith(b"%PDF-")


@pytest.mark.asyncio
async def test_m5_alm_upload_and_rbac_isolation(client: AsyncClient) -> None:
    admin_token = await _login(client, settings.bootstrap_admin_email, settings.bootstrap_admin_password)
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    beta_token = await _login(client, "tester.beta@teliv.io", "TelivBeta#2026!")
    beta_headers = {"Authorization": f"Bearer {beta_token}"}

    # Verify seeded default roles have reports.export and read-only role without it gets 403
    roles = (await client.get("/api/v1/roles", headers=admin_headers)).json()
    for role_name in ("Superadmin", "Project Manager", "Test Lead", "Tester"):
        role = next(r for r in roles if r["name"] == role_name)
        assert role["permissions"].get("reports.export") is True

    projects = (await client.get("/api/v1/projects", headers=admin_headers)).json()
    alpha = next(p for p in projects if p["slug"] == "project-alpha")

    viewer_role = await client.post(
        "/api/v1/roles",
        headers=admin_headers,
        json={
            "name": "M5 ReadOnly Viewer",
            "description": "View-only project access without export rights",
            "permissions": {
                "users.manage": False,
                "users.create_project_scope": False,
                "roles.manage": False,
                "connections.manage": False,
                "connections.map": False,
                "tests.crud": False,
                "tests.execute": False,
                "suites.schedule": False,
                "analytics.view_global": False,
                "analytics.view_project": True,
                "reports.export": False,
            },
        },
    )
    assert viewer_role.status_code == 201, viewer_role.text
    viewer_user = await client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "email": "viewer.alpha.m5@teliv.io",
            "full_name": "Alpha Viewer",
            "password": "ViewerPass#2026!",
            "project_id": alpha["id"],
            "role_id": viewer_role.json()["id"],
        },
    )
    assert viewer_user.status_code == 201, viewer_user.text
    viewer_token = await _login(client, "viewer.alpha.m5@teliv.io", "ViewerPass#2026!")
    viewer_headers = {"Authorization": f"Bearer {viewer_token}"}

    ctx = await _setup_recon_and_dq_runs(client, admin_headers, alpha["id"])
    run_id = ctx["run_recon_id"]

    # Viewer CAN read run detail, CANNOT export or upload ALM
    assert (await client.get(f"/api/v1/runs/{run_id}", headers=viewer_headers)).status_code == 200
    assert (await client.get(f"/api/v1/runs/{run_id}/export?format=csv", headers=viewer_headers)).status_code == 403
    assert (
        await client.post(
            f"/api/v1/runs/{run_id}/upload-alm",
            headers=viewer_headers,
            json={"connection_id": ctx["jira_conn_id"], "ticket_id": "TELIV-501", "report_format": "pdf"},
        )
    ).status_code == 403

    # Cross-project Beta user gets 403 everywhere on Alpha run
    assert (await client.get(f"/api/v1/runs/{run_id}", headers=beta_headers)).status_code == 403
    assert (await client.get(f"/api/v1/runs/{run_id}/export?format=pdf", headers=beta_headers)).status_code == 403
    assert (
        await client.post(
            f"/api/v1/runs/{run_id}/upload-alm",
            headers=beta_headers,
            json={"connection_id": ctx["jira_conn_id"], "ticket_id": "TELIV-501", "report_format": "pdf"},
        )
    ).status_code == 403

    # Mock Jira upload succeeds + creates AuditLog
    jira_up = await client.post(
        f"/api/v1/runs/{run_id}/upload-alm",
        headers=admin_headers,
        json={"connection_id": ctx["jira_conn_id"], "ticket_id": "TELIV-501", "report_format": "pdf"},
    )
    assert jira_up.status_code == 200, jira_up.text
    j_data = jira_up.json()
    assert j_data["uploaded"] is True
    assert j_data["comment_posted"] is True
    assert j_data["simulated"] is True
    assert j_data["filename"].endswith(".pdf")

    # Mock ADO Excel upload succeeds
    ado_up = await client.post(
        f"/api/v1/runs/{run_id}/upload-alm",
        headers=admin_headers,
        json={"connection_id": ctx["ado_conn_id"], "ticket_id": "4521", "report_format": "xlsx"},
    )
    assert ado_up.status_code == 200, ado_up.text
    assert ado_up.json()["uploaded"] is True
    assert ado_up.json()["filename"].endswith(".xlsx")

    # Invalid ticket returns 400
    bad_up = await client.post(
        f"/api/v1/runs/{run_id}/upload-alm",
        headers=admin_headers,
        json={"connection_id": ctx["jira_conn_id"], "ticket_id": "bad ticket!", "report_format": "pdf"},
    )
    assert bad_up.status_code == 400

    # Audit log contains run.upload_alm with zero secret leakage
    logs_resp = await client.get(
        f"/api/v1/analytics/audit-logs?project_id={alpha['id']}&action=run.upload_alm",
        headers=admin_headers,
    )
    assert logs_resp.status_code == 200
    items = logs_resp.json()["items"]
    assert len(items) >= 2
    assert "jira-secret-token-m5" not in logs_resp.text
    assert "ado-pat-secret-m5" not in logs_resp.text

    # Live Mode Jira upload sends X-Atlassian-Token: no-check
    live_jira = (
        await client.post(
            "/api/v1/connections",
            headers=admin_headers,
            json={
                "name": "M5 Live Jira",
                "category": "external_tools",
                "connector_type": "jira",
                "config": {"base_url": "https://jira.live.example", "email": "qa@teliv.io", "mock_mode": False},
                "secrets": {"api_token": "live-secret-m5"},
                "project_ids": [alpha["id"]],
            },
        )
    ).json()

    mock_post = AsyncMock()
    mock_post.return_value.status_code = 200
    mock_post.return_value.json = lambda: [{"id": "1001"}]
    mock_client_instance = AsyncMock()
    mock_client_instance.post = mock_post
    mock_cm = AsyncMock()
    mock_cm.__aenter__.return_value = mock_client_instance
    mock_cm.__aexit__.return_value = False
    with patch("app.connectors.tester.httpx.AsyncClient", return_value=mock_cm):
        live_resp = await client.post(
            f"/api/v1/runs/{run_id}/upload-alm",
            headers=admin_headers,
            json={"connection_id": live_jira["id"], "ticket_id": "TELIV-999", "report_format": "pdf"},
        )
    assert live_resp.status_code == 200, live_resp.text
    assert mock_post.call_count == 2  # attachment + comment
    first_call_headers = mock_post.call_args_list[0].kwargs.get("headers", {})
    assert first_call_headers.get("X-Atlassian-Token") == "no-check"
    assert "TELIV-999" in mock_post.call_args_list[0].args[0]
