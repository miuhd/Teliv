import io
from time import perf_counter

import pytest
from httpx import AsyncClient

from app.core.config import Settings, settings
from app.worker import celery_app as celery_mod


async def _login(client: AsyncClient, email: str, password: str) -> str:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


@pytest.mark.asyncio
async def test_settings_has_use_celery_default_false() -> None:
    fresh = Settings(_env_file=None)
    assert fresh.use_celery is False


@pytest.mark.asyncio
async def test_trigger_endpoints_return_202_under_half_second_with_use_celery_false(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.api.routes import runs as runs_route
    from app.api.routes import suites as suites_route

    # Simulate local development mode (non-test) with USE_CELERY=False
    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(settings, "use_celery", False)

    # Assert Celery inspect is NEVER invoked on trigger requests
    def _forbidden_inspect(*args, **kwargs):
        raise AssertionError("celery_app.control.inspect() must NOT run when USE_CELERY=False")

    monkeypatch.setattr(celery_mod.celery_app.control, "inspect", _forbidden_inspect)

    # Isolate pure HTTP trigger path from ASGI inline BackgroundTasks completion wait
    dispatched: list[str] = []

    async def _noop_run(run_id: str, _factory) -> None:
        dispatched.append(f"run:{run_id}")

    async def _noop_suite(suite_run_id: str, _factory) -> None:
        dispatched.append(f"suite:{suite_run_id}")

    monkeypatch.setattr(runs_route, "execute_test_run_with_factory", _noop_run)
    monkeypatch.setattr(suites_route, "execute_suite_run_with_factory", _noop_suite)

    token = await _login(client, settings.bootstrap_admin_email, settings.bootstrap_admin_password)
    headers = {"Authorization": f"Bearer {token}"}
    proj = (await client.get("/api/v1/projects", headers=headers)).json()[0]
    project_id = proj["id"]

    up = await client.post(
        "/api/v1/connections/upload",
        headers=headers,
        files={"file": ("instant.csv", io.BytesIO(b"id,val\n1,ok\n"), "text/csv")},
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

    tc = (
        await client.post(
            "/api/v1/test-cases",
            headers=headers,
            json={
                "project_id": project_id,
                "name": "Instant Trigger DQ",
                "test_type": "DATA_QUALITY",
                "source_connection_id": conn["id"],
                "dq_rules_json": [{"id": "r1", "column": "val", "rule_type": "NOT_NULL"}],
            },
        )
    ).json()

    suite = (
        await client.post(
            "/api/v1/suites",
            headers=headers,
            json={
                "project_id": project_id,
                "name": "Instant Trigger Suite",
                "execution_mode": "PARALLEL",
                "test_case_ids": [tc["id"]],
            },
        )
    ).json()

    # Measure TestRun trigger latency
    t0 = perf_counter()
    tr_resp = await client.post(f"/api/v1/runs/trigger/{tc['id']}", headers=headers)
    tr_elapsed = perf_counter() - t0
    assert tr_resp.status_code == 202, tr_resp.text
    tr_data = tr_resp.json()
    assert tr_data["status"] == "QUEUED"
    assert tr_data["progress_pct"] == 0
    assert tr_elapsed < 0.5, f"POST /trigger took {tr_elapsed:.3f}s (>= 0.5s)"

    # Measure SuiteRun trigger latency
    t1 = perf_counter()
    sr_resp = await client.post(f"/api/v1/suites/{suite['id']}/run", headers=headers)
    sr_elapsed = perf_counter() - t1
    assert sr_resp.status_code == 202, sr_resp.text
    assert sr_resp.json()["status"] == "QUEUED"
    assert sr_elapsed < 0.5, f"POST /suites/.../run took {sr_elapsed:.3f}s (>= 0.5s)"

    assert f"run:{tr_data['id']}" in dispatched
    assert f"suite:{sr_resp.json()['id']}" in dispatched


def test_has_active_celery_worker_ttl_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    celery_mod.reset_celery_worker_cache()
    monkeypatch.setattr(settings, "app_env", "development")

    # 1. With use_celery=False: instant False, zero calls to inspect()
    monkeypatch.setattr(settings, "use_celery", False)
    calls = 0

    class _FakeInspect:
        def ping(self):
            nonlocal calls
            calls += 1
            return {"worker1": {"ok": "pong"}}

    monkeypatch.setattr(celery_mod.celery_app.control, "inspect", lambda timeout=0.3: _FakeInspect())

    assert celery_mod.has_active_celery_worker() is False
    assert calls == 0

    # 2. With use_celery=True: inspect() runs once and caches for 30s
    celery_mod.reset_celery_worker_cache()
    monkeypatch.setattr(settings, "use_celery", True)
    assert celery_mod.has_active_celery_worker() is True
    assert celery_mod.has_active_celery_worker() is True
    assert calls == 1

    celery_mod.reset_celery_worker_cache()
