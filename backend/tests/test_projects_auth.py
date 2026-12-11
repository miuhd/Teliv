import pytest
from httpx import AsyncClient

from app.core.config import settings


async def _login(client: AsyncClient, email: str, password: str) -> str:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


@pytest.mark.asyncio
async def test_unauthenticated_requests_return_401(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    assert (await client.get("/api/v1/projects")).status_code == 401
    assert (await client.get("/api/v1/users")).status_code == 401
    assert (await client.get("/api/v1/roles")).status_code == 401


@pytest.mark.asyncio
async def test_login_invalid_password_returns_401(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": settings.bootstrap_admin_email, "password": "wrong-password"},
    )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_project_isolation_between_team_a_and_team_b(client: AsyncClient) -> None:
    admin_token = await _login(client, settings.bootstrap_admin_email, settings.bootstrap_admin_password)
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    # Admin sees seeded Project Alpha and Project Beta
    projects_resp = await client.get("/api/v1/projects", headers=admin_headers)
    assert projects_resp.status_code == 200
    projects = projects_resp.json()
    alpha = next(p for p in projects if p["slug"] == "project-alpha")
    beta = next(p for p in projects if p["slug"] == "project-beta")

    # Seeded Team A tester is only assigned to Project Alpha
    alpha_token = await _login(client, "tester.alpha@teliv.io", "TelivTester#2026!")
    alpha_headers = {"Authorization": f"Bearer {alpha_token}"}

    my_projects = (await client.get("/api/v1/projects", headers=alpha_headers)).json()
    assert [p["id"] for p in my_projects] == [alpha["id"]]

    # Accessing Project Alpha succeeds
    assert (await client.get(f"/api/v1/projects/{alpha['id']}", headers=alpha_headers)).status_code == 200

    # Accessing Project Beta or its members is strictly forbidden
    assert (await client.get(f"/api/v1/projects/{beta['id']}", headers=alpha_headers)).status_code == 403
    assert (await client.get(f"/api/v1/projects/{beta['id']}/members", headers=alpha_headers)).status_code == 403
