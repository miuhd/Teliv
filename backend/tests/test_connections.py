import io

import openpyxl
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.connection import Connection


async def _login(client: AsyncClient, email: str, password: str) -> str:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


@pytest.mark.asyncio
async def test_connection_secrets_encrypted_at_rest_and_never_returned(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    admin_token = await _login(client, settings.bootstrap_admin_email, settings.bootstrap_admin_password)
    headers = {"Authorization": f"Bearer {admin_token}"}

    projects = (await client.get("/api/v1/projects", headers=headers)).json()
    alpha = next(p for p in projects if p["slug"] == "project-alpha")

    create_resp = await client.post(
        "/api/v1/connections",
        headers=headers,
        json={
            "name": "Warehouse Postgres",
            "category": "databases",
            "connector_type": "postgresql",
            "config": {"host": "db.internal", "port": 5432, "database": "analytics", "username": "etl_user"},
            "secrets": {"password": "UltraSecretDbPassword!2026"},
            "project_ids": [alpha["id"]],
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    body = create_resp.json()
    assert "UltraSecretDbPassword!2026" not in create_resp.text
    assert "encrypted_secrets" not in body
    assert body["secret_fields_set"] == ["password"]

    # Verify DB row stores AES-256-GCM envelope, never plaintext
    row = await db_session.scalar(select(Connection).where(Connection.name == "Warehouse Postgres"))
    assert row is not None
    assert row.encrypted_secrets.startswith("v1:")
    assert "UltraSecretDbPassword!2026" not in row.encrypted_secrets

    # Partial update without secrets preserves existing encrypted secret
    patch_resp = await client.patch(
        f"/api/v1/connections/{body['id']}",
        headers=headers,
        json={"config": {"host": "db2.internal", "port": 5432, "database": "analytics", "username": "etl_user"}},
    )
    assert patch_resp.status_code == 200, patch_resp.text
    assert patch_resp.json()["secret_fields_set"] == ["password"]


@pytest.mark.asyncio
async def test_project_connection_mapping_and_isolation(client: AsyncClient) -> None:
    admin_token = await _login(client, settings.bootstrap_admin_email, settings.bootstrap_admin_password)
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    projects = (await client.get("/api/v1/projects", headers=admin_headers)).json()
    alpha = next(p for p in projects if p["slug"] == "project-alpha")
    beta = next(p for p in projects if p["slug"] == "project-beta")

    conn_resp = await client.post(
        "/api/v1/connections",
        headers=admin_headers,
        json={
            "name": "Alpha Snowflake",
            "category": "cloud",
            "connector_type": "snowflake",
            "config": {"account": "xy12345.us-east-1", "warehouse": "ETL_WH", "database": "FINANCE", "username": "svc"},
            "secrets": {"password": "SnowflakeSecret#1"},
            "project_ids": [alpha["id"]],
        },
    )
    assert conn_resp.status_code == 201, conn_resp.text
    conn_id = conn_resp.json()["id"]

    # Team A tester sees Alpha Snowflake under Project Alpha
    alpha_token = await _login(client, "tester.alpha@teliv.io", "TelivTester#2026!")
    alpha_headers = {"Authorization": f"Bearer {alpha_token}"}
    alpha_conns = (await client.get(f"/api/v1/connections?project_id={alpha['id']}", headers=alpha_headers)).json()
    assert [c["id"] for c in alpha_conns] == [conn_id]

    # Team B tester cannot see Alpha Snowflake in Project Beta and gets 403 on Project Alpha
    beta_token = await _login(client, "tester.beta@teliv.io", "TelivBeta#2026!")
    beta_headers = {"Authorization": f"Bearer {beta_token}"}
    beta_conns = (await client.get(f"/api/v1/connections?project_id={beta['id']}", headers=beta_headers)).json()
    assert beta_conns == []
    assert (await client.get(f"/api/v1/connections?project_id={alpha['id']}", headers=beta_headers)).status_code == 403

    # Map connection to Project Beta via Project Settings endpoint
    map_resp = await client.put(
        f"/api/v1/projects/{beta['id']}/connections",
        headers=admin_headers,
        json={"connection_ids": [conn_id]},
    )
    assert map_resp.status_code == 200, map_resp.text
    beta_conns_after = (await client.get(f"/api/v1/connections?project_id={beta['id']}", headers=beta_headers)).json()
    assert [c["id"] for c in beta_conns_after] == [conn_id]


@pytest.mark.asyncio
async def test_live_duckdb_file_upload_test_and_schema_inspect(
    client: AsyncClient, tmp_path, monkeypatch
) -> None:
    import app.connectors.tester as tester_mod

    monkeypatch.setattr(tester_mod, "UPLOAD_ROOT", tmp_path.resolve())
    admin_token = await _login(client, settings.bootstrap_admin_email, settings.bootstrap_admin_password)
    headers = {"Authorization": f"Bearer {admin_token}"}
    projects = (await client.get("/api/v1/projects", headers=headers)).json()
    alpha = next(p for p in projects if p["slug"] == "project-alpha")

    # 1. CSV upload + live DuckDB inspection
    csv_bytes = b"order_id,amount,status\n101,49.95,PAID\n102,120.00,PENDING\n"
    up_csv = await client.post(
        "/api/v1/connections/upload",
        headers=headers,
        files={"file": ("orders.csv", io.BytesIO(csv_bytes), "text/csv")},
    )
    assert up_csv.status_code == 200, up_csv.text
    csv_path = up_csv.json()["file_path"]

    csv_conn = await client.post(
        "/api/v1/connections",
        headers=headers,
        json={
            "name": "Orders CSV",
            "category": "files",
            "connector_type": "csv_txt",
            "config": {"file_path": csv_path, "delimiter": ",", "has_header": True},
            "secrets": {},
            "project_ids": [alpha["id"]],
        },
    )
    assert csv_conn.status_code == 201, csv_conn.text
    csv_id = csv_conn.json()["id"]

    test_csv = await client.post(f"/api/v1/connections/{csv_id}/test", headers=headers)
    assert test_csv.status_code == 200, test_csv.text
    assert test_csv.json()["success"] is True
    assert test_csv.json()["row_count_preview"] == 2

    inspect_csv = await client.get(
        f"/api/v1/connections/{csv_id}/inspect?project_id={alpha['id']}", headers=headers
    )
    assert inspect_csv.status_code == 200, inspect_csv.text
    col_names = [c["name"] for c in inspect_csv.json()["columns"]]
    assert col_names == ["order_id", "amount", "status"]

    # 2. XLSX upload + sheet inspection
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Ledger"
    ws.append(["acct_id", "balance"])
    ws.append(["A-1", 500.25])
    xlsx_buf = io.BytesIO()
    wb.save(xlsx_buf)
    xlsx_buf.seek(0)

    up_xlsx = await client.post(
        "/api/v1/connections/upload",
        headers=headers,
        files={"file": ("ledger.xlsx", xlsx_buf, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert up_xlsx.status_code == 200, up_xlsx.text
    xlsx_test = await client.post(
        "/api/v1/connections/test",
        headers=headers,
        json={
            "category": "files",
            "connector_type": "xlsx",
            "config": {"file_path": up_xlsx.json()["file_path"], "sheet_name": "Ledger"},
            "secrets": {},
        },
    )
    assert xlsx_test.status_code == 200, xlsx_test.text
    assert xlsx_test.json()["success"] is True
    assert "Ledger" in xlsx_test.json()["available_tables"]

    # 3. Path traversal rejection
    bad_test = await client.post(
        "/api/v1/connections/test",
        headers=headers,
        json={
            "category": "files",
            "connector_type": "csv_txt",
            "config": {"file_path": "../../etc/passwd", "delimiter": ","},
            "secrets": {},
        },
    )
    assert bad_test.status_code == 200
    assert bad_test.json()["success"] is False


@pytest.mark.asyncio
async def test_external_tools_mock_and_stub_connectors(client: AsyncClient) -> None:
    admin_token = await _login(client, settings.bootstrap_admin_email, settings.bootstrap_admin_password)
    headers = {"Authorization": f"Bearer {admin_token}"}

    # Jira Mock Mode test
    jira_test = await client.post(
        "/api/v1/connections/test",
        headers=headers,
        json={
            "category": "external_tools",
            "connector_type": "jira",
            "config": {"base_url": "https://jira.example.com", "email": "qa@teliv.io", "project_key": "TELIV", "mock_mode": True},
            "secrets": {"api_token": "jira-secret-token-123"},
        },
    )
    assert jira_test.status_code == 200
    assert jira_test.json()["success"] is True
    assert "jira-secret-token-123" not in jira_test.text

    # Hardcoded Stub test (SAP HANA)
    hana_test = await client.post(
        "/api/v1/connections/test",
        headers=headers,
        json={
            "category": "databases",
            "connector_type": "sap_hana",
            "config": {"host": "hana.corp", "port": 30015, "database": "HXE", "username": "SYSTEM"},
            "secrets": {"password": "HanaSecretPassword!"},
        },
    )
    assert hana_test.status_code == 200
    data = hana_test.json()
    assert data["success"] is True
    assert data["is_stub"] is True
    assert "HanaSecretPassword!" not in hana_test.text
