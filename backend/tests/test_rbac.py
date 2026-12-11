import pytest
from httpx import AsyncClient

from app.core.config import settings


async def _login(client: AsyncClient, email: str, password: str) -> str:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


@pytest.mark.asyncio
async def test_tester_cannot_manage_users_or_roles(client: AsyncClient) -> None:
    token = await _login(client, "tester.alpha@teliv.io", "TelivTester#2026!")
    headers = {"Authorization": f"Bearer {token}"}

    create_user = await client.post(
        "/api/v1/users",
        headers=headers,
        json={"email": "x@teliv.io", "full_name": "X", "password": "Password123!"},
    )
    assert create_user.status_code == 403

    create_role = await client.post(
        "/api/v1/roles",
        headers=headers,
        json={"name": "Rogue", "description": "no", "permissions": {}},
    )
    assert create_role.status_code == 403


@pytest.mark.asyncio
async def test_project_manager_can_create_user_in_own_project_only(client: AsyncClient) -> None:
    pm_token = await _login(client, "pm.alpha@teliv.io", "TelivPM#2026!")
    pm_headers = {"Authorization": f"Bearer {pm_token}"}

    # PM sees Project Alpha
    projects = (await client.get("/api/v1/projects", headers=pm_headers)).json()
    assert len(projects) == 1
    alpha_id = projects[0]["id"]

    roles = (await client.get("/api/v1/roles", headers=pm_headers)).json()
    tester_role = next(r for r in roles if r["name"] == "Tester")

    # PM creates a user within Project Alpha scope
    new_user = await client.post(
        "/api/v1/users",
        headers=pm_headers,
        json={
            "email": "new.qa@teliv.io",
            "full_name": "New QA",
            "password": "StrongPassword#2026!",
            "project_id": alpha_id,
            "role_id": tester_role["id"],
        },
    )
    assert new_user.status_code == 201, new_user.text
    body = new_user.json()
    assert "password_hash" not in body
    assert "password" not in body

    # PM cannot create or edit global roles
    role_resp = await client.post(
        "/api/v1/roles",
        headers=pm_headers,
        json={"name": "Elevated", "description": "blocked", "permissions": {"roles.manage": True}},
    )
    assert role_resp.status_code == 403


@pytest.mark.asyncio
async def test_superadmin_custom_role_and_system_role_protection(client: AsyncClient) -> None:
    admin_token = await _login(client, settings.bootstrap_admin_email, settings.bootstrap_admin_password)
    headers = {"Authorization": f"Bearer {admin_token}"}

    # Create a custom role with analytics.view_project only
    role_resp = await client.post(
        "/api/v1/roles",
        headers=headers,
        json={
            "name": "Compliance Auditor",
            "description": "Read-only audit viewer",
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
                "reports.export": True,
            },
        },
    )
    assert role_resp.status_code == 201, role_resp.text
    custom_role = role_resp.json()
    assert custom_role["permissions"]["analytics.view_project"] is True

    # Cannot delete seeded system role
    roles = (await client.get("/api/v1/roles", headers=headers)).json()
    sys_role = next(r for r in roles if r["is_system"])
    del_sys = await client.delete(f"/api/v1/roles/{sys_role['id']}", headers=headers)
    assert del_sys.status_code in (400, 403)
