import io

import openpyxl
import pytest
from httpx import AsyncClient

from app.core.config import settings


async def _login(client: AsyncClient, email: str, password: str) -> str:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def _build_xlsx_bytes(rows: list[list[object]], sheet_name: str = "STM") -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_name
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.mark.asyncio
async def test_mapping_parser_csv_xlsx_template_and_rbac(client: AsyncClient) -> None:
    admin_token = await _login(client, settings.bootstrap_admin_email, settings.bootstrap_admin_password)
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    beta_token = await _login(client, "tester.beta@teliv.io", "TelivBeta#2026!")
    beta_headers = {"Authorization": f"Bearer {beta_token}"}

    projects = (await client.get("/api/v1/projects", headers=admin_headers)).json()
    alpha = next(p for p in projects if p["slug"] == "project-alpha")

    # 1. CSV upload with alias headers
    csv_bytes = (
        b"src_col,tgt_col,pk,rule,tolerance\n"
        b"order_id,ORDER_ID,true,TRIM,\n"
        b"cust_code,CUST_CODE,no,UPPER,\n"
        b"amount,TOTAL_AMT,false,ROUND:2,0.01\n"
    )
    res_csv = await client.post(
        f"/api/v1/test-cases/parse-mapping?project_id={alpha['id']}",
        headers=admin_headers,
        files={"file": ("stm.csv", csv_bytes, "text/csv")},
    )
    assert res_csv.status_code == 200, res_csv.text
    body_csv = res_csv.json()
    assert body_csv["primary_keys"] == ["order_id"]
    assert len(body_csv["column_mappings"]) == 3
    assert body_csv["column_mappings"][2]["tolerance"] == 0.01
    assert body_csv["column_mappings"][1]["transform_rule"] == "UPPER"

    # 2. XLSX upload with mixed-case headers & warning on non-numeric tolerance
    xlsx_bytes = _build_xlsx_bytes(
        [
            ["Source Column", "Target Column", "Is Primary Key", "Transform Rule", "Numeric Tolerance"],
            ["acct_id", "ACCT_ID", "YES", "", ""],
            ["region", "REGION_CD", "Y", "UPPER", ""],
            ["balance", "", "0", "ROUND:2", "not_a_number"],
        ]
    )
    res_xlsx = await client.post(
        f"/api/v1/test-cases/parse-mapping?project_id={alpha['id']}",
        headers=admin_headers,
        files={"file": ("stm.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert res_xlsx.status_code == 200, res_xlsx.text
    body_xlsx = res_xlsx.json()
    assert body_xlsx["primary_keys"] == ["acct_id", "region"]
    assert body_xlsx["column_mappings"][2]["target_col"] == "balance"
    assert body_xlsx["column_mappings"][2]["tolerance"] is None
    assert len(body_xlsx["warnings"]) >= 1

    # 3. Reject empty, missing header, and invalid extension
    bad_ext = await client.post(
        f"/api/v1/test-cases/parse-mapping?project_id={alpha['id']}",
        headers=admin_headers,
        files={"file": ("bad.txt", b"a,b\n1,2\n", "text/plain")},
    )
    assert bad_ext.status_code == 400

    empty_csv = await client.post(
        f"/api/v1/test-cases/parse-mapping?project_id={alpha['id']}",
        headers=admin_headers,
        files={"file": ("empty.csv", b"", "text/csv")},
    )
    assert empty_csv.status_code == 400

    missing_hdr = await client.post(
        f"/api/v1/test-cases/parse-mapping?project_id={alpha['id']}",
        headers=admin_headers,
        files={"file": ("no_src.csv", b"foo,bar\n1,2\n", "text/csv")},
    )
    assert missing_hdr.status_code == 400

    # 4. Template download (CSV and XLSX)
    tpl_csv = await client.get("/api/v1/test-cases/mapping-template?format=csv", headers=admin_headers)
    assert tpl_csv.status_code == 200
    assert b"source_column" in tpl_csv.content

    tpl_xlsx = await client.get("/api/v1/test-cases/mapping-template?format=xlsx", headers=admin_headers)
    assert tpl_xlsx.status_code == 200
    assert tpl_xlsx.content[:2] == b"PK"

    # 5. Cross-project RBAC rejected
    forbidden = await client.post(
        f"/api/v1/test-cases/parse-mapping?project_id={alpha['id']}",
        headers=beta_headers,
        files={"file": ("stm.csv", csv_bytes, "text/csv")},
    )
    assert forbidden.status_code == 403


@pytest.mark.asyncio
async def test_alm_ticket_verification_jira_and_ado(client: AsyncClient) -> None:
    admin_token = await _login(client, settings.bootstrap_admin_email, settings.bootstrap_admin_password)
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    beta_token = await _login(client, "tester.beta@teliv.io", "TelivBeta#2026!")
    beta_headers = {"Authorization": f"Bearer {beta_token}"}

    projects = (await client.get("/api/v1/projects", headers=admin_headers)).json()
    alpha = next(p for p in projects if p["slug"] == "project-alpha")

    jira_conn = (
        await client.post(
            "/api/v1/connections",
            headers=admin_headers,
            json={
                "name": "Alpha Jira Mock",
                "category": "external_tools",
                "connector_type": "jira",
                "config": {"base_url": "https://teliv.atlassian.net", "project_key": "TELIV", "mock_mode": True},
                "secrets": {"api_token": "JiraSecretToken!99"},
                "project_ids": [alpha["id"]],
            },
        )
    ).json()

    ado_conn = (
        await client.post(
            "/api/v1/connections",
            headers=admin_headers,
            json={
                "name": "Alpha ADO Mock",
                "category": "external_tools",
                "connector_type": "azure_devops",
                "config": {"org_url": "https://dev.azure.com/teliv", "project": "Recon", "mock_mode": True},
                "secrets": {"pat": "AdoPatSecret!99"},
                "project_ids": [alpha["id"]],
            },
        )
    ).json()

    # Valid & invalid Jira ticket
    ok_jira = await client.post(
        f"/api/v1/connections/{jira_conn['id']}/verify-ticket?project_id={alpha['id']}",
        headers=admin_headers,
        json={"ticket_id": "TELIV-404"},
    )
    assert ok_jira.status_code == 200, ok_jira.text
    j_data = ok_jira.json()
    assert j_data["verified"] is True
    assert j_data["ticket_id"] == "TELIV-404"
    assert j_data["simulated"] is True
    assert "JiraSecretToken!99" not in ok_jira.text

    bad_jira = await client.post(
        f"/api/v1/connections/{jira_conn['id']}/verify-ticket?project_id={alpha['id']}",
        headers=admin_headers,
        json={"ticket_id": "invalid_ticket"},
    )
    assert bad_jira.status_code == 200
    assert bad_jira.json()["verified"] is False

    # Valid & invalid ADO work item
    ok_ado = await client.post(
        f"/api/v1/connections/{ado_conn['id']}/verify-ticket?project_id={alpha['id']}",
        headers=admin_headers,
        json={"ticket_id": "8192"},
    )
    assert ok_ado.status_code == 200
    assert ok_ado.json()["verified"] is True
    assert ok_ado.json()["ticket_id"] == "8192"
    assert "AdoPatSecret!99" not in ok_ado.text

    bad_ado = await client.post(
        f"/api/v1/connections/{ado_conn['id']}/verify-ticket?project_id={alpha['id']}",
        headers=admin_headers,
        json={"ticket_id": "ABC-1"},
    )
    assert bad_ado.status_code == 200
    assert bad_ado.json()["verified"] is False

    # Cross-project forbidden
    cross = await client.post(
        f"/api/v1/connections/{jira_conn['id']}/verify-ticket?project_id={alpha['id']}",
        headers=beta_headers,
        json={"ticket_id": "TELIV-404"},
    )
    assert cross.status_code == 403


@pytest.mark.asyncio
async def test_cascading_discovery_and_wizard_to_run_flow(client: AsyncClient) -> None:
    admin_token = await _login(client, settings.bootstrap_admin_email, settings.bootstrap_admin_password)
    headers = {"Authorization": f"Bearer {admin_token}"}
    projects = (await client.get("/api/v1/projects", headers=headers)).json()
    alpha = next(p for p in projects if p["slug"] == "project-alpha")

    # Upload CSV source and XLSX multi-sheet target
    up_src = await client.post(
        "/api/v1/connections/upload",
        headers=headers,
        files={"file": ("m4_src.csv", b"order_id,customer_name,amount\n10,Alice,100.00\n20,Bob,250.50\n", "text/csv")},
    )
    assert up_src.status_code == 200

    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "Summary"
    ws1.append(["note"])
    ws2 = wb.create_sheet("Orders")
    ws2.append(["ORDER_ID", "CUSTOMER_NAME", "AMOUNT"])
    ws2.append(["10", "ALICE", "100.00"])
    ws2.append(["20", "BOB", "250.50"])
    buf = io.BytesIO()
    wb.save(buf)
    up_tgt = await client.post(
        "/api/v1/connections/upload",
        headers=headers,
        files={"file": ("m4_tgt.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert up_tgt.status_code == 200

    c_src = (
        await client.post(
            "/api/v1/connections",
            headers=headers,
            json={
                "name": "M4 Source CSV",
                "category": "files",
                "connector_type": "csv_txt",
                "config": {"file_path": up_src.json()["file_path"], "delimiter": ",", "has_header": True},
                "project_ids": [alpha["id"]],
            },
        )
    ).json()
    c_tgt = (
        await client.post(
            "/api/v1/connections",
            headers=headers,
            json={
                "name": "M4 Target XLSX",
                "category": "files",
                "connector_type": "xlsx",
                "config": {"file_path": up_tgt.json()["file_path"], "sheet_name": ""},
                "project_ids": [alpha["id"]],
            },
        )
    ).json()

    # Non-ALM connector rejects verify-ticket
    bad_verify = await client.post(
        f"/api/v1/connections/{c_src['id']}/verify-ticket?project_id={alpha['id']}",
        headers=headers,
        json={"ticket_id": "TELIV-1"},
    )
    assert bad_verify.status_code == 400

    # 3-box discovery on CSV & multi-sheet XLSX
    s_schemas = (await client.get(f"/api/v1/connections/{c_src['id']}/schemas?project_id={alpha['id']}", headers=headers)).json()
    assert len(s_schemas) >= 1
    s_tables = (
        await client.get(
            f"/api/v1/connections/{c_src['id']}/tables?project_id={alpha['id']}&schema={s_schemas[0]}",
            headers=headers,
        )
    ).json()
    assert len(s_tables) == 1
    s_cols = (
        await client.get(
            f"/api/v1/connections/{c_src['id']}/columns?project_id={alpha['id']}&schema={s_schemas[0]}&table={s_tables[0]}",
            headers=headers,
        )
    ).json()
    assert [c["name"] for c in s_cols["columns"]] == ["order_id", "customer_name", "amount"]

    t_schemas = (await client.get(f"/api/v1/connections/{c_tgt['id']}/schemas?project_id={alpha['id']}", headers=headers)).json()
    t_tables = (
        await client.get(
            f"/api/v1/connections/{c_tgt['id']}/tables?project_id={alpha['id']}&schema={t_schemas[0]}",
            headers=headers,
        )
    ).json()
    assert "Orders" in t_tables
    t_cols = (
        await client.get(
            f"/api/v1/connections/{c_tgt['id']}/columns?project_id={alpha['id']}&schema={t_schemas[0]}&table=Orders",
            headers=headers,
        )
    ).json()
    assert [c["name"] for c in t_cols["columns"]] == ["ORDER_ID", "CUSTOMER_NAME", "AMOUNT"]

    # Create TestCase with schedule_config_json, transform rules, and trigger Save & Run
    tc_resp = await client.post(
        "/api/v1/test-cases",
        headers=headers,
        json={
            "project_id": alpha["id"],
            "name": "M4 Wizard E2E Recon",
            "description": "Wizard save and run flow",
            "test_type": "RECONCILIATION",
            "source_connection_id": c_src["id"],
            "source_config_json": {"schema": s_schemas[0], "table": s_tables[0], "filters": {}},
            "target_connection_id": c_tgt["id"],
            "target_config_json": {"schema": t_schemas[0], "table": "Orders", "sheet_name": "Orders", "filters": {}},
            "primary_keys_json": [{"source_col": "order_id", "target_col": "ORDER_ID"}],
            "column_mappings_json": [
                {"source_col": "order_id", "target_col": "ORDER_ID"},
                {"source_col": "customer_name", "target_col": "CUSTOMER_NAME", "transform_rule": "UPPER"},
                {"source_col": "amount", "target_col": "AMOUNT", "tolerance": 0.01},
            ],
            "validations_json": {"count": True, "unique": True, "duplicates": True, "orphans": True, "mismatch": True, "null": True},
            "notification_emails_json": ["qa@teliv.io"],
            "schedule_config_json": {"frequency": "DAILY", "time": "02:30", "day_of_week": "", "timezone": "UTC"},
        },
    )
    assert tc_resp.status_code == 201, tc_resp.text
    tc = tc_resp.json()
    assert tc["schedule_config_json"]["frequency"] == "DAILY"

    run_resp = await client.post(f"/api/v1/runs/trigger/{tc['id']}", headers=headers)
    assert run_resp.status_code == 202, run_resp.text
    run_id = run_resp.json()["id"]

    status_resp = await client.get(f"/api/v1/runs/{run_id}/status", headers=headers)
    assert status_resp.status_code == 200
    assert status_resp.json()["status"] == "PASS"
    assert status_resp.json()["match_accuracy_pct"] == 100.0
