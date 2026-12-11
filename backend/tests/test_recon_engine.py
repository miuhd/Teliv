import csv
import json
from pathlib import Path

import duckdb
import pytest

from app.engine.duckdb_manager import read_parquet_page
from app.engine.recon_engine import run_reconciliation


def _write_csv(path: Path, headers: list[str], rows: list[list[object]], delim: str = ",") -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, delimiter=delim)
        writer.writerow(headers)
        writer.writerows(rows)


def test_recon_perfect_match_csv_vs_parquet_composite_key(tmp_path: Path) -> None:
    src_csv = tmp_path / "source_orders.csv"
    tgt_pq = tmp_path / "target_orders.parquet"
    evidence_dir = tmp_path / "evidence_perfect"

    headers = ["tenant_id", "order_id", "customer_code", "amount", "status"]
    rows = [
        ("T1", f"ORD-{i:03d}", f"CUST-{i:02d}", f"{100 + i}.50", "SETTLED" if i % 2 == 0 else "OPEN")
        for i in range(1, 16)
    ]
    _write_csv(src_csv, headers, [list(r) for r in rows])

    con = duckdb.connect(":memory:")
    escaped_pq = str(tgt_pq).replace("'", "''")
    con.execute("CREATE TABLE tgt (tenant_id VARCHAR, order_id VARCHAR, customer_code VARCHAR, amount DOUBLE, status VARCHAR)")
    con.executemany(
        "INSERT INTO tgt VALUES (?, ?, ?, ?, ?)",
        [(r[0], r[1], r[2], float(r[3]), r[4]) for r in rows],
    )
    con.execute(f"COPY tgt TO '{escaped_pq}' (FORMAT PARQUET)")
    con.close()

    stages: list[tuple[int, str]] = []
    result = run_reconciliation(
        source_spec={"connector_type": "csv_txt", "config": {"file_path": str(src_csv), "delimiter": ",", "has_header": True}},
        target_spec={"connector_type": "parquet", "config": {"file_path": str(tgt_pq)}},
        config={
            "primary_keys": ["tenant_id", "order_id"],
            "column_mappings": [
                {"source_col": "customer_code", "target_col": "customer_code"},
                {"source_col": "amount", "target_col": "amount", "tolerance": 0.001},
                {"source_col": "status", "target_col": "status"},
            ],
            "validations": {"count": True, "unique": True, "duplicates": True, "orphans": True, "mismatch": True, "null": True},
        },
        evidence_dir=evidence_dir,
        progress_callback=lambda pct, msg: stages.append((pct, msg)),
        extra_allowed_roots=[tmp_path],
    )

    assert result["status"] == "PASS"
    assert result["match_accuracy_pct"] == 100.0
    m = result["summary_metrics"]
    assert m["source_total_count"] == 15
    assert m["target_total_count"] == 15
    assert m["source_unique_keys"] == 15
    assert m["target_unique_keys"] == 15
    assert m["source_duplicate_keys"] == 0
    assert m["target_duplicate_keys"] == 0
    assert m["source_orphan_count"] == 0
    assert m["target_orphan_count"] == 0
    assert m["exact_match_count"] == 15
    assert m["mismatched_key_count"] == 0
    assert m["matched_sample_count"] == 10

    # Verify stage percentages emitted in order 10 -> 25 -> 40 -> 55 -> 70 -> 85 -> 100
    assert [pct for pct, _ in stages] == [10, 25, 40, 55, 70, 85, 100]

    sample_page = read_parquet_page(evidence_dir, "matched_sample", offset=0, limit=20, allowed_root=tmp_path)
    assert sample_page["total_rows"] == 10
    assert len(sample_page["rows"]) == 10


def test_recon_chaos_dataset_duplicates_orphans_mismatches_nulls_and_normalization(tmp_path: Path) -> None:
    src_csv = tmp_path / "chaos_src.csv"
    tgt_csv = tmp_path / "chaos_tgt.csv"
    evidence_dir = tmp_path / "evidence_chaos"

    # Key breakdown:
    # K1: exact match after trim + case-insensitive + tolerance (100.004 vs 100.008 within 0.01)
    # K2: duplicate on BOTH source (2 rows) and target (2 rows), values match on dedup -> NO Cartesian explosion!
    # K3: cell mismatch on amount AND status (outside tolerance)
    # K4: cell mismatch on status + null discrepancy (source note=NULL, target note='ok')
    # K5: source orphan
    # K6: target orphan
    _write_csv(
        src_csv,
        ["id", "code", "amount", "status", "note"],
        [
            ["K1", "  alpha ", "100.004", "ACTIVE", "ok"],
            ["K2", "BETA", "200.00", "OPEN", "ok"],
            ["K2", "BETA", "200.00", "OPEN", "ok"],  # duplicate on source
            ["K3", "GAMMA", "300.00", "OPEN", "ok"],
            ["K4", "DELTA", "400.00", "PENDING", ""],
            ["K5", "SRC_ONLY", "500.00", "NEW", "src"],
        ],
    )
    _write_csv(
        tgt_csv,
        ["id", "code", "amount", "status", "note"],
        [
            ["K1", "ALPHA", "100.008", "active", "ok"],
            ["K2", "BETA", "200.00", "OPEN", "ok"],
            ["K2", "BETA", "200.00", "OPEN", "ok"],  # duplicate on target
            ["K3", "GAMMA", "350.00", "CLOSED", "ok"],
            ["K4", "DELTA", "400.00", "DONE", "filled"],
            ["K6", "TGT_ONLY", "600.00", "NEW", ""],
        ],
    )

    result = run_reconciliation(
        source_spec={"connector_type": "csv_txt", "config": {"file_path": str(src_csv), "delimiter": ",", "has_header": True}},
        target_spec={"connector_type": "csv_txt", "config": {"file_path": str(tgt_csv), "delimiter": ",", "has_header": True}},
        config={
            "primary_keys": ["id"],
            "column_mappings": [
                {"source_col": "code", "target_col": "code", "trim_whitespace": True, "case_insensitive": True},
                {"source_col": "amount", "target_col": "amount", "tolerance": 0.01},
                {"source_col": "status", "target_col": "status", "case_insensitive": True},
                {"source_col": "note", "target_col": "note", "empty_as_null": True},
            ],
            "validations": {"count": True, "unique": True, "duplicates": True, "orphans": True, "mismatch": True, "null": True},
        },
        evidence_dir=evidence_dir,
        extra_allowed_roots=[tmp_path],
    )

    assert result["status"] == "FAIL"
    m = result["summary_metrics"]
    assert m["source_total_count"] == 6
    assert m["target_total_count"] == 6
    assert m["source_unique_keys"] == 5
    assert m["target_unique_keys"] == 5
    assert m["source_duplicate_keys"] == 1
    assert m["target_duplicate_keys"] == 1
    assert m["source_orphan_count"] == 1
    assert m["target_orphan_count"] == 1
    # Common unique keys: K1, K2, K3, K4 -> 4 (NOT 2*2=4 duplicates on K2!)
    assert m["common_unique_keys"] == 4
    # Exact matches: K1, K2 -> 2; Mismatches: K3, K4 -> 2
    assert m["exact_match_count"] == 2
    assert m["mismatched_key_count"] == 2
    # Total unique compared keys = K1..K6 = 6; accuracy = 2/6 * 100 = 33.3333
    assert m["total_unique_compared_keys"] == 6
    assert abs(result["match_accuracy_pct"] - 33.3333) < 0.01

    assert m["column_mismatch_counts"]["amount"] == 1
    assert m["column_mismatch_counts"]["status"] == 2
    assert m["column_mismatch_counts"]["note"] == 1
    assert m["column_mismatch_counts"]["code"] == 0

    # Null summary on filtered raw views (in CSV empty string '' is NULL when auto-detected or parsed)
    assert "note" in m["null_summary"]

    # Parquet evidence readability
    mm_page = read_parquet_page(evidence_dir, "mismatches", offset=0, limit=10, allowed_root=tmp_path)
    assert mm_page["total_rows"] == 2
    diffs_by_pk = {r["primary_key"]: json.loads(r["diffs_json"]) for r in mm_page["rows"]}
    assert any("K3" in pk for pk in diffs_by_pk)
    k3_diff = next(v for k, v in diffs_by_pk.items() if "K3" in k)
    assert "amount" in k3_diff and "status" in k3_diff

    src_dup_page = read_parquet_page(evidence_dir, "source_duplicates", offset=0, limit=10, allowed_root=tmp_path)
    assert src_dup_page["total_rows"] == 2
    src_orp_page = read_parquet_page(evidence_dir, "source_orphans", offset=0, limit=10, allowed_root=tmp_path)
    assert src_orp_page["total_rows"] == 1
    tgt_orp_page = read_parquet_page(evidence_dir, "target_orphans", offset=0, limit=10, allowed_root=tmp_path)
    assert tgt_orp_page["total_rows"] == 1


def test_recon_transforms_and_filters(tmp_path: Path) -> None:
    src_csv = tmp_path / "xform_src.csv"
    tgt_csv = tmp_path / "xform_tgt.csv"
    evidence_dir = tmp_path / "evidence_xform"

    _write_csv(
        src_csv,
        ["raw_id", "code", "price", "flag"],
        [
            ["1", "ab1", "10.126", "Y"],
            ["2", "ab2", "20.554", "N"],
            ["3", "zz9", "99.999", "Y"],  # excluded by STARTS_WITH code='ab'
        ],
    )
    _write_csv(
        tgt_csv,
        ["id", "code", "price", "flag_label"],
        [
            ["ORD-1", "AB1", "10.13", "ACTIVE"],
            ["ORD-2", "AB2", "20.55", "INACTIVE"],
        ],
    )

    result = run_reconciliation(
        source_spec={
            "connector_type": "csv_txt",
            "config": {"file_path": str(src_csv), "delimiter": ",", "has_header": True},
            "filters": {
                "starts_with": {"column": "code", "prefix": "ab"},
                "order_by": "raw_id ASC",
                "limit": 10,
            },
        },
        target_spec={"connector_type": "csv_txt", "config": {"file_path": str(tgt_csv), "delimiter": ",", "has_header": True}},
        config={
            "primary_keys": [{"source_col": "raw_id", "target_col": "id"}],
            "column_mappings": [
                {"source_col": "raw_id", "target_col": "id", "transform_rule": "PREFIX:ORD-"},
                {"source_col": "code", "target_col": "code", "transform_rule": "UPPER"},
                {"source_col": "price", "target_col": "price", "transform_rule": "ROUND:2"},
                {
                    "source_col": "flag",
                    "target_col": "flag_label",
                    "transform_rule": "CASE WHEN flag = 'Y' THEN 'ACTIVE' ELSE 'INACTIVE' END",
                },
            ],
            "validations": {"count": True, "unique": True, "duplicates": True, "orphans": True, "mismatch": True, "null": False},
        },
        evidence_dir=evidence_dir,
        extra_allowed_roots=[tmp_path],
    )

    assert result["status"] == "PASS"
    assert result["match_accuracy_pct"] == 100.0
    assert result["summary_metrics"]["source_total_count"] == 2
    assert result["summary_metrics"]["exact_match_count"] == 2
