import csv
from pathlib import Path

from app.engine.dq_engine import run_data_quality
from app.engine.duckdb_manager import read_parquet_page


def _write_csv(path: Path, headers: list[str], rows: list[list[object]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(headers)
        writer.writerows(rows)


def test_dq_all_seven_rule_types_pass_and_fail_with_parquet_violations(tmp_path: Path) -> None:
    src_csv = tmp_path / "dq_data.csv"
    evidence_pass = tmp_path / "dq_pass_ev"
    evidence_fail = tmp_path / "dq_fail_ev"

    _write_csv(
        src_csv,
        ["id", "sku", "amount", "status"],
        [
            ["1", "SKU-100", "25.5", "OPEN"],
            ["2", "SKU-200", "100.0", "CLOSED"],
            ["3", "SKU-300", "50.0", "OPEN"],
        ],
    )

    pass_rules = [
        {"id": "r1", "name": "ID Not Null", "rule_type": "NOT_NULL", "column": "id", "params": {}},
        {"id": "r2", "name": "ID Unique", "rule_type": "UNIQUE", "column": "id", "params": {}},
        {"id": "r3", "name": "SKU Regex", "rule_type": "REGEX", "column": "sku", "params": {"pattern": r"^SKU-\d{3}$"}},
        {"id": "r4", "name": "Amount Range", "rule_type": "MIN_MAX_RANGE", "column": "amount", "params": {"min": 10, "max": 500}},
        {"id": "r5", "name": "Valid Status", "rule_type": "ACCEPTED_VALUES", "column": "status", "params": {"values": ["OPEN", "CLOSED"]}},
        {"id": "r6", "name": "Min Rows", "rule_type": "ROW_COUNT_THRESHOLD", "column": "", "params": {"min_rows": 2, "max_rows": 10}},
        {"id": "r7", "name": "Positive Amount", "rule_type": "CUSTOM_SQL_ASSERTION", "column": "", "params": {"expression": "amount > 0 AND status <> 'ERROR'"}},
    ]

    pass_res = run_data_quality(
        source_spec={"connector_type": "csv_txt", "config": {"file_path": str(src_csv), "delimiter": ",", "has_header": True}},
        dq_rules=pass_rules,
        evidence_dir=evidence_pass,
        extra_allowed_roots=[tmp_path],
    )
    assert pass_res["status"] == "PASS"
    assert pass_res["match_accuracy_pct"] == 100.0
    assert pass_res["summary_metrics"]["passed_rules"] == 7
    assert pass_res["summary_metrics"]["failed_rules"] == 0

    # Now create failing dataset hitting every rule type
    bad_csv = tmp_path / "dq_bad.csv"
    _write_csv(
        bad_csv,
        ["id", "sku", "amount", "status"],
        [
            ["1", "SKU-100", "25.0", "OPEN"],
            ["1", "bad-sku", "-5.0", "UNKNOWN"],  # dup id, bad regex, negative amount, bad accepted value, fails custom SQL
            ["", "SKU-200", "9999.0", "ERROR"],   # null id, above max range, fails custom SQL
        ],
    )
    fail_rules = [
        {"id": "r1", "name": "ID Not Null", "rule_type": "NOT_NULL", "column": "id", "params": {}},
        {"id": "r2", "name": "ID Unique", "rule_type": "UNIQUE", "column": "id", "params": {}},
        {"id": "r3", "name": "SKU Regex", "rule_type": "REGEX", "column": "sku", "params": {"pattern": r"^SKU-\d{3}$"}},
        {"id": "r4", "name": "Amount Range", "rule_type": "MIN_MAX_RANGE", "column": "amount", "params": {"min": 0, "max": 500}},
        {"id": "r5", "name": "Valid Status", "rule_type": "ACCEPTED_VALUES", "column": "status", "params": {"values": ["OPEN", "CLOSED"]}},
        {"id": "r6", "name": "Min Rows", "rule_type": "ROW_COUNT_THRESHOLD", "column": "", "params": {"min_rows": 5, "max_rows": 100}},
        {"id": "r7", "name": "Positive Amount", "rule_type": "CUSTOM_SQL_ASSERTION", "column": "", "params": {"expression": "amount > 0 AND status <> 'ERROR'"}},
    ]

    fail_res = run_data_quality(
        source_spec={"connector_type": "csv_txt", "config": {"file_path": str(bad_csv), "delimiter": ",", "has_header": True}},
        dq_rules=fail_rules,
        evidence_dir=evidence_fail,
        extra_allowed_roots=[tmp_path],
    )
    assert fail_res["status"] == "FAIL"
    assert fail_res["summary_metrics"]["failed_rules"] == 7
    by_id = {r["rule_id"]: r for r in fail_res["summary_metrics"]["results"]}
    assert by_id["r1"]["violation_count"] == 1
    assert by_id["r2"]["violation_count"] == 2
    assert by_id["r3"]["violation_count"] == 1
    assert by_id["r4"]["violation_count"] == 2
    assert by_id["r5"]["violation_count"] == 2
    assert by_id["r6"]["violation_count"] == 1
    assert by_id["r7"]["violation_count"] == 2

    viol_page = read_parquet_page(evidence_fail, "dq_violations_r4", offset=0, limit=10, allowed_root=tmp_path)
    assert viol_page["total_rows"] == 2
