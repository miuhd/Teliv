# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

from collections.abc import Callable
from pathlib import Path
from time import perf_counter
from typing import Any

import duckdb

from app.connectors import tester
from app.engine.duckdb_manager import load_dataset_into_view, write_parquet_from_query
from app.engine.sql_sandbox import SqlSandboxError, compile_transform_expr, quote_ident, quote_literal
from app.worker.cancellation import (
    RunCancelledError,
    check_not_cancelled,
    register_duckdb_conn,
    unregister_duckdb_conn,
)


def _sql_cell_equal_expr(s_col_ref: str, t_col_ref: str, tolerance: Any) -> str:
    if tolerance is not None:
        tol = float(tolerance)
        return (
            f"(({s_col_ref} IS NULL AND {t_col_ref} IS NULL) OR "
            f"(TRY_CAST({s_col_ref} AS DOUBLE) IS NOT NULL AND TRY_CAST({t_col_ref} AS DOUBLE) IS NOT NULL "
            f"AND ABS(TRY_CAST({s_col_ref} AS DOUBLE) - TRY_CAST({t_col_ref} AS DOUBLE)) <= {tol}) OR "
            f"(TRY_CAST({s_col_ref} AS DOUBLE) IS NULL AND TRY_CAST({t_col_ref} AS DOUBLE) IS NULL "
            f"AND {s_col_ref} IS NOT DISTINCT FROM {t_col_ref}))"
        )
    return f"({s_col_ref} IS NOT DISTINCT FROM {t_col_ref})"


def _normalize_str_sql(base_expr: str, trim_ws: bool, case_insens: bool, empty_as_null: bool) -> str:
    expr = f"CAST({base_expr} AS VARCHAR)"
    if trim_ws:
        expr = f"TRIM({expr})"
    if case_insens:
        expr = f"LOWER({expr})"
    if empty_as_null:
        expr = f"NULLIF({expr}, '')"
    return expr


def _build_key_json_expr(pk_specs: list[dict[str, Any]], table_alias: str = "") -> str:
    prefix = f"{table_alias}." if table_alias else ""
    args = ", ".join(f"{quote_literal(pk['label'])}, {prefix}{quote_ident(pk['alias'])}" for pk in pk_specs)
    return f"json_object({args})::VARCHAR"


def run_reconciliation(
    source_spec: dict[str, Any],
    target_spec: dict[str, Any],
    config: dict[str, Any],
    evidence_dir: Path,
    progress_callback: Callable[[int, str], None] | None = None,
    extra_allowed_roots: list[Path] | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Execute ultra-fast out-of-core DuckDB reconciliation using single-pass TEMP TABLEs and native HASH()."""
    t_total_start = perf_counter()

    def emit(pct: int, stage: str) -> None:
        check_not_cancelled(run_id)
        if progress_callback:
            progress_callback(pct, stage)
        check_not_cancelled(run_id)

    evidence_dir.mkdir(parents=True, exist_ok=True)
    validations = {
        "count": True,
        "unique": True,
        "duplicates": True,
        "orphans": True,
        "mismatch": True,
        "null": True,
        **(config.get("validations") or {}),
    }
    raw_pks = list(config.get("primary_keys") or [])
    raw_mappings = list(config.get("column_mappings") or [])

    if not raw_pks:
        raise ValueError("At least one primary key column is required for reconciliation")

    con = tester.open_duckdb()
    register_duckdb_conn(run_id, con)
    try:
        # Stage 1 (10%): Single-Pass Load & Materialization into TEMP TABLEs src_mat / tgt_mat
        t0 = perf_counter()
        emit(10, "Loading source & target datasets and applying filters...")
        src_cols = load_dataset_into_view(con, "src_filtered", source_spec, extra_allowed_roots=extra_allowed_roots)
        tgt_cols = load_dataset_into_view(con, "tgt_filtered", target_spec, extra_allowed_roots=extra_allowed_roots)
        src_allowed = set(src_cols)
        tgt_allowed = set(tgt_cols)

        mapping_by_key: dict[tuple[str, str], dict[str, Any]] = {}
        for m in raw_mappings:
            s_c = str(m.get("source_col", "")).strip()
            t_c = str(m.get("target_col", s_c)).strip()
            mapping_by_key[(s_c, t_c)] = dict(m)

        pk_specs: list[dict[str, Any]] = []
        pk_pairs: set[tuple[str, str]] = set()
        for idx, pk_item in enumerate(raw_pks):
            if isinstance(pk_item, dict):
                s_pk = str(pk_item.get("source_col", "")).strip()
                t_pk = str(pk_item.get("target_col", s_pk)).strip()
                label = str(pk_item.get("label") or t_pk or s_pk)
                m_cfg = mapping_by_key.get((s_pk, t_pk), {})
            else:
                k_name = str(pk_item).strip()
                matched = next(
                    (m for m in raw_mappings if m.get("source_col") == k_name or m.get("target_col") == k_name),
                    None,
                )
                if matched:
                    s_pk = str(matched.get("source_col", k_name))
                    t_pk = str(matched.get("target_col", s_pk))
                    label = k_name
                    m_cfg = dict(matched)
                else:
                    s_pk = k_name
                    t_pk = k_name
                    label = k_name
                    m_cfg = {}
            if s_pk not in src_allowed:
                raise SqlSandboxError(f"Primary key '{s_pk}' not found in source columns")
            if t_pk not in tgt_allowed:
                raise SqlSandboxError(f"Primary key '{t_pk}' not found in target columns")
            pk_pairs.add((s_pk, t_pk))
            pk_specs.append({"alias": f"pk__{idx}", "source_col": s_pk, "target_col": t_pk, "label": label, "cfg": m_cfg})

        val_specs: list[dict[str, Any]] = []
        if raw_mappings:
            for m in raw_mappings:
                s_col = str(m.get("source_col", "")).strip()
                t_col = str(m.get("target_col", s_col)).strip()
                if (s_col, t_col) in pk_pairs:
                    continue
                if s_col not in src_allowed:
                    raise SqlSandboxError(f"Mapped column '{s_col}' not found in source columns")
                if t_col not in tgt_allowed:
                    raise SqlSandboxError(f"Mapped column '{t_col}' not found in target columns")
                val_specs.append(
                    {
                        "alias": f"c__{len(val_specs)}",
                        "source_col": s_col,
                        "target_col": t_col,
                        "label": t_col or s_col,
                        "transform_rule": m.get("transform_rule"),
                        "tolerance": m.get("tolerance"),
                        "trim_whitespace": bool(m.get("trim_whitespace", False)),
                        "case_insensitive": bool(m.get("case_insensitive", False)),
                        "empty_as_null": bool(m.get("empty_as_null", False)),
                    }
                )
        else:
            pk_names = {p["source_col"] for p in pk_specs} | {p["target_col"] for p in pk_specs}
            for c in src_cols:
                if c in tgt_allowed and c not in pk_names:
                    val_specs.append(
                        {
                            "alias": f"c__{len(val_specs)}",
                            "source_col": c,
                            "target_col": c,
                            "label": c,
                            "transform_rule": None,
                            "tolerance": None,
                            "trim_whitespace": False,
                            "case_insensitive": False,
                            "empty_as_null": False,
                        }
                    )

        src_proj_items: list[str] = []
        tgt_proj_items: list[str] = []
        src_pk_exprs: list[str] = []
        tgt_pk_exprs: list[str] = []

        for pk in pk_specs:
            alias = pk["alias"]
            cfg = pk["cfg"]
            s_base = compile_transform_expr(pk["source_col"], cfg.get("transform_rule"), src_allowed)
            t_base = quote_ident(pk["target_col"])
            s_norm = _normalize_str_sql(
                s_base,
                bool(cfg.get("trim_whitespace", False)),
                bool(cfg.get("case_insensitive", False)),
                bool(cfg.get("empty_as_null", False)),
            )
            t_norm = _normalize_str_sql(
                t_base,
                bool(cfg.get("trim_whitespace", False)),
                bool(cfg.get("case_insensitive", False)),
                bool(cfg.get("empty_as_null", False)),
            )
            src_proj_items.append(f"{s_norm} AS {quote_ident(alias)}")
            tgt_proj_items.append(f"{t_norm} AS {quote_ident(alias)}")
            src_pk_exprs.append(s_norm)
            tgt_pk_exprs.append(t_norm)

        src_hash_cols: list[str] = []
        tgt_hash_cols: list[str] = []
        tolerance_specs: list[dict[str, Any]] = []
        for vs in val_specs:
            alias = vs["alias"]
            s_base = compile_transform_expr(vs["source_col"], vs["transform_rule"], src_allowed)
            t_base = quote_ident(vs["target_col"])
            if vs["tolerance"] is not None:
                s_expr = f"CAST({s_base} AS VARCHAR)"
                t_expr = f"CAST({t_base} AS VARCHAR)"
                tolerance_specs.append(vs)
            else:
                s_expr = _normalize_str_sql(s_base, vs["trim_whitespace"], vs["case_insensitive"], vs["empty_as_null"])
                t_expr = _normalize_str_sql(t_base, vs["trim_whitespace"], vs["case_insensitive"], vs["empty_as_null"])
                src_hash_cols.append(s_expr)
                tgt_hash_cols.append(t_expr)
            src_proj_items.append(f"{s_expr} AS {quote_ident(alias)}")
            tgt_proj_items.append(f"{t_expr} AS {quote_ident(alias)}")

        src_pk_hash_expr = f"HASH({', '.join(src_pk_exprs)})"
        tgt_pk_hash_expr = f"HASH({', '.join(tgt_pk_exprs)})"
        src_row_hash_expr = f"HASH({', '.join(src_hash_cols)})" if src_hash_cols else "0::UBIGINT"
        tgt_row_hash_expr = f"HASH({', '.join(tgt_hash_cols)})" if tgt_hash_cols else "0::UBIGINT"

        con.execute(
            f"CREATE OR REPLACE TEMP TABLE src_mat AS "
            f"SELECT {', '.join(src_proj_items)}, {src_pk_hash_expr} AS _pk_hash, {src_row_hash_expr} AS _row_hash "
            f"FROM src_filtered"
        )
        con.execute(
            f"CREATE OR REPLACE TEMP TABLE tgt_mat AS "
            f"SELECT {', '.join(tgt_proj_items)}, {tgt_pk_hash_expr} AS _pk_hash, {tgt_row_hash_expr} AS _row_hash "
            f"FROM tgt_filtered"
        )
        load_ms = round((perf_counter() - t0) * 1000, 2)

        # Stage 2 & 3 (25% / 40%): Single-Pass Count + Unique + Null Aggregation
        t0 = perf_counter()
        emit(25, "Count validation in progress...")
        null_check_specs = [
            {"alias": pk["alias"], "label": pk["label"]} for pk in pk_specs
        ] + [{"alias": vs["alias"], "label": vs["label"]} for vs in val_specs]

        include_nulls = bool(validations.get("null", True))
        if include_nulls and null_check_specs:
            null_aggs = ", ".join(
                f"COUNT(*) FILTER (WHERE {quote_ident(sp['alias'])} IS NULL)" for sp in null_check_specs
            )
            src_agg = con.execute(f"SELECT COUNT(*), COUNT(DISTINCT _pk_hash), {null_aggs} FROM src_mat").fetchone()
            tgt_agg = con.execute(f"SELECT COUNT(*), COUNT(DISTINCT _pk_hash), {null_aggs} FROM tgt_mat").fetchone()
        else:
            src_agg = con.execute("SELECT COUNT(*), COUNT(DISTINCT _pk_hash) FROM src_mat").fetchone()
            tgt_agg = con.execute("SELECT COUNT(*), COUNT(DISTINCT _pk_hash) FROM tgt_mat").fetchone()

        source_total_count = int(src_agg[0])
        source_unique_keys = int(src_agg[1])
        target_total_count = int(tgt_agg[0])
        target_unique_keys = int(tgt_agg[1])
        count_diff = source_total_count - target_total_count
        count_passed = source_total_count == target_total_count

        emit(40, "Unique validation in progress...")
        unique_passed = source_unique_keys == target_unique_keys

        null_summary: dict[str, dict[str, int]] = {}
        if include_nulls:
            for idx, sp in enumerate(null_check_specs):
                s_n = int(src_agg[2 + idx])
                t_n = int(tgt_agg[2 + idx])
                null_summary[sp["label"]] = {"source_nulls": s_n, "target_nulls": t_n, "diff": s_n - t_n}
        count_unique_null_ms = round((perf_counter() - t0) * 1000, 2)

        # Stage 4 (55%): Duplicate Isolation (Fast-path skip when total == unique)
        t0 = perf_counter()
        emit(55, "Duplicate validation in progress...")
        pk_group_cols = ", ".join(quote_ident(pk["alias"]) for pk in pk_specs)
        pk_join_cond = "s._pk_hash = t._pk_hash AND " + " AND ".join(
            f"s.{quote_ident(pk['alias'])} IS NOT DISTINCT FROM t.{quote_ident(pk['alias'])}" for pk in pk_specs
        )
        key_json_raw = _build_key_json_expr(pk_specs)
        key_json_s = _build_key_json_expr(pk_specs, "s")
        dup_select_cols_s = ", ".join(
            [f"s.{quote_ident(pk['alias'])} AS {quote_ident(pk['label'])}" for pk in pk_specs]
            + [f"s.{quote_ident(vs['alias'])} AS {quote_ident(vs['label'])}" for vs in val_specs]
        )

        if source_total_count > source_unique_keys:
            con.execute(
                f"CREATE OR REPLACE TEMP TABLE src_dup_keys AS "
                f"SELECT _pk_hash, {pk_group_cols}, {key_json_raw} AS primary_key, COUNT(*) AS dup_count "
                f"FROM src_mat GROUP BY _pk_hash, {pk_group_cols} HAVING COUNT(*) > 1"
            )
            src_dup_agg = con.execute("SELECT COUNT(*), COALESCE(SUM(dup_count - 1), 0) FROM src_dup_keys").fetchone()
            source_duplicate_keys = int(src_dup_agg[0])
            source_duplicate_extra_rows = int(src_dup_agg[1])
            src_dup_stats = con.execute(
                "SELECT primary_key, dup_count FROM src_dup_keys ORDER BY dup_count DESC LIMIT 25"
            ).fetchall()
            write_parquet_from_query(
                con,
                f"SELECT t.primary_key, t.dup_count AS duplicate_count, {dup_select_cols_s} "
                f"FROM src_mat s INNER JOIN src_dup_keys t ON {pk_join_cond}",
                evidence_dir / "source_duplicates.parquet",
            )
        else:
            source_duplicate_keys = 0
            source_duplicate_extra_rows = 0
            src_dup_stats = []
            write_parquet_from_query(
                con,
                f"SELECT ''::VARCHAR AS primary_key, 0::BIGINT AS duplicate_count, {dup_select_cols_s} "
                f"FROM src_mat s WHERE 1=0",
                evidence_dir / "source_duplicates.parquet",
            )

        if target_total_count > target_unique_keys:
            con.execute(
                f"CREATE OR REPLACE TEMP TABLE tgt_dup_keys AS "
                f"SELECT _pk_hash, {pk_group_cols}, {key_json_raw} AS primary_key, COUNT(*) AS dup_count "
                f"FROM tgt_mat GROUP BY _pk_hash, {pk_group_cols} HAVING COUNT(*) > 1"
            )
            tgt_dup_agg = con.execute("SELECT COUNT(*), COALESCE(SUM(dup_count - 1), 0) FROM tgt_dup_keys").fetchone()
            target_duplicate_keys = int(tgt_dup_agg[0])
            target_duplicate_extra_rows = int(tgt_dup_agg[1])
            tgt_dup_stats = con.execute(
                "SELECT primary_key, dup_count FROM tgt_dup_keys ORDER BY dup_count DESC LIMIT 25"
            ).fetchall()
            write_parquet_from_query(
                con,
                f"SELECT t.primary_key, t.dup_count AS duplicate_count, {dup_select_cols_s} "
                f"FROM tgt_mat s INNER JOIN tgt_dup_keys t ON {pk_join_cond}",
                evidence_dir / "target_duplicates.parquet",
            )
        else:
            target_duplicate_keys = 0
            target_duplicate_extra_rows = 0
            tgt_dup_stats = []
            write_parquet_from_query(
                con,
                f"SELECT ''::VARCHAR AS primary_key, 0::BIGINT AS duplicate_count, {dup_select_cols_s} "
                f"FROM tgt_mat s WHERE 1=0",
                evidence_dir / "target_duplicates.parquet",
            )

        duplicates_passed = source_duplicate_keys == 0 and target_duplicate_keys == 0
        duplicates_ms = round((perf_counter() - t0) * 1000, 2)

        # Stage 5 (70%): Zero-Copy Deduplication & Orphan Isolation
        t0 = perf_counter()
        emit(70, "Orphan validation in progress...")
        if source_duplicate_keys > 0:
            con.execute(
                f"CREATE OR REPLACE TEMP TABLE src_dedup AS "
                f"SELECT * FROM src_mat QUALIFY ROW_NUMBER() OVER (PARTITION BY _pk_hash, {pk_group_cols}) = 1"
            )
            src_dedup_tbl = "src_dedup"
            src_dedup_count = int(con.execute("SELECT COUNT(*) FROM src_dedup").fetchone()[0])
        else:
            src_dedup_tbl = "src_mat"
            src_dedup_count = source_total_count

        if target_duplicate_keys > 0:
            con.execute(
                f"CREATE OR REPLACE TEMP TABLE tgt_dedup AS "
                f"SELECT * FROM tgt_mat QUALIFY ROW_NUMBER() OVER (PARTITION BY _pk_hash, {pk_group_cols}) = 1"
            )
            tgt_dedup_tbl = "tgt_dedup"
        else:
            tgt_dedup_tbl = "tgt_mat"

        orphan_select_cols = ", ".join(
            [f"s.{quote_ident(pk['alias'])} AS {quote_ident(pk['label'])}" for pk in pk_specs]
            + [f"s.{quote_ident(vs['alias'])} AS {quote_ident(vs['label'])}" for vs in val_specs]
        )
        source_orphan_count = write_parquet_from_query(
            con,
            f"SELECT {key_json_s} AS primary_key, {orphan_select_cols} "
            f"FROM {src_dedup_tbl} s LEFT JOIN {tgt_dedup_tbl} t ON {pk_join_cond} "
            f"WHERE t._pk_hash IS NULL",
            evidence_dir / "source_orphans.parquet",
        )
        target_orphan_count = write_parquet_from_query(
            con,
            f"SELECT {key_json_s} AS primary_key, {orphan_select_cols} "
            f"FROM {tgt_dedup_tbl} s LEFT JOIN {src_dedup_tbl} t ON {pk_join_cond} "
            f"WHERE t._pk_hash IS NULL",
            evidence_dir / "target_orphans.parquet",
        )
        orphans_passed = source_orphan_count == 0 and target_orphan_count == 0
        orphans_ms = round((perf_counter() - t0) * 1000, 2)

        # Stage 6 (85%): Single-Join Vectorized Two-Pass Hash Mismatch Diff + Parquet Export
        t0 = perf_counter()
        emit(85, "Mismatch & Null validation in progress...")
        common_unique_keys = max(0, src_dedup_count - source_orphan_count)

        pass1_clauses: list[str] = []
        if src_hash_cols:
            pass1_clauses.append("s._row_hash IS DISTINCT FROM t._row_hash")
        for vs in tolerance_specs:
            a = quote_ident(vs["alias"])
            pass1_clauses.append(f"NOT {_sql_cell_equal_expr(f's.{a}', f't.{a}', vs['tolerance'])}")
        pass1_where = " OR ".join(pass1_clauses) if pass1_clauses else "1=0"

        column_mismatch_counts: dict[str, int] = {vs["label"]: 0 for vs in val_specs}
        if val_specs:
            stage_pk_cols = ", ".join(f"s.{quote_ident(pk['alias'])}" for pk in pk_specs)
            stage_val_cols = ", ".join(
                f"s.{quote_ident(vs['alias'])} AS {quote_ident('__s_' + vs['alias'])}, "
                f"t.{quote_ident(vs['alias'])} AS {quote_ident('__t_' + vs['alias'])}"
                for vs in val_specs
            )
            con.execute(
                f"CREATE OR REPLACE TEMP TABLE __mm_stage AS "
                f"SELECT {stage_pk_cols}, {stage_val_cols} "
                f"FROM {src_dedup_tbl} s INNER JOIN {tgt_dedup_tbl} t ON {pk_join_cond} "
                f"WHERE {pass1_where}"
            )

            col_eq_exprs = [
                _sql_cell_equal_expr(
                    quote_ident("__s_" + vs["alias"]),
                    quote_ident("__t_" + vs["alias"]),
                    vs["tolerance"],
                )
                for vs in val_specs
            ]
            agg_cols_sql = ", ".join(
                f"COALESCE(SUM(CASE WHEN NOT {eq_expr} THEN 1 ELSE 0 END), 0)" for eq_expr in col_eq_exprs
            )
            any_diff_where = " OR ".join(f"NOT {eq_expr}" for eq_expr in col_eq_exprs)
            agg_row = con.execute(
                f"SELECT COUNT(*), {agg_cols_sql} FROM __mm_stage WHERE {any_diff_where}"
            ).fetchone()
            mm_rows_detected = int(agg_row[0])
            for idx, vs in enumerate(val_specs):
                column_mismatch_counts[vs["label"]] = int(agg_row[1 + idx])

            if mm_rows_detected > 0:
                mm_col_cases = ", ".join(
                    f"CASE WHEN NOT {col_eq_exprs[idx]} THEN {quote_literal(vs['label'])} ELSE NULL END"
                    for idx, vs in enumerate(val_specs)
                )
                mm_diff_cases = ", ".join(
                    f"CASE WHEN NOT {col_eq_exprs[idx]} THEN "
                    f"{{'key': {quote_literal(vs['label'])}, 'value': {{'source': {quote_ident('__s_' + vs['alias'])}, 'target': {quote_ident('__t_' + vs['alias'])}}}}} "
                    f"ELSE NULL END"
                    for idx, vs in enumerate(val_specs)
                )
                mismatched_key_count = write_parquet_from_query(
                    con,
                    f"SELECT "
                    f"{key_json_raw} AS primary_key, "
                    f"to_json(list_filter([{mm_col_cases}], lambda x: x IS NOT NULL))::VARCHAR AS mismatched_columns, "
                    f"to_json(map_from_entries(list_filter([{mm_diff_cases}], lambda x: x IS NOT NULL)))::VARCHAR AS diffs_json "
                    f"FROM __mm_stage WHERE {any_diff_where}",
                    evidence_dir / "mismatches.parquet",
                )
            else:
                mismatched_key_count = write_parquet_from_query(
                    con,
                    "SELECT ''::VARCHAR AS primary_key, '[]'::VARCHAR AS mismatched_columns, '{}'::VARCHAR AS diffs_json WHERE 1=0",
                    evidence_dir / "mismatches.parquet",
                )
        else:
            mismatched_key_count = write_parquet_from_query(
                con,
                "SELECT ''::VARCHAR AS primary_key, '[]'::VARCHAR AS mismatched_columns, '{}'::VARCHAR AS diffs_json WHERE 1=0",
                evidence_dir / "mismatches.parquet",
            )

        exact_match_count = common_unique_keys - mismatched_key_count
        mismatch_passed = mismatched_key_count == 0

        # 10-record exact match preview (short-circuits immediately via LIMIT 10)
        sample_cols_sql = ", ".join(
            [f"s.{quote_ident(pk['alias'])} AS {quote_ident(pk['label'])}" for pk in pk_specs]
            + [f"s.{quote_ident(vs['alias'])} AS {quote_ident(vs['label'])}" for vs in val_specs]
        )
        matched_sample_count = write_parquet_from_query(
            con,
            f"SELECT {key_json_s} AS primary_key, {sample_cols_sql} "
            f"FROM {src_dedup_tbl} s INNER JOIN {tgt_dedup_tbl} t ON {pk_join_cond} "
            f"WHERE NOT ({pass1_where}) "
            f"LIMIT 10",
            evidence_dir / "matched_sample.parquet",
        )
        mismatch_ms = round((perf_counter() - t0) * 1000, 2)

        # Stage 7 (100%): Final Accuracy & Verdict
        total_unique_compared_keys = (
            source_orphan_count + target_orphan_count + exact_match_count + mismatched_key_count
        )
        if total_unique_compared_keys == 0:
            match_accuracy_pct = 100.0 if (source_total_count == 0 and target_total_count == 0) else 0.0
        else:
            match_accuracy_pct = round((exact_match_count / total_unique_compared_keys) * 100.0, 4)

        checks_passed = True
        if validations.get("count", True) and not count_passed:
            checks_passed = False
        if validations.get("unique", True) and not unique_passed:
            checks_passed = False
        if validations.get("duplicates", True) and not duplicates_passed:
            checks_passed = False
        if validations.get("orphans", True) and not orphans_passed:
            checks_passed = False
        if validations.get("mismatch", True) and not mismatch_passed:
            checks_passed = False

        status = "PASS" if checks_passed else "FAIL"
        total_ms = round((perf_counter() - t_total_start) * 1000, 2)
        stage_timings_ms = {
            "load_ms": load_ms,
            "count_unique_null_ms": count_unique_null_ms,
            "duplicates_ms": duplicates_ms,
            "orphans_ms": orphans_ms,
            "mismatch_ms": mismatch_ms,
            "total_ms": total_ms,
        }
        emit(100, "Completed")

        return {
            "status": status,
            "match_accuracy_pct": match_accuracy_pct,
            "summary_metrics": {
                "source_total_count": source_total_count,
                "target_total_count": target_total_count,
                "count_diff": count_diff,
                "count_passed": count_passed,
                "source_unique_keys": source_unique_keys,
                "target_unique_keys": target_unique_keys,
                "unique_passed": unique_passed,
                "source_duplicate_keys": source_duplicate_keys,
                "source_duplicate_extra_rows": source_duplicate_extra_rows,
                "target_duplicate_keys": target_duplicate_keys,
                "target_duplicate_extra_rows": target_duplicate_extra_rows,
                "duplicates_passed": duplicates_passed,
                "source_duplicate_details": [{"primary_key": r[0], "dup_count": int(r[1])} for r in src_dup_stats[:25]],
                "target_duplicate_details": [{"primary_key": r[0], "dup_count": int(r[1])} for r in tgt_dup_stats[:25]],
                "source_orphan_count": source_orphan_count,
                "target_orphan_count": target_orphan_count,
                "orphans_passed": orphans_passed,
                "common_unique_keys": common_unique_keys,
                "total_unique_compared_keys": total_unique_compared_keys,
                "exact_match_count": exact_match_count,
                "mismatched_key_count": mismatched_key_count,
                "mismatch_passed": mismatch_passed,
                "column_mismatch_counts": column_mismatch_counts,
                "null_summary": null_summary,
                "matched_sample_count": matched_sample_count,
                "stage_timings_ms": stage_timings_ms,
            },
            "artifacts": {
                "source_duplicates": "source_duplicates.parquet",
                "target_duplicates": "target_duplicates.parquet",
                "source_orphans": "source_orphans.parquet",
                "target_orphans": "target_orphans.parquet",
                "mismatches": "mismatches.parquet",
                "matched_sample": "matched_sample.parquet",
            },
        }
    except duckdb.InterruptException as exc:
        raise RunCancelledError("Cancelled by user") from exc
    finally:
        unregister_duckdb_conn(run_id)
        con.close()
