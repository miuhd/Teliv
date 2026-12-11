import hashlib
import io
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.core.config import settings


async def _login(client: AsyncClient, email: str, password: str) -> str:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


@pytest.mark.asyncio
async def test_chunked_upload_protocol_cleanup_and_size_limit(
    client: AsyncClient, tmp_path: Path, monkeypatch
) -> None:
    import app.connectors.tester as tester_mod

    monkeypatch.setattr(tester_mod, "UPLOAD_ROOT", tmp_path.resolve())
    token = await _login(client, settings.bootstrap_admin_email, settings.bootstrap_admin_password)
    headers = {"Authorization": f"Bearer {token}"}
    projects = (await client.get("/api/v1/projects", headers=headers)).json()
    alpha_id = next(p["id"] for p in projects if p["slug"] == "project-alpha")
    beta_id = next(p["id"] for p in projects if p["slug"] == "project-beta")

    # 1. Rejects > 50GB (MAX_UPLOAD_BYTES) with 413
    oversized = await client.post(
        "/api/v1/connections/upload/init",
        headers=headers,
        json={
            "project_id": alpha_id,
            "filename": "huge_51gb.parquet",
            "total_size_bytes": settings.max_upload_bytes + 1,
            "total_chunks": 5200,
        },
    )
    assert oversized.status_code == 413, oversized.text

    # 2. Multi-chunk init -> chunk -> complete assembly integrity check
    part0 = b"id,city,amount\n1,NYC,100.50\n"
    part1 = b"2,SFO,250.75\n3,BLR,99.00\n"
    part2 = b"4,LON,410.25\n"
    full_bytes = part0 + part1 + part2

    init_resp = await client.post(
        "/api/v1/connections/upload/init",
        headers=headers,
        json={
            "project_id": alpha_id,
            "filename": "../dirty/large_orders.csv",
            "total_size_bytes": len(full_bytes),
            "total_chunks": 3,
        },
    )
    assert init_resp.status_code == 200, init_resp.text
    upload_id = init_resp.json()["upload_id"]
    assert init_resp.json()["chunk_size_bytes"] >= 1024 * 1024

    for idx, chunk in enumerate((part0, part1, part2)):
        c_resp = await client.post(
            "/api/v1/connections/upload/chunk",
            headers=headers,
            data={"upload_id": upload_id, "chunk_index": str(idx)},
            files={"file": (f"chunk_{idx}.bin", io.BytesIO(chunk), "application/octet-stream")},
        )
        assert c_resp.status_code == 200, c_resp.text

    complete_resp = await client.post(
        "/api/v1/connections/upload/complete",
        headers=headers,
        json={"upload_id": upload_id},
    )
    assert complete_resp.status_code == 200, complete_resp.text
    comp_data = complete_resp.json()
    assert comp_data["filename"] == "large_orders.csv"
    assert comp_data["size_bytes"] == len(full_bytes)
    assert not (tmp_path / ".tmp" / upload_id).exists()

    assembled = (tmp_path / comp_data["file_path"]).resolve()
    assert assembled.is_relative_to(tmp_path.resolve())
    assert hashlib.sha256(assembled.read_bytes()).hexdigest() == hashlib.sha256(full_bytes).hexdigest()

    # 3. Cancelled upload DELETE cleans up .tmp/{upload_id}
    cancel_init = await client.post(
        "/api/v1/connections/upload/init",
        headers=headers,
        json={
            "project_id": alpha_id,
            "filename": "cancelled.csv",
            "total_size_bytes": len(part0),
            "total_chunks": 1,
        },
    )
    assert cancel_init.status_code == 200
    cancel_id = cancel_init.json()["upload_id"]
    assert (tmp_path / ".tmp" / cancel_id).exists()
    del_resp = await client.delete(f"/api/v1/connections/upload/{cancel_id}", headers=headers)
    assert del_resp.status_code == 204
    assert not (tmp_path / ".tmp" / cancel_id).exists()

    # 4. Cross-project RBAC blocked on /upload/init
    beta_token = await _login(client, "tester.beta@teliv.io", "TelivBeta#2026!")
    beta_headers = {"Authorization": f"Bearer {beta_token}"}
    rbac_resp = await client.post(
        "/api/v1/connections/upload/init",
        headers=beta_headers,
        json={
            "project_id": alpha_id,
            "filename": "unauthorized.csv",
            "total_size_bytes": 10,
            "total_chunks": 1,
        },
    )
    assert rbac_resp.status_code == 403
    assert beta_id  # referenced

    # 5. Guardrail 3: Enforce cumulative MAX_UPLOAD_BYTES on actual bytes written in /upload/chunk
    # Even if /init header claims small total_size_bytes, exceeding cap across chunks returns 413 and cleans staging
    monkeypatch.setattr(type(settings), "max_upload_bytes", property(lambda _self: 1000))
    spoof_init = await client.post(
        "/api/v1/connections/upload/init",
        headers=headers,
        json={
            "project_id": alpha_id,
            "filename": "spoofed.csv",
            "total_size_bytes": 500,
            "total_chunks": 2,
        },
    )
    assert spoof_init.status_code == 200
    spoof_id = spoof_init.json()["upload_id"]
    c0 = await client.post(
        "/api/v1/connections/upload/chunk",
        headers=headers,
        data={"upload_id": spoof_id, "chunk_index": "0"},
        files={"file": ("c0.bin", io.BytesIO(b"A" * 600), "application/octet-stream")},
    )
    assert c0.status_code == 200
    c1 = await client.post(
        "/api/v1/connections/upload/chunk",
        headers=headers,
        data={"upload_id": spoof_id, "chunk_index": "1"},
        files={"file": ("c1.bin", io.BytesIO(b"B" * 600), "application/octet-stream")},
    )
    assert c1.status_code == 413, c1.text
    assert not (tmp_path / ".tmp" / spoof_id).exists()


@pytest.mark.asyncio
async def test_zero_copy_local_path_security_and_duckdb_tuning(
    client: AsyncClient, tmp_path: Path, monkeypatch
) -> None:
    import app.connectors.tester as tester_mod

    upload_dir = (tmp_path / "uploads").resolve()
    allowed_dir = (tmp_path / "lakehouse_mount").resolve()
    forbidden_dir = (tmp_path / "host_secrets").resolve()
    upload_dir.mkdir()
    allowed_dir.mkdir()
    forbidden_dir.mkdir()

    local_csv = allowed_dir / "warehouse_50gb_sample.csv"
    local_csv.write_text("id,region,total\n10,APAC,500\n20,EMEA,900\n", encoding="utf-8")
    secret_file = forbidden_dir / "shadow.csv"
    secret_file.write_text("user,password\nroot,toor\n", encoding="utf-8")

    monkeypatch.setattr(tester_mod, "UPLOAD_ROOT", upload_dir)
    monkeypatch.setattr(settings, "teliv_allowed_data_dirs", str(allowed_dir))

    # Guardrail 1: Default duckdb_memory_limit is "2GB"
    from app.core.config import Settings

    assert Settings().duckdb_memory_limit == "2GB"

    token = await _login(client, settings.bootstrap_admin_email, settings.bootstrap_admin_password)
    headers = {"Authorization": f"Bearer {token}"}
    projects = (await client.get("/api/v1/projects", headers=headers)).json()
    alpha_id = next(p["id"] for p in projects if p["slug"] == "project-alpha")

    # 1. DuckDB session configures memory_limit and preserve_insertion_order = false
    con = tester_mod.open_duckdb()
    try:
        pio = con.execute("SELECT current_setting('preserve_insertion_order')").fetchone()[0]
        mem = con.execute("SELECT current_setting('memory_limit')").fetchone()[0]
        assert pio is False or str(pio).lower() == "false"
        assert "GiB" in str(mem) or "GB" in str(mem)
    finally:
        con.close()

    # 2. List local files returns files inside TELIV_ALLOWED_DATA_DIRS cleanly
    lf_resp = await client.get(f"/api/v1/connections/local-files?project_id={alpha_id}", headers=headers)
    assert lf_resp.status_code == 200, lf_resp.text
    files_found = lf_resp.json()
    assert any(f["name"] == "warehouse_50gb_sample.csv" for f in files_found)
    assert not any("shadow.csv" in f["file_path"] for f in files_found)

    # 3. Create zero-copy FILE connection pointing directly to allowed_dir file (without copying)
    create_ok = await client.post(
        "/api/v1/connections",
        headers=headers,
        json={
            "category": "files",
            "connector_type": "csv_txt",
            "config": {"file_path": str(local_csv), "delimiter": ",", "has_header": True},
            "project_ids": [alpha_id],
        },
    )
    assert create_ok.status_code == 201, create_ok.text
    conn_id = create_ok.json()["id"]
    assert create_ok.json()["name"] == "warehouse_50gb_sample.csv"

    cols_resp = await client.get(
        f"/api/v1/connections/{conn_id}/columns?project_id={alpha_id}", headers=headers
    )
    assert cols_resp.status_code == 200, cols_resp.text
    assert [c["name"] for c in cols_resp.json()["columns"]] == ["id", "region", "total"]

    # Guardrail 2: Verify recon_engine writes mismatches.parquet via DuckDB COPY without Python executemany/fetchall loop
    from unittest.mock import patch
    from app.engine import recon_engine

    src_p = allowed_dir / "mm_src.csv"
    tgt_p = allowed_dir / "mm_tgt.csv"
    src_p.write_text("id,amt,note\n1,100,ok\n2,200,old\n", encoding="utf-8")
    tgt_p.write_text("id,amt,note\n1,100,ok\n2,250,new\n", encoding="utf-8")
    ev_dir = tmp_path / "ev_copy"
    with patch.object(recon_engine, "write_parquet_from_query", wraps=recon_engine.write_parquet_from_query) as spy_wp:
        res = recon_engine.run_reconciliation(
            {"connector_type": "csv_txt", "config": {"file_path": str(src_p), "delimiter": ",", "has_header": True}},
            {"connector_type": "csv_txt", "config": {"file_path": str(tgt_p), "delimiter": ",", "has_header": True}},
            {
                "primary_keys": ["id"],
                "column_mappings": [
                    {"source_col": "id", "target_col": "id"},
                    {"source_col": "amt", "target_col": "amt"},
                    {"source_col": "note", "target_col": "note"},
                ],
            },
            ev_dir,
        )
    assert res["summary_metrics"]["mismatched_key_count"] == 1
    assert res["summary_metrics"]["column_mismatch_counts"] == {"amt": 1, "note": 1}
    assert any(call.args[2].name == "mismatches.parquet" and "mm_out" not in call.args[1] for call in spy_wp.call_args_list)

    # 4. Reject outside TELIV_ALLOWED_DATA_DIRS or path traversal with 403
    for bad_path in (str(secret_file), "../../etc/passwd", str(allowed_dir / ".." / "host_secrets" / "shadow.csv")):
        bad_create = await client.post(
            "/api/v1/connections",
            headers=headers,
            json={
                "category": "files",
                "connector_type": "csv_txt",
                "config": {"file_path": bad_path, "delimiter": ","},
                "project_ids": [alpha_id],
            },
        )
        assert bad_create.status_code == 403, f"Expected 403 for {bad_path}, got {bad_create.status_code}"
