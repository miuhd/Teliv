import io
from unittest.mock import MagicMock, patch

import pytest
from httpx import AsyncClient

from app.core.config import settings


async def _login(client: AsyncClient, email: str, password: str) -> str:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


@pytest.mark.asyncio
async def test_file_connection_auto_derives_name_and_handles_duplicates(client: AsyncClient) -> None:
    token = await _login(client, settings.bootstrap_admin_email, settings.bootstrap_admin_password)
    headers = {"Authorization": f"Bearer {token}"}

    projects = (await client.get("/api/v1/projects", headers=headers)).json()
    alpha_id = next(p["id"] for p in projects if p["slug"] == "project-alpha")

    up = await client.post(
        "/api/v1/connections/upload",
        headers=headers,
        files={"file": ("orders_2026.csv", io.BytesIO(b"id,amt\n1,100\n"), "text/csv")},
    )
    assert up.status_code == 200, up.text
    fp = up.json()["file_path"]

    # 1. Create file connection WITHOUT name (category="files") -> derives orders_2026.csv
    c1 = await client.post(
        "/api/v1/connections",
        headers=headers,
        json={
            "category": "files",
            "connector_type": "csv_txt",
            "config": {"file_path": fp, "delimiter": ",", "has_header": True},
            "project_ids": [alpha_id],
        },
    )
    assert c1.status_code == 201, c1.text
    assert c1.json()["name"] == "orders_2026.csv"

    # 2. Second file connection with same filename & blank name (also testing category="FILE" alias) -> auto-suffixes cleanly
    c2 = await client.post(
        "/api/v1/connections",
        headers=headers,
        json={
            "name": "",
            "category": "FILE",
            "connector_type": "csv_txt",
            "config": {"file_path": fp, "delimiter": ",", "has_header": True},
            "project_ids": [alpha_id],
        },
    )
    assert c2.status_code == 201, c2.text
    assert c2.json()["category"] == "files"
    assert c2.json()["name"].startswith("orders_2026.csv")
    assert c2.json()["name"] != "orders_2026.csv"

    # 3. Non-file connection WITHOUT name must fail validation
    bad_non_file = await client.post(
        "/api/v1/connections",
        headers=headers,
        json={
            "category": "databases",
            "connector_type": "postgresql",
            "config": {"host": "localhost", "port": 5432, "database": "db", "username": "u"},
            "project_ids": [alpha_id],
        },
    )
    assert bad_non_file.status_code in (400, 422)


@pytest.mark.asyncio
async def test_email_smtp_connector_encryption_test_and_project_mailer(client: AsyncClient) -> None:
    from app.core.mailer import clear_outbox, get_outbox

    token = await _login(client, settings.bootstrap_admin_email, settings.bootstrap_admin_password)
    headers = {"Authorization": f"Bearer {token}"}
    projects = (await client.get("/api/v1/projects", headers=headers)).json()
    alpha_id = next(p["id"] for p in projects if p["slug"] == "project-alpha")

    # 1. Registry includes email_smtp as LIVE under external_tools
    catalog = (await client.get("/api/v1/connections/catalog", headers=headers)).json()
    smtp_meta = next((c for c in catalog if c["connector_type"] == "email_smtp"), None)
    assert smtp_meta is not None
    assert smtp_meta["category"] == "external_tools"
    assert smtp_meta["is_stub"] is False

    # 2. Test endpoint rejects CRLF header injection in smtp_from
    bad_test = await client.post(
        "/api/v1/connections/test",
        headers=headers,
        json={
            "category": "external_tools",
            "connector_type": "email_smtp",
            "config": {
                "smtp_host": "smtp.office365.com",
                "smtp_port": 587,
                "smtp_from": "alerts@teliv.io\r\nBcc: pwn@evil.com",
                "smtp_user": "alerts@teliv.io",
                "smtp_tls": True,
                "mock_mode": True,
            },
            "secrets": {"smtp_password": "TopSecretSmtpPassword!99"},
        },
    )
    assert bad_test.status_code == 200
    assert bad_test.json()["success"] is False

    # 3. Valid Mock Mode connection test passes
    ok_test = await client.post(
        "/api/v1/connections/test",
        headers=headers,
        json={
            "category": "external_tools",
            "connector_type": "email_smtp",
            "config": {
                "smtp_host": "smtp.office365.com",
                "smtp_port": 587,
                "smtp_from": "teliv-alerts@company.com",
                "smtp_user": "teliv-alerts@company.com",
                "smtp_tls": True,
                "mock_mode": True,
            },
            "secrets": {"smtp_password": "TopSecretSmtpPassword!99"},
        },
    )
    assert ok_test.status_code == 200
    assert ok_test.json()["success"] is True
    assert ok_test.json()["simulated"] is True
    assert "Mock Mode" in ok_test.json()["message"]

    # 4. Save live-mode email_smtp connection -> smtp_password encrypted & never returned
    created = await client.post(
        "/api/v1/connections",
        headers=headers,
        json={
            "name": "Corporate SMTP Relay",
            "category": "external_tools",
            "connector_type": "email_smtp",
            "config": {
                "smtp_host": "smtp.office365.com",
                "smtp_port": 587,
                "smtp_from": "teliv-alerts@company.com",
                "smtp_user": "teliv-alerts@company.com",
                "smtp_tls": True,
                "mock_mode": False,
            },
            "secrets": {"smtp_password": "TopSecretSmtpPassword!99"},
            "project_ids": [alpha_id],
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert "smtp_password" in body["secret_fields_set"]
    assert "smtp_password" not in body["config"]
    assert "TopSecretSmtpPassword!99" not in str(body)

    listed = (await client.get(f"/api/v1/connections?project_id={alpha_id}", headers=headers)).json()
    assert "TopSecretSmtpPassword!99" not in str(listed)

    # 5. Run a TestCase with notification_emails_json -> picks up project email_smtp credentials
    up = await client.post(
        "/api/v1/connections/upload",
        headers=headers,
        files={"file": ("smtp_dq.csv", io.BytesIO(b"id,name\n1,alice\n"), "text/csv")},
    )
    file_conn = (
        await client.post(
            "/api/v1/connections",
            headers=headers,
            json={
                "category": "files",
                "connector_type": "csv_txt",
                "config": {"file_path": up.json()["file_path"], "delimiter": ",", "has_header": True},
                "project_ids": [alpha_id],
            },
        )
    ).json()

    tc = (
        await client.post(
            "/api/v1/test-cases",
            headers=headers,
            json={
                "project_id": alpha_id,
                "name": "SMTP DQ Trigger Job",
                "test_type": "DATA_QUALITY",
                "source_connection_id": file_conn["id"],
                "dq_rules_json": [{"id": "r1", "column": "name", "rule_type": "NOT_NULL"}],
                "notification_emails_json": ["stakeholder@company.com"],
            },
        )
    ).json()

    clear_outbox()
    mock_smtp_instance = MagicMock()
    mock_smtp_cls = MagicMock()
    mock_smtp_cls.return_value.__enter__.return_value = mock_smtp_instance

    with patch("app.core.mailer.smtplib.SMTP", mock_smtp_cls):
        run_resp = await client.post(f"/api/v1/runs/trigger/{tc['id']}", headers=headers)
        assert run_resp.status_code == 202
        detail = (await client.get(f"/api/v1/runs/{run_resp.json()['id']}", headers=headers)).json()
        assert detail["status"] == "PASS"

    # Assert smtplib.SMTP was invoked using Project's mapped Corporate SMTP Relay credentials!
    mock_smtp_cls.assert_called_once_with("smtp.office365.com", 587, timeout=10)
    mock_smtp_instance.starttls.assert_called_once()
    mock_smtp_instance.login.assert_called_once_with("teliv-alerts@company.com", "TopSecretSmtpPassword!99")
    mock_smtp_instance.send_message.assert_called_once()
    sent_msg = mock_smtp_instance.send_message.call_args[0][0]
    assert sent_msg["From"] == "teliv-alerts@company.com"
    assert "stakeholder@company.com" in sent_msg["To"]
    assert len(get_outbox()) == 0
