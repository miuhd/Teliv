# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import json
import re
import uuid
from pathlib import Path
from typing import Any

import duckdb
import openpyxl

from app.connectors import tester
from app.core.config import settings
from app.engine.sql_sandbox import (
    SqlSandboxError,
    build_order_by_clause,
    build_starts_with_clause,
    coerce_varchar_numeric_comparisons,
    quote_ident,
    quote_literal,
    validate_limit,
    validate_sql_expression,
)

_ARTIFACT_NAME_RE = re.compile(r"^[A-Za-z0-9_]+$")
_STATIC_ALLOWED_ARTIFACTS = {
    "mismatches",
    "source_orphans",
    "target_orphans",
    "source_duplicates",
    "target_duplicates",
    "matched_sample",
}


def get_parquet_root() -> Path:
    root = Path(settings.parquet_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def resolve_evidence_dir(project_id: uuid.UUID | str, run_id: uuid.UUID | str) -> Path:
    """Create and return a project-isolated Parquet evidence folder."""
    root = get_parquet_root()
    target = (root / str(project_id) / str(run_id)).resolve()
    if not target.is_relative_to(root):
        raise ValueError("Evidence directory escapes PARQUET_ROOT")
    target.mkdir(parents=True, exist_ok=True)
    return target


def resolve_safe_dataset_file(raw_path: str, extra_allowed_roots: list[Path] | None = None) -> Path:
    """Resolve a dataset file path strictly within UPLOAD_ROOT and TELIV_ALLOWED_DATA_DIRS."""
    return tester.resolve_safe_upload_path(raw_path, extra_allowed_roots=extra_allowed_roots)


def _load_xlsx_into_duckdb(con: duckdb.DuckDBPyConnection, table_name: str, file_path: Path, sheet_name: str) -> None:
    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    try:
        sheets = list(wb.sheetnames)
        if not sheets:
            raise ValueError("Workbook has no sheets")
        target_sheet = sheet_name or sheets[0]
        if target_sheet not in sheets:
            raise ValueError(f"Sheet '{target_sheet}' not found in workbook")
        ws = wb[target_sheet]
        row_iter = ws.iter_rows(values_only=True)
        headers_raw = next(row_iter, None)
        if not headers_raw:
            raise ValueError(f"Excel sheet '{target_sheet}' has no header row")
        headers = [str(h) if h is not None else f"col_{idx}" for idx, h in enumerate(headers_raw)]
        cols_ddl = ", ".join(f"{quote_ident(h)} VARCHAR" for h in headers)
        con.execute(f"CREATE OR REPLACE TEMP TABLE {quote_ident(table_name)} ({cols_ddl})")
        rows = [
            tuple(None if v is None else str(v) for v in row[: len(headers)]) + (None,) * max(0, len(headers) - len(row))
            for row in row_iter
        ]
        if rows:
            placeholders = ", ".join(["?"] * len(headers))
            con.executemany(f"INSERT INTO {quote_ident(table_name)} VALUES ({placeholders})", rows)
    finally:
        wb.close()


def _load_fixed_width_into_duckdb(con: duckdb.DuckDBPyConnection, table_name: str, file_path: Path, offsets_json: str) -> None:
    offsets = json.loads(offsets_json or "[]")
    if not isinstance(offsets, list) or not offsets:
        raise ValueError("Fixed width offsets_json must be a non-empty JSON array")
    headers = [str(col["name"]) for col in offsets]
    cols_ddl = ", ".join(f"{quote_ident(h)} VARCHAR" for h in headers)
    con.execute(f"CREATE OR REPLACE TEMP TABLE {quote_ident(table_name)} ({cols_ddl})")
    lines = file_path.read_text(encoding="utf-8", errors="replace").splitlines()
    rows = []
    for line in lines:
        rows.append(tuple(line[int(col["start"]) : int(col["start"]) + int(col["width"])].strip() for col in offsets))
    if rows:
        placeholders = ", ".join(["?"] * len(headers))
        con.executemany(f"INSERT INTO {quote_ident(table_name)} VALUES ({placeholders})", rows)


def _load_postgres_adbc_into_duckdb(
    con: duckdb.DuckDBPyConnection,
    table_name: str,
    config: dict[str, Any],
    secrets: dict[str, str],
    filters: dict[str, Any],
) -> bool:
    """Ingest a PostgreSQL table via ADBC + Arrow with predicate pushdown where safe."""
    import adbc_driver_postgresql.dbapi as pg_adbc

    table_ref = str(config.get("table", "")).strip()
    if not table_ref:
        raise ValueError("Target table name is required for PostgreSQL ADBC source")
    parts = [p.strip() for p in table_ref.split(".")]
    if len(parts) == 2:
        table_sql = f"{quote_ident(parts[0])}.{quote_ident(parts[1])}"
    elif len(parts) == 1:
        schema = str(config.get("schema", "public")).strip() or "public"
        table_sql = f"{quote_ident(schema)}.{quote_ident(parts[0])}"
    else:
        raise SqlSandboxError("Invalid table reference")

    host = str(config.get("host", "localhost"))
    port = int(config.get("port") or 5432)
    database = str(config.get("database", ""))
    username = str(config.get("username", ""))
    password = str(secrets.get("password", ""))
    sslmode = str(config.get("sslmode", "prefer"))
    uri = f"postgresql://{username}:{password}@{host}:{port}/{database}?sslmode={sslmode}"

    # Discover table schema first, then push safe filters directly to PostgreSQL
    with pg_adbc.connect(uri) as pg_conn:
        with pg_conn.cursor() as cur:
            cur.execute(f"SELECT * FROM {table_sql} LIMIT 0")
            col_names = [desc[0] for desc in (cur.description or [])]
            allowed_cols = set(col_names)
            where_clauses: list[str] = []
            if filters.get("where"):
                where_clauses.append(f"({validate_sql_expression(str(filters['where']), allowed_cols)})")
            if filters.get("starts_with") and isinstance(filters["starts_with"], dict):
                sw = filters["starts_with"]
                if sw.get("column") and sw.get("prefix") is not None:
                    where_clauses.append(build_starts_with_clause(str(sw["column"]), str(sw["prefix"]), allowed_cols))

            sql = f"SELECT * FROM {table_sql}"
            if where_clauses:
                sql += " WHERE " + " AND ".join(where_clauses)
            if filters.get("order_by"):
                sql += " ORDER BY " + build_order_by_clause(filters["order_by"], allowed_cols)
            if filters.get("limit") is not None:
                sql += f" LIMIT {validate_limit(filters['limit'])}"
            cur.execute(sql)
            arrow_tbl = cur.fetch_arrow_table()

    raw_reg = f"__adbc_raw_{table_name}"
    con.register(raw_reg, arrow_tbl)
    con.execute(f"CREATE OR REPLACE TEMP VIEW {quote_ident(table_name)} AS SELECT * FROM {quote_ident(raw_reg)}")
    return True


def load_dataset_into_view(
    con: duckdb.DuckDBPyConnection,
    view_name: str,
    spec: dict[str, Any],
    extra_allowed_roots: list[Path] | None = None,
) -> list[str]:
    """Load a file or ADBC dataset into a DuckDB view, apply sandboxed filters, and return column names."""
    connector_type = str(spec.get("connector_type", "")).strip()
    config = dict(spec.get("config") or {})
    secrets = dict(spec.get("secrets") or {})
    filters = dict(spec.get("filters") or config.get("filters") or {})

    raw_view = f"__raw_{view_name}"
    filters_already_pushed = False

    if connector_type == "postgresql":
        # Merge table/schema selection from dataset-level filters or config
        merged_cfg = {**config, **{k: v for k, v in filters.items() if k in ("table", "schema")}}
        filters_already_pushed = _load_postgres_adbc_into_duckdb(con, raw_view, merged_cfg, secrets, filters)
    else:
        raw_file = str(filters.get("file_path") or config.get("file_path") or "")
        path = resolve_safe_dataset_file(raw_file, extra_allowed_roots=extra_allowed_roots)
        suffix = path.suffix.lower()

        if connector_type == "xlsx":
            sheet_name = str(filters.get("sheet_name") or config.get("sheet_name") or "")
            _load_xlsx_into_duckdb(con, raw_view, path, sheet_name)
        elif connector_type == "fixed_width":
            _load_fixed_width_into_duckdb(con, raw_view, path, str(config.get("offsets_json", "")))
        elif connector_type == "noheader":
            read_expr = tester.build_duckdb_read_expr(connector_type, path, config)
            con.execute(f"CREATE OR REPLACE TEMP VIEW {quote_ident(raw_view)}_nh AS SELECT * FROM {read_expr}")
            rel = con.sql(f"SELECT * FROM {quote_ident(raw_view)}_nh LIMIT 0")
            raw_cols = [c.strip() for c in str(config.get("column_names", "")).split(",") if c.strip()]
            proj = ", ".join(
                f"{quote_ident(col)} AS {quote_ident(raw_cols[idx] if idx < len(raw_cols) else col)}"
                for idx, col in enumerate(rel.columns)
            )
            con.execute(f"CREATE OR REPLACE TEMP VIEW {quote_ident(raw_view)} AS SELECT {proj} FROM {quote_ident(raw_view)}_nh")
        elif connector_type in ("parquet", "json", "csv_txt", "dat", "gz") or suffix == ".parquet":
            read_expr = tester.build_duckdb_read_expr(connector_type, path, config)
            con.execute(f"CREATE OR REPLACE TEMP VIEW {quote_ident(raw_view)} AS SELECT * FROM {read_expr}")
        else:
            raise ValueError(f"Unsupported dataset connector for engine execution: {connector_type}")

    desc_rows = con.execute(f"DESCRIBE SELECT * FROM {quote_ident(raw_view)} LIMIT 0").fetchall()
    cols = [str(r[0]) for r in desc_rows]
    varchar_cols = {str(r[0]) for r in desc_rows if str(r[1]).upper() == "VARCHAR"}
    allowed_cols = set(cols)

    if filters_already_pushed:
        con.execute(f"CREATE OR REPLACE TEMP VIEW {quote_ident(view_name)} AS SELECT * FROM {quote_ident(raw_view)}")
        return cols

    where_clauses: list[str] = []
    if filters.get("where"):
        safe_where = validate_sql_expression(str(filters["where"]), allowed_cols)
        where_clauses.append(f"({coerce_varchar_numeric_comparisons(safe_where, varchar_cols)})")
    if filters.get("starts_with") and isinstance(filters["starts_with"], dict):
        sw = filters["starts_with"]
        if sw.get("column") and sw.get("prefix") is not None:
            where_clauses.append(build_starts_with_clause(str(sw["column"]), str(sw["prefix"]), allowed_cols))

    sql = f"SELECT * FROM {quote_ident(raw_view)}"
    if where_clauses:
        sql += " WHERE " + " AND ".join(where_clauses)
    if filters.get("order_by"):
        sql += " ORDER BY " + build_order_by_clause(filters["order_by"], allowed_cols)
    if filters.get("limit") is not None:
        sql += f" LIMIT {validate_limit(filters['limit'])}"

    con.execute(f"CREATE OR REPLACE TEMP VIEW {quote_ident(view_name)} AS {sql}")
    return cols


def write_parquet_from_query(con: duckdb.DuckDBPyConnection, query_sql: str, dest_path: Path) -> int:
    """Materialize a DuckDB query into ZSTD-compressed Parquet and return row count from COPY."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    escaped_dest = quote_literal(str(dest_path))
    row = con.execute(f"COPY ({query_sql}) TO {escaped_dest} (FORMAT PARQUET, COMPRESSION ZSTD)").fetchone()
    if row and row[0] is not None:
        return int(row[0])
    return int(con.execute(f"SELECT COUNT(*) FROM read_parquet({escaped_dest})").fetchone()[0])


def validate_artifact_name(artifact: str) -> str:
    if not _ARTIFACT_NAME_RE.match(artifact or ""):
        raise ValueError("Invalid evidence artifact name")
    if artifact in _STATIC_ALLOWED_ARTIFACTS or artifact.startswith("dq_violations_"):
        return artifact
    raise ValueError(f"Unsupported evidence artifact '{artifact}'")


def _json_safe_cell(val: Any) -> Any:
    if val is None or isinstance(val, (bool, int, float, str)):
        return val
    return str(val)


def _resolve_safe_parquet_file(
    evidence_dir: Path,
    artifact: str,
    allowed_root: Path | None = None,
) -> tuple[str, Path]:
    safe_artifact = validate_artifact_name(artifact)
    root = (allowed_root or get_parquet_root()).resolve()
    resolved_dir = evidence_dir.resolve()
    if not resolved_dir.is_relative_to(root):
        raise ValueError("Evidence directory escapes allowed root")

    pq_path = (resolved_dir / f"{safe_artifact}.parquet").resolve()
    if not pq_path.is_relative_to(resolved_dir):
        raise ValueError("Parquet path traversal rejected")
    if not pq_path.exists() or not pq_path.is_file():
        raise FileNotFoundError(f"Evidence artifact '{safe_artifact}' not found")
    return safe_artifact, pq_path


def list_evidence_artifacts(
    evidence_dir: Path,
    allowed_root: Path | None = None,
) -> list[dict[str, Any]]:
    """Return available Parquet evidence artifacts and row counts safely confined to PARQUET_ROOT."""
    root = (allowed_root or get_parquet_root()).resolve()
    resolved_dir = evidence_dir.resolve()
    if not resolved_dir.is_relative_to(root) or not resolved_dir.exists() or not resolved_dir.is_dir():
        return []

    results: list[dict[str, Any]] = []
    con = tester.open_duckdb()
    try:
        for pq_file in sorted(resolved_dir.glob("*.parquet")):
            stem = pq_file.stem
            try:
                validate_artifact_name(stem)
                safe_file = pq_file.resolve()
                if not safe_file.is_relative_to(resolved_dir):
                    continue
                count = int(con.execute(f"SELECT COUNT(*) FROM read_parquet({quote_literal(str(safe_file))})").fetchone()[0])
                results.append({"artifact": stem, "row_count": count})
            except Exception:
                continue
    finally:
        con.close()
    return results


def read_parquet_page(
    evidence_dir: Path,
    artifact: str,
    offset: int = 0,
    limit: int = 50,
    allowed_root: Path | None = None,
    search: str | None = None,
    column: str | None = None,
) -> dict[str, Any]:
    """Read a bounded, optionally filtered page of rows from an evidence Parquet file via DuckDB."""
    if offset < 0 or limit < 1 or limit > 1000:
        raise ValueError("Pagination parameters out of bounds")
    safe_artifact, pq_path = _resolve_safe_parquet_file(evidence_dir, artifact, allowed_root=allowed_root)

    con = tester.open_duckdb()
    try:
        escaped_pq = quote_literal(str(pq_path))
        columns = con.sql(f"SELECT * FROM read_parquet({escaped_pq}) LIMIT 0").columns

        where_parts: list[str] = []
        params: list[Any] = []
        if column and column.strip() and safe_artifact == "mismatches" and "mismatched_columns" in columns:
            where_parts.append("LOWER(CAST(mismatched_columns AS VARCHAR)) LIKE ?")
            params.append(f'%"{column.strip().lower()}"%')

        if search and search.strip() and columns:
            concat_expr = "concat_ws(' ', " + ", ".join(f"COALESCE(CAST({quote_ident(c)} AS VARCHAR), '')" for c in columns) + ")"
            where_parts.append(f"LOWER({concat_expr}) LIKE ?")
            params.append(f"%{search.strip().lower()}%")

        where_sql = (" WHERE " + " AND ".join(where_parts)) if where_parts else ""
        total_rows = int(
            con.execute(f"SELECT COUNT(*) FROM read_parquet({escaped_pq}){where_sql}", params).fetchone()[0]
        )
        res = con.execute(
            f"SELECT * FROM read_parquet({escaped_pq}){where_sql} LIMIT ? OFFSET ?",
            [*params, int(limit), int(offset)],
        )
        raw_rows = res.fetchall()
        rows = [
            {col: _json_safe_cell(val) for col, val in zip(columns, row)}
            for row in raw_rows
        ]
        return {
            "artifact": safe_artifact,
            "total_rows": total_rows,
            "offset": offset,
            "limit": limit,
            "columns": columns,
            "rows": rows,
        }
    finally:
        con.close()


def read_parquet_rows_bounded(
    evidence_dir: Path,
    artifact: str,
    limit: int = 50000,
    allowed_root: Path | None = None,
) -> tuple[list[str], list[dict[str, Any]], int]:
    """Read up to `limit` rows cleanly from a Parquet artifact inside PARQUET_ROOT."""
    safe_artifact, pq_path = _resolve_safe_parquet_file(evidence_dir, artifact, allowed_root=allowed_root)
    _ = safe_artifact
    con = tester.open_duckdb()
    try:
        escaped_pq = quote_literal(str(pq_path))
        total_rows = int(con.execute(f"SELECT COUNT(*) FROM read_parquet({escaped_pq})").fetchone()[0])
        res = con.execute(f"SELECT * FROM read_parquet({escaped_pq}) LIMIT ?", [int(limit)])
        columns = [desc[0] for desc in (res.description or [])]
        rows = [
            {col: val for col, val in zip(columns, row)}
            for row in res.fetchall()
        ]
        return columns, rows, total_rows
    finally:
        con.close()
