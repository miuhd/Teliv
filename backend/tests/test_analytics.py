import pytest
from httpx import AsyncClient

from app.core.config import settings


async def _login(client: AsyncClient, email: str, password: str) -> str:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


@pytest.mark.asyncio
async def test_audit_logs_and_analytics_are_project_scoped_and_scrubbed(client: AsyncClient) -> None:
    admin_token = await _login(client, settings.bootstrap_admin_email, settings.bootstrap_admin_password)
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    projects = (await client.get("/api/v1/projects", headers=admin_headers)).json()
    alpha = next(p for p in projects if p["slug"] == "project-alpha")
    beta = next(p for p in projects if p["slug"] == "project-beta")

    # Assign a new user to Project Beta (generates Project Beta audit log)
    roles = (await client.get("/api/v1/roles", headers=admin_headers)).json()
    tester_role = next(r for r in roles if r["name"] == "Tester")
    await client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "email": "beta.user@teliv.io",
            "full_name": "Beta User",
            "password": "VerySecretBetaPassword#99",
            "project_id": beta["id"],
            "role_id": tester_role["id"],
        },
    )

    # Team A PM can view Project Alpha analytics, but is blocked from Project Beta
    pm_token = await _login(client, "pm.alpha@teliv.io", "TelivPM#2026!")
    pm_headers = {"Authorization": f"Bearer {pm_token}"}

    alpha_logs = await client.get(f"/api/v1/analytics/audit-logs?project_id={alpha['id']}", headers=pm_headers)
    assert alpha_logs.status_code == 200
    assert all(item["project_id"] == alpha["id"] for item in alpha_logs.json()["items"])

    beta_logs_as_pm = await client.get(f"/api/v1/analytics/audit-logs?project_id={beta['id']}", headers=pm_headers)
    assert beta_logs_as_pm.status_code == 403

    # Admin inspects Project Beta logs and verifies zero secret leakage
    beta_logs = await client.get(f"/api/v1/analytics/audit-logs?project_id={beta['id']}", headers=admin_headers)
    assert beta_logs.status_code == 200
    serialized = beta_logs.text
    assert "VerySecretBetaPassword#99" not in serialized

    summary = await client.get(f"/api/v1/analytics/summary?project_id={beta['id']}", headers=admin_headers)
    assert summary.status_code == 200
    data = summary.json()
    assert data["total_events"] >= 1
    assert "action_breakdown" in data
    assert "timeline" in data
