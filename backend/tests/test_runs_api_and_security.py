import io
import os
import subprocess
import sys
from pathlib import Path

import pytest
from httpx import AsyncClient
from starlette.testclient import TestClient

from app.core.config import settings
from app.engine.sql_sandbox import SqlSandboxError, compile_transform_expr, validate_sql_expression


async def _login(client: AsyncClient, email: str, password: str) -> str:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


@pytest.mark.parametrize(
    "malicious_expr",
    [
        "1=1; DROP TABLE users;--",
        "amount > 0 UNION SELECT password_hash FROM users",
        "status = 'A' OR EXISTS(SELECT * FROM read_csv('/etc/passwd'))",
        "1=1; ATTACH '/tmp/evil.db' AS evil;",
        "COPY (SELECT 1) TO '/tmp/pwn.csv'",
        "id = 1 /* block comment */",
        "PRAGMA memory_limit='1GB'",
    ],
)
def test_sql_sandbox_rejects_injection(malicious_expr: str) -> None:
    with pytest.raises(SqlSandboxError):
        validate_sql_expression(malicious_expr, allowed_columns={"id", "amount", "status"})


def test_sql_sandbox_rejects_malicious_transform_rule() -> None:
    with pytest.raises(SqlSandboxError):
        compile_transform_expr("amount", "CASE WHEN 1=1 THEN 1 ELSE 0 END; DROP TABLE test_runs;", {"amount"})


@pytest.mark.asyncio
async def test_runs_api_e2e_isolation_and_evidence_pagination(client: AsyncClient) -> None:
    admin_token = await _login(client, settings.bootstrap_admin_email, settings.bootstrap_admin_password)
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    beta_token = await _login(client, "tester.beta@teliv.io", "TelivBeta#2026!")
    beta_headers = {"Authorization": f"Bearer {beta_token}"}

    projects = (await client.get("/api/v1/projects", headers=admin_headers)).json()
    alpha = next(p for p in projects if p["slug"] == "project-alpha")

    # Upload 2 CSV files into sandboxed UPLOAD_ROOT
    src_buf = io.BytesIO(b"id,name,amt\n1,alice,100\n2,bob,200\n3,charlie,300\n")
    tgt_buf = io.BytesIO(b"id,name,amt\n1,alice,100\n2,bob,250\n4,dave,400\n")

    up_src = await client.post("/api/v1/connections/upload", headers=admin_headers, files={"file": ("m3_src.csv", src_buf, "text/csv")})
    up_tgt = await client.post("/api/v1/connections/upload", headers=admin_headers, files={"file": ("m3_tgt.csv", tgt_buf, "text/csv")})
    assert up_src.status_code == 200 and up_tgt.status_code == 200

    c_src = await client.post(
        "/api/v1/connections",
        headers=admin_headers,
        json={
            "name": "M3 Source CSV",
            "category": "files",
            "connector_type": "csv_txt",
            "config": {"file_path": up_src.json()["file_path"], "delimiter": ",", "has_header": True},
            "project_ids": [alpha["id"]],
        },
    )
    c_tgt = await client.post(
        "/api/v1/connections",
        headers=admin_headers,
        json={
            "name": "M3 Target CSV",
            "category": "files",
            "connector_type": "csv_txt",
            "config": {"file_path": up_tgt.json()["file_path"], "delimiter": ",", "has_header": True},
            "project_ids": [alpha["id"]],
        },
    )
    assert c_src.status_code == 201 and c_tgt.status_code == 201

    tc_resp = await client.post(
        "/api/v1/test-cases",
        headers=admin_headers,
        json={
            "project_id": alpha["id"],
            "name": "M3 E2E Orders Recon",
            "description": "Compare source vs target CSV",
            "test_type": "RECONCILIATION",
            "source_connection_id": c_src.json()["id"],
            "source_config_json": {"filters": {}},
            "target_connection_id": c_tgt.json()["id"],
            "target_config_json": {"filters": {}},
            "primary_keys_json": ["id"],
            "column_mappings_json": [
                {"source_col": "name", "target_col": "name"},
                {"source_col": "amt", "target_col": "amt"},
            ],
            "validations_json": {"count": True, "unique": True, "duplicates": True, "orphans": True, "mismatch": True, "null": True},
        },
    )
    assert tc_resp.status_code == 201, tc_resp.text
    tc_id = tc_resp.json()["id"]

    # Cross-project isolation: Beta user cannot trigger or view Alpha test case
    beta_trigger = await client.post(f"/api/v1/runs/trigger/{tc_id}", headers=beta_headers)
    assert beta_trigger.status_code == 403

    # Trigger valid run
    trig = await client.post(f"/api/v1/runs/trigger/{tc_id}", headers=admin_headers)
    assert trig.status_code in (200, 201, 202), trig.text
    run_id = trig.json()["id"]

    # Poll status (BackgroundTasks runs within ASGI scope)
    status_resp = await client.get(f"/api/v1/runs/{run_id}/status", headers=admin_headers)
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["status"] == "FAIL"
    assert status_data["progress_pct"] == 100
    assert status_data["summary_metrics_json"]["mismatched_key_count"] == 1
    assert status_data["summary_metrics_json"]["source_orphan_count"] == 1
    assert status_data["summary_metrics_json"]["target_orphan_count"] == 1

    # Paginated evidence endpoint
    ev_resp = await client.get(f"/api/v1/runs/{run_id}/evidence/mismatches?offset=0&limit=10", headers=admin_headers)
    assert ev_resp.status_code == 200, ev_resp.text
    ev_data = ev_resp.json()
    assert ev_data["total_rows"] == 1
    assert len(ev_data["rows"]) == 1

    # Path traversal / unallowed artifact rejected
    bad_art = await client.get(f"/api/v1/runs/{run_id}/evidence/..%2Fsecret", headers=admin_headers)
    assert bad_art.status_code in (400, 404, 422)

    # Cross-project isolation on status & evidence
    assert (await client.get(f"/api/v1/runs/{run_id}/status", headers=beta_headers)).status_code == 403
    assert (await client.get(f"/api/v1/runs/{run_id}/evidence/mismatches", headers=beta_headers)).status_code == 403


def test_websocket_run_progress_auth_and_stream(tmp_path: Path) -> None:
    """Verify WebSocket rejects missing auth and streams live/terminal run state."""
    from app.db.base import Base
    from app.db.seed import seed_defaults
    from app.main import create_app

    import asyncio
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from app.db.session import get_db

    db_file = tmp_path / "ws_test.db"
    test_url = f"sqlite+aiosqlite:///{db_file}"
    engine = create_async_engine(test_url, future=True)

    async def _prep() -> None:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
        async with sf() as s:
            await seed_defaults(s)

    asyncio.run(_prep())
    sf = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    app = create_app(run_seed_on_startup=False)

    async def _override():
        async with sf() as s:
            yield s

    app.dependency_overrides[get_db] = _override

    with TestClient(app) as tc:
        login = tc.post(
            "/api/v1/auth/login",
            json={"email": settings.bootstrap_admin_email, "password": settings.bootstrap_admin_password},
        )
        assert login.status_code == 200
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        projects = tc.get("/api/v1/projects", headers=headers).json()
        alpha = next(p for p in projects if p["slug"] == "project-alpha")

        up = tc.post(
            "/api/v1/connections/upload",
            headers=headers,
            files={"file": ("ws_dq.csv", b"id,amt\n1,10\n2,20\n", "text/csv")},
        )
        conn_r = tc.post(
            "/api/v1/connections",
            headers=headers,
            json={
                "name": "WS DQ CSV",
                "category": "files",
                "connector_type": "csv_txt",
                "config": {"file_path": up.json()["file_path"], "delimiter": ",", "has_header": True},
                "project_ids": [alpha["id"]],
            },
        )
        tc_r = tc.post(
            "/api/v1/test-cases",
            headers=headers,
            json={
                "project_id": alpha["id"],
                "name": "WS DQ Test",
                "test_type": "DATA_QUALITY",
                "source_connection_id": conn_r.json()["id"],
                "source_config_json": {},
                "dq_rules_json": [{"id": "nn1", "name": "ID NN", "rule_type": "NOT_NULL", "column": "id", "params": {}}],
            },
        )
        run_r = tc.post(f"/api/v1/runs/trigger/{tc_r.json()['id']}", headers=headers)
        run_id = run_r.json()["id"]

        # Unauthenticated WebSocket rejected
        with pytest.raises(Exception):
            with tc.websocket_connect(f"/api/v1/runs/{run_id}/ws"):
                pass

        # Authenticated WebSocket streams terminal payload
        with tc.websocket_connect(f"/api/v1/runs/{run_id}/ws?token={token}") as ws:
            msg = ws.receive_json()
            assert msg["run_id"] == run_id
            assert msg["progress_pct"] == 100
            assert msg["status"] == "PASS"

    asyncio.run(engine.dispose())


def test_alembic_upgrade_head_clean(tmp_path: Path) -> None:
    alembic_exe = Path(sys.executable).parent / "alembic.exe"
    backend_dir = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite+aiosqlite:///{tmp_path / 'alembic_m3.db'}"
    res = subprocess.run([str(alembic_exe), "upgrade", "head"], cwd=str(backend_dir), env=env, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr + res.stdout
