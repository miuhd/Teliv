# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import duckdb

from app.connectors import tester
from app.engine.duckdb_manager import load_dataset_into_view, write_parquet_from_query
from app.engine.sql_sandbox import (
    SqlSandboxError,
    coerce_varchar_numeric_comparisons,
    quote_ident,
    quote_literal,
    validate_sql_expression,
)
from app.worker.cancellation import (
    RunCancelledError,
    check_not_cancelled,
    register_duckdb_conn,
    unregister_duckdb_conn,
)


def _safe_rule_slug(raw_id: str, idx: int) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", (raw_id or f"rule_{idx}").strip())
    return cleaned or f"rule_{idx}"


def run_data_quality(
    source_spec: dict[str, Any],
    dq_rules: list[dict[str, Any]],
    evidence_dir: Path,
    progress_callback: Callable[[int, str], None] | None = None,
    extra_allowed_roots: list[Path] | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Execute vectorized single-source Data Quality checks via isolated DuckDB."""

    def emit(pct: int, stage: str) -> None:
        check_not_cancelled(run_id)
        if progress_callback:
            progress_callback(pct, stage)
        check_not_cancelled(run_id)

    evidence_dir.mkdir(parents=True, exist_ok=True)
    con = tester.open_duckdb()
    register_duckdb_conn(run_id, con)
    try:
        emit(10, "Loading source dataset and applying filters...")
        cols = load_dataset_into_view(con, "dq_src", source_spec, extra_allowed_roots=extra_allowed_roots)
        allowed_cols = set(cols)
        varchar_cols = {
            str(r[0])
            for r in con.execute("DESCRIBE SELECT * FROM dq_src LIMIT 0").fetchall()
            if str(r[1]).upper() == "VARCHAR"
        }
        total_rows = int(con.execute("SELECT COUNT(*) FROM dq_src").fetchone()[0])

        results: list[dict[str, Any]] = []
        artifacts: dict[str, str] = {}
        passed_rules = 0
        failed_rules = 0
        total_rules = len(dq_rules)

        for idx, rule in enumerate(dq_rules):
            rule_id = str(rule.get("id") or f"rule_{idx + 1}")
            rule_slug = _safe_rule_slug(rule_id, idx + 1)
            rule_name = str(rule.get("name") or rule_id)
            rule_type = str(rule.get("rule_type") or "").upper()
            column = str(rule.get("column") or "")
            params = dict(rule.get("params") or {})

            pct = 15 + int(80 * (idx + 1) / max(total_rules, 1))
            emit(min(pct, 95), f"Evaluating DQ rule: {rule_name}...")

            artifact_name = f"dq_violations_{rule_slug}"
            dest_path = evidence_dir / f"{artifact_name}.parquet"

            if rule_type == "ROW_COUNT_THRESHOLD":
                min_rows = params.get("min_rows")
                max_rows = params.get("max_rows")
                failed_min = min_rows is not None and total_rows < int(min_rows)
                failed_max = max_rows is not None and total_rows > int(max_rows)
                viol_count = 1 if (failed_min or failed_max) else 0
                if viol_count:
                    msg = f"Row count {total_rows} outside [{min_rows}, {max_rows}]"
                    write_parquet_from_query(
                        con,
                        f"SELECT {total_rows}::BIGINT AS actual_rows, "
                        f"{'NULL::BIGINT' if min_rows is None else str(int(min_rows)) + '::BIGINT'} AS min_rows, "
                        f"{'NULL::BIGINT' if max_rows is None else str(int(max_rows)) + '::BIGINT'} AS max_rows, "
                        f"{quote_literal(msg)} AS violation_reason",
                        dest_path,
                    )
                else:
                    write_parquet_from_query(
                        con,
                        "SELECT 0::BIGINT AS actual_rows, NULL::BIGINT AS min_rows, NULL::BIGINT AS max_rows, ''::VARCHAR AS violation_reason WHERE 1=0",
                        dest_path,
                    )
            else:
                if rule_type == "NOT_NULL":
                    if column not in allowed_cols:
                        raise SqlSandboxError(f"Column '{column}' not found in dataset")
                    col_sql = quote_ident(column)
                    if params.get("treat_empty_as_null", True):
                        where_fail = f"({col_sql} IS NULL OR TRIM(CAST({col_sql} AS VARCHAR)) = '')"
                    else:
                        where_fail = f"({col_sql} IS NULL)"
                    viol_sql = f"SELECT * FROM dq_src WHERE {where_fail}"

                elif rule_type == "UNIQUE":
                    raw_cols = params.get("columns") or ([column] if column else [])
                    if not raw_cols:
                        raise SqlSandboxError("UNIQUE rule requires at least one column")
                    for c in raw_cols:
                        if c not in allowed_cols:
                            raise SqlSandboxError(f"Column '{c}' not found in dataset")
                    part_cols = ", ".join(quote_ident(str(c)) for c in raw_cols)
                    viol_sql = f"SELECT * FROM dq_src QUALIFY COUNT(*) OVER (PARTITION BY {part_cols}) > 1"

                elif rule_type == "REGEX":
                    if column not in allowed_cols:
                        raise SqlSandboxError(f"Column '{column}' not found in dataset")
                    col_sql = quote_ident(column)
                    pattern = quote_literal(str(params.get("pattern", "")))
                    allow_null = bool(params.get("allow_null", False))
                    if allow_null:
                        where_fail = f"({col_sql} IS NOT NULL AND NOT regexp_matches(CAST({col_sql} AS VARCHAR), {pattern}))"
                    else:
                        where_fail = f"({col_sql} IS NULL OR NOT regexp_matches(CAST({col_sql} AS VARCHAR), {pattern}))"
                    viol_sql = f"SELECT * FROM dq_src WHERE {where_fail}"

                elif rule_type == "MIN_MAX_RANGE":
                    if column not in allowed_cols:
                        raise SqlSandboxError(f"Column '{column}' not found in dataset")
                    col_sql = quote_ident(column)
                    min_val = params.get("min")
                    max_val = params.get("max")
                    allow_null = bool(params.get("allow_null", False))
                    checks: list[str] = []
                    if min_val is not None:
                        checks.append(f"TRY_CAST({col_sql} AS DOUBLE) < {float(min_val)}")
                    if max_val is not None:
                        checks.append(f"TRY_CAST({col_sql} AS DOUBLE) > {float(max_val)}")
                    if allow_null:
                        null_or_bad = f"({col_sql} IS NOT NULL AND (TRY_CAST({col_sql} AS DOUBLE) IS NULL"
                    else:
                        null_or_bad = f"({col_sql} IS NULL OR TRY_CAST({col_sql} AS DOUBLE) IS NULL"
                    if checks:
                        null_or_bad += " OR " + " OR ".join(checks)
                    null_or_bad += ")" if not allow_null else "))"
                    viol_sql = f"SELECT * FROM dq_src WHERE {null_or_bad}"

                elif rule_type == "ACCEPTED_VALUES":
                    if column not in allowed_cols:
                        raise SqlSandboxError(f"Column '{column}' not found in dataset")
                    col_sql = quote_ident(column)
                    values = [str(v) for v in params.get("values", [])]
                    allow_null = bool(params.get("allow_null", False))
                    if not values:
                        raise SqlSandboxError("ACCEPTED_VALUES requires a non-empty values list")
                    in_list = ", ".join(quote_literal(v) for v in values)
                    if allow_null:
                        where_fail = f"({col_sql} IS NOT NULL AND CAST({col_sql} AS VARCHAR) NOT IN ({in_list}))"
                    else:
                        where_fail = f"({col_sql} IS NULL OR CAST({col_sql} AS VARCHAR) NOT IN ({in_list}))"
                    viol_sql = f"SELECT * FROM dq_src WHERE {where_fail}"

                elif rule_type == "CUSTOM_SQL_ASSERTION":
                    raw_expr = str(params.get("expression", "")).strip()
                    safe_expr = validate_sql_expression(raw_expr, allowed_columns=allowed_cols)
                    safe_expr = coerce_varchar_numeric_comparisons(safe_expr, varchar_cols)
                    viol_sql = f"SELECT * FROM dq_src WHERE NOT COALESCE(({safe_expr}), FALSE)"

                else:
                    raise SqlSandboxError(f"Unsupported DQ rule_type '{rule_type}'")

                viol_count = write_parquet_from_query(con, viol_sql, dest_path)

            rule_passed = viol_count == 0
            if rule_passed:
                passed_rules += 1
            else:
                failed_rules += 1

            artifacts[artifact_name] = f"{artifact_name}.parquet"
            results.append(
                {
                    "rule_id": rule_id,
                    "name": rule_name,
                    "rule_type": rule_type,
                    "column": column,
                    "passed": rule_passed,
                    "total_rows": total_rows,
                    "violation_count": viol_count,
                    "artifact": artifact_name,
                }
            )

        accuracy = 100.0 if total_rules == 0 else round((passed_rules / total_rules) * 100.0, 4)
        status = "PASS" if failed_rules == 0 else "FAIL"
        emit(100, "Completed")

        return {
            "status": status,
            "match_accuracy_pct": accuracy,
            "summary_metrics": {
                "total_rows": total_rows,
                "total_rules": total_rules,
                "passed_rules": passed_rules,
                "failed_rules": failed_rules,
                "results": results,
            },
            "artifacts": artifacts,
        }
    except duckdb.InterruptException as exc:
        raise RunCancelledError("Cancelled by user") from exc
    finally:
        unregister_duckdb_conn(run_id)
        con.close()
