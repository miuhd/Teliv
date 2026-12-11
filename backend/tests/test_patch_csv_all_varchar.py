from pathlib import Path

import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.engine.dq_engine import run_data_quality
from app.engine.duckdb_manager import read_parquet_page
from app.engine.recon_engine import run_reconciliation


async def _login(client: AsyncClient, email: str, password: str) -> str:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


@pytest.mark.asyncio
async def test_25001_row_dirty_csv_zero_conversion_error_and_leading_zeros(
    client: AsyncClient, tmp_path: Path, monkeypatch
) -> None:
    import app.connectors.tester as tester_mod

    monkeypatch.setattr(tester_mod, "UPLOAD_ROOT", tmp_path.resolve())

    # 1. Registry exposes all_varchar checked by default on csv_txt, noheader, dat, gz
    token = await _login(client, settings.bootstrap_admin_email, settings.bootstrap_admin_password)
    headers = {"Authorization": f"Bearer {token}"}
    catalog = (await client.get("/api/v1/connections/catalog", headers=headers)).json()
    for ctype in ("csv_txt", "noheader", "dat", "gz"):
        meta = next(c for c in catalog if c["connector_type"] == ctype)
        av_field = next((f for f in meta["fields"] if f["key"] == "all_varchar"), None)
        assert av_field is not None, f"Missing all_varchar field on {ctype}"
        assert av_field["default"] is True

    # 2. Generate 25,000 pure-integer rows + row 25,001 with string id="xxxxxxxxxxxxxxxxx" & amt="not_numeric" + malformed line
    src_csv = tmp_path / "dirty_25k_src.csv"
    tgt_csv = tmp_path / "dirty_25k_tgt.csv"
    with src_csv.open("w", encoding="utf-8") as s_fh, tgt_csv.open("w", encoding="utf-8") as t_fh:
        s_fh.write("id,code,amount\n")
        t_fh.write("id,code,amount\n")
        for i in range(1, 25001):
            code = "00123" if i == 1 else f"C{i}"
            s_fh.write(f"{i},{code},{i}.125\n")
            t_fh.write(f"{i},{code},{i}.13\n")
        # Row 25,001: string beyond 20,480 sample window + non-numeric amount!
        s_fh.write("xxxxxxxxxxxxxxxxx,00999,bad_amt\n")
        t_fh.write("xxxxxxxxxxxxxxxxx,00999,100.00\n")
        # Malformed truncated/extra-column line that ignore_errors should tolerate without aborting
        s_fh.write("bad_only_one_column\n")
        t_fh.write("bad_only_one_column\n")

    # Schema discovery & connection test complete cleanly with 0 Conversion Errors
    projects = (await client.get("/api/v1/projects", headers=headers)).json()
    alpha_id = next(p["id"] for p in projects if p["slug"] == "project-alpha")

    conn_resp = await client.post(
        "/api/v1/connections",
        headers=headers,
        json={
            "category": "files",
            "connector_type": "csv_txt",
            "config": {"file_path": src_csv.name, "delimiter": ",", "has_header": True},
            "project_ids": [alpha_id],
        },
    )
    assert conn_resp.status_code == 201, conn_resp.text
    cols_resp = await client.get(
        f"/api/v1/connections/{conn_resp.json()['id']}/columns?project_id={alpha_id}",
        headers=headers,
    )
    assert cols_resp.status_code == 200, cols_resp.text
    cols_info = cols_resp.json()["columns"]
    assert [(c["name"], c["type"]) for c in cols_info] == [
        ("id", "VARCHAR"),
        ("code", "VARCHAR"),
        ("amount", "VARCHAR"),
    ]

    # 3. Full Reconciliation with ROUND:2 transform & tolerance=0.01 succeeds & catches row 25,001 cleanly
    recon_ev = tmp_path / "recon_ev"
    recon_res = run_reconciliation(
        source_spec={"connector_type": "csv_txt", "config": {"file_path": str(src_csv), "delimiter": ",", "has_header": True}},
        target_spec={"connector_type": "csv_txt", "config": {"file_path": str(tgt_csv), "delimiter": ",", "has_header": True}},
        config={
            "primary_keys": ["id"],
            "column_mappings": [
                {"source_col": "code", "target_col": "code"},
                {"source_col": "amount", "target_col": "amount", "transform_rule": "ROUND:2", "tolerance": 0.01},
            ],
        },
        evidence_dir=recon_ev,
        extra_allowed_roots=[tmp_path],
    )
    assert recon_res["status"] == "FAIL"
    assert recon_res["summary_metrics"]["exact_match_count"] == 25000
    assert recon_res["summary_metrics"]["mismatched_key_count"] == 1
    assert recon_res["summary_metrics"]["column_mismatch_counts"]["amount"] == 1
    # Verify leading zeros ('00123') were preserved in VARCHAR matched_sample output
    sample_page = read_parquet_page(recon_ev, "matched_sample", offset=0, limit=10, allowed_root=tmp_path)
    mm_page = read_parquet_page(recon_ev, "mismatches", offset=0, limit=10, allowed_root=tmp_path)
    assert "xxxxxxxxxxxxxxxxx" in mm_page["rows"][0]["primary_key"]
    assert sample_page["total_rows"] == 10

    # 4. Full Data Quality run (MIN_MAX_RANGE + CUSTOM_SQL_ASSERTION) succeeds & flags row 25,001 cleanly
    dq_ev = tmp_path / "dq_ev"
    dq_res = run_data_quality(
        source_spec={"connector_type": "csv_txt", "config": {"file_path": str(src_csv), "delimiter": ",", "has_header": True}},
        dq_rules=[
            {"id": "rng", "name": "Amount Range", "rule_type": "MIN_MAX_RANGE", "column": "amount", "params": {"min": 0, "max": 100000}},
            {"id": "sql", "name": "Positive Amount", "rule_type": "CUSTOM_SQL_ASSERTION", "column": "", "params": {"expression": "amount > 0"}},
        ],
        evidence_dir=dq_ev,
        extra_allowed_roots=[tmp_path],
    )
    assert dq_res["status"] == "FAIL"
    by_id = {r["rule_id"]: r for r in dq_res["summary_metrics"]["results"]}
    assert by_id["rng"]["violation_count"] == 1
    assert by_id["sql"]["violation_count"] == 1
    viol_rows = read_parquet_page(dq_ev, "dq_violations_rng", offset=0, limit=10, allowed_root=tmp_path)
    assert viol_rows["rows"][0]["id"] == "xxxxxxxxxxxxxxxxx"


def test_guardrails_try_cast_and_coerce_varchar_edge_cases(tmp_path: Path) -> None:
    from app.engine.sql_sandbox import coerce_varchar_numeric_comparisons

    vcols = {"id", "code", "amount", "qty"}

    # Guardrail 2a: Single-quoted numeric strings (e.g., code = '00123') are NEVER rewritten
    quoted_expr = "code = '00123' AND '00123' = code AND amount <> '999'"
    assert coerce_varchar_numeric_comparisons(quoted_expr, vcols) == quoted_expr

    # Guardrail 2b: Already-cast expressions are NEVER double-wrapped
    already_cast = 'CAST(amount AS DOUBLE) > 0 AND TRY_CAST("qty" AS BIGINT) >= 1'
    assert coerce_varchar_numeric_comparisons(already_cast, vcols) == already_cast

    # Guardrail 2c: Bare VARCHAR numeric comparisons & BETWEEN coerce safely while leaving quoted literals intact
    mixed = "amount > 0 AND 10 <= qty AND amount BETWEEN 1 AND 50 AND code = '00123'"
    coerced = coerce_varchar_numeric_comparisons(mixed, vcols)
    assert coerced == (
        'TRY_CAST("amount" AS DOUBLE) > 0 AND '
        '10 <= TRY_CAST("qty" AS DOUBLE) AND '
        'TRY_CAST("amount" AS DOUBLE) BETWEEN 1 AND 50 AND '
        "code = '00123'"
    )

    # Guardrail 1 & 2 integration: Recon with WHERE code = '00123' + dirty ROUND:2 & tolerance=0.01
    src = tmp_path / "g_src.csv"
    tgt = tmp_path / "g_tgt.csv"
    src.write_text("id,code,amount\n1,00123,10.126\n2,00123,not_a_number\n3,99999,50.00\n", encoding="utf-8")
    tgt.write_text("id,code,amount\n1,00123,10.13\n2,00123,10.00\n3,99999,50.00\n", encoding="utf-8")
    ev = tmp_path / "g_ev"

    res = run_reconciliation(
        source_spec={
            "connector_type": "csv_txt",
            "config": {"file_path": str(src), "delimiter": ",", "has_header": True},
            "filters": {"where": "code = '00123'"},
        },
        target_spec={
            "connector_type": "csv_txt",
            "config": {"file_path": str(tgt), "delimiter": ",", "has_header": True},
            "filters": {"where": "code = '00123'"},
        },
        config={
            "primary_keys": ["id"],
            "column_mappings": [
                {"source_col": "code", "target_col": "code"},
                {"source_col": "amount", "target_col": "amount", "transform_rule": "ROUND:2", "tolerance": 0.01},
            ],
        },
        evidence_dir=ev,
        extra_allowed_roots=[tmp_path],
    )
    assert res["status"] == "FAIL"
    assert res["summary_metrics"]["source_total_count"] == 2
    assert res["summary_metrics"]["exact_match_count"] == 1
    assert res["summary_metrics"]["mismatched_key_count"] == 1
    assert res["summary_metrics"]["column_mismatch_counts"]["amount"] == 1
