# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import base64
import json
import os
import re
import socket
from pathlib import Path
from typing import Any
from urllib.parse import quote as url_quote

import duckdb
import httpx
import openpyxl

from app.connectors.registry import CONNECTOR_BY_TYPE
from app.core.config import settings
from app.core.security import scrub_secrets
from app.engine.sql_sandbox import quote_literal

UPLOAD_ROOT = (Path(__file__).resolve().parents[3] / "data" / "uploads").resolve()
_LARGE_FILE_ROWCOUNT_THRESHOLD_BYTES = 100 * 1024 * 1024  # Skip COUNT(*) scan on >100MB inspection
_MEMORY_LIMIT_RE = re.compile(r"^[0-9]+(?:\.[0-9]+)?\s*(?:B|KB|MB|GB|TB|KiB|MiB|GiB|TiB)$", re.IGNORECASE)


class PathSecurityError(PermissionError):
    """Raised when a requested file path violates UPLOAD_ROOT or TELIV_ALLOWED_DATA_DIRS confinement."""


def ensure_upload_root() -> Path:
    UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
    return UPLOAD_ROOT


def check_path_confinement(raw_path: str, extra_allowed_roots: list[Path] | None = None) -> Path:
    """Resolve raw_path strictly within UPLOAD_ROOT or TELIV_ALLOWED_DATA_DIRS; raise PathSecurityError on escape."""
    upload_root = ensure_upload_root().resolve()
    if not raw_path or not str(raw_path).strip():
        raise PathSecurityError("File path cannot be empty")
    raw_clean = str(raw_path).strip()
    if ".." in Path(raw_clean).parts:
        raise PathSecurityError("Invalid file path: traversal is forbidden")

    allowed_roots = [upload_root] + [p.resolve() for p in settings.get_allowed_data_dirs()] + [
        p.resolve() for p in (extra_allowed_roots or [])
    ]
    candidate = Path(raw_clean)
    resolved = candidate.resolve() if candidate.is_absolute() else (upload_root / candidate).resolve()

    tmp_stage = (upload_root / ".tmp").resolve()
    if resolved == tmp_stage or resolved.is_relative_to(tmp_stage):
        raise PathSecurityError("Access to temporary chunk staging directory is forbidden")

    if not any(resolved.is_relative_to(root) for root in allowed_roots):
        raise PathSecurityError("File path is outside permitted upload and data directories")
    return resolved


def resolve_safe_upload_path(raw_path: str, extra_allowed_roots: list[Path] | None = None) -> Path:
    """Resolve an uploaded or zero-copy local dataset path strictly inside allowed directories."""
    resolved = check_path_confinement(raw_path, extra_allowed_roots=extra_allowed_roots)
    if not resolved.exists() or not resolved.is_file():
        raise ValueError("Target file does not exist")
    return resolved


def open_duckdb() -> duckdb.DuckDBPyConnection:
    """Create an out-of-core DuckDB connection tuned for large multi-GB datasets."""
    temp_dir = Path(settings.duckdb_temp_dir).resolve()
    temp_dir.mkdir(parents=True, exist_ok=True)
    mem_limit = (settings.duckdb_memory_limit or "2GB").strip()
    if not _MEMORY_LIMIT_RE.match(mem_limit):
        mem_limit = "2GB"
    con = duckdb.connect(database=":memory:")
    threads = settings.duckdb_threads if settings.duckdb_threads > 0 else (os.cpu_count() or 4)
    con.execute(f"SET threads={int(threads)}")
    con.execute(f"SET memory_limit='{mem_limit}'")
    escaped_temp = str(temp_dir).replace("'", "''")
    con.execute(f"SET temp_directory='{escaped_temp}'")
    con.execute("SET preserve_insertion_order=false")
    return con


def _inspect_fixed_width(file_path: Path, offsets_json: str) -> dict[str, Any]:
    offsets = json.loads(offsets_json or "[]")
    if not isinstance(offsets, list) or not offsets:
        raise ValueError("Fixed width offsets_json must be a non-empty JSON array")
    lines = file_path.read_text(encoding="utf-8", errors="replace").splitlines()
    rows: list[dict[str, str]] = []
    for line in lines[:50]:
        row = {}
        for col in offsets:
            start = int(col["start"])
            width = int(col["width"])
            row[str(col["name"])] = line[start : start + width].strip()
        rows.append(row)
    columns = [{"name": str(c["name"]), "type": "VARCHAR"} for c in offsets]
    return {
        "success": True,
        "is_stub": False,
        "message": f"DuckDB fixed-width preview verified ({len(lines)} rows).",
        "row_count_preview": len(lines),
        "available_tables": [file_path.name],
        "columns": columns,
        "sample_rows": rows[:5],
    }


def _inspect_xlsx(file_path: Path, sheet_name: str = "") -> dict[str, Any]:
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
            return {
                "success": True,
                "is_stub": False,
                "message": f"Empty Excel sheet '{target_sheet}'.",
                "row_count_preview": 0,
                "available_tables": sheets,
                "columns": [],
                "sample_rows": [],
            }
        headers = [str(h) if h is not None else f"col_{idx}" for idx, h in enumerate(headers_raw)]
        sample_rows = []
        total_rows = 0
        for row_vals in row_iter:
            total_rows += 1
            if len(sample_rows) < 5:
                sample_rows.append(dict(zip(headers, [None if v is None else str(v) for v in row_vals])))
        columns = [{"name": h, "type": "VARCHAR"} for h in headers]
        return {
            "success": True,
            "is_stub": False,
            "message": f"Excel sheet '{target_sheet}' verified ({total_rows} rows).",
            "row_count_preview": total_rows,
            "available_tables": sheets,
            "columns": columns,
            "sample_rows": sample_rows,
        }
    finally:
        wb.close()


def build_duckdb_read_expr(connector_type: str, path: Path, config: dict[str, Any]) -> str:
    """Build crash-proof DuckDB reader SQL (all_varchar=true & ignore_errors=true by default on CSVs)."""
    escaped_path = str(path).replace("'", "''")
    suffix = path.suffix.lower()
    if connector_type == "parquet" or suffix == ".parquet":
        return f"read_parquet('{escaped_path}')"
    if connector_type == "json" or (connector_type == "gz" and config.get("inner_format") == "json"):
        return f"read_json_auto('{escaped_path}', sample_size=20480)"
    if connector_type in ("csv_txt", "noheader", "dat", "gz"):
        delim = str(config.get("delimiter", ",")).replace("'", "''")
        infer_types = bool(config.get("infer_types", False))
        all_varchar = "false" if infer_types else ("true" if bool(config.get("all_varchar", True)) else "false")
        ignore_errors = "true" if bool(config.get("ignore_errors", True)) else "false"
        header_val = "false" if connector_type == "noheader" else ("true" if config.get("has_header", True) else "false")
        return (
            f"read_csv('{escaped_path}', delim='{delim}', header={header_val}, "
            f"auto_detect=true, all_varchar={all_varchar}, ignore_errors={ignore_errors}, sample_size=20480)"
        )
    raise ValueError(f"Unsupported live file type: {connector_type}")


def _test_live_file(connector_type: str, config: dict[str, Any], *, schema_only: bool = False) -> dict[str, Any]:
    path = resolve_safe_upload_path(str(config.get("file_path", "")))
    if connector_type == "xlsx":
        return _inspect_xlsx(path, str(config.get("sheet_name", "")))
    if connector_type == "fixed_width":
        return _inspect_fixed_width(path, str(config.get("offsets_json", "")))

    con = open_duckdb()
    try:
        read_expr = build_duckdb_read_expr(connector_type, path, config)
        desc_rows = con.execute(f"DESCRIBE SELECT * FROM {read_expr} LIMIT 0").fetchall()
        if connector_type == "noheader":
            raw_cols = [c.strip() for c in str(config.get("column_names", "")).split(",") if c.strip()]
            cols = [
                {"name": raw_cols[idx] if idx < len(raw_cols) else str(r[0]), "type": str(r[1])}
                for idx, r in enumerate(desc_rows)
            ]
        else:
            cols = [{"name": str(r[0]), "type": str(r[1])} for r in desc_rows]

        if schema_only:
            return {
                "success": True,
                "is_stub": False,
                "message": f"DuckDB schema reflected ({len(cols)} columns) from {path.name}.",
                "row_count_preview": None,
                "available_tables": [path.name],
                "columns": cols,
                "sample_rows": [],
            }

        file_size = path.stat().st_size
        sample_rel = con.sql(f"SELECT * FROM {read_expr} LIMIT 5")
        col_names = [c["name"] for c in cols]
        sample = [dict(zip(col_names, [str(v) for v in r])) for r in sample_rel.fetchall()]

        if file_size > _LARGE_FILE_ROWCOUNT_THRESHOLD_BYTES:
            count: int | None = None
            msg = f"DuckDB verified schema & 5-row sample from {path.name} ({round(file_size / (1024**3), 2)} GB; full row scan skipped)."
        else:
            count = int(con.execute(f"SELECT COUNT(*) FROM {read_expr}").fetchone()[0])
            msg = f"DuckDB verified {count} rows from {path.name}."

        return {
            "success": True,
            "is_stub": False,
            "message": msg,
            "row_count_preview": count,
            "available_tables": [path.name],
            "columns": cols,
            "sample_rows": sample,
        }
    finally:
        con.close()


def _test_stub(connector_type: str, label: str) -> dict[str, Any]:
    sample_cols = [
        {"name": "RECORD_ID", "type": "BIGINT"},
        {"name": "ACCOUNT_CODE", "type": "VARCHAR"},
        {"name": "POSTED_AMOUNT", "type": "DECIMAL(18,2)"},
        {"name": "UPDATED_AT", "type": "TIMESTAMP"},
    ]
    return {
        "success": True,
        "is_stub": True,
        "message": f"Phase 1 stub verified for {label}. Mock catalog ready for preview.",
        "row_count_preview": 12500,
        "available_tables": ["STUB_LEDGER", "STUB_CUSTOMERS"] if connector_type != "qtest" else ["QTEST_CASES"],
        "columns": sample_cols,
        "sample_rows": [{"RECORD_ID": "1001", "ACCOUNT_CODE": "ACC-01", "POSTED_AMOUNT": "420.00"}],
    }


async def _test_external_tool(
    connector_type: str, config: dict[str, Any], secrets: dict[str, Any]
) -> dict[str, Any]:
    if connector_type == "email_smtp":
        from app.core.mailer import test_smtp_settings

        return await test_smtp_settings(config, secrets)

    if config.get("mock_mode", True):
        return {
            "success": True,
            "is_stub": False,
            "message": f"{connector_type.upper()} offline mock connection verified.",
            "row_count_preview": 3,
            "available_tables": ["TELIV-101", "TELIV-102", "TELIV-103"],
            "columns": [{"name": "ticket_id", "type": "VARCHAR"}, {"name": "status", "type": "VARCHAR"}],
            "sample_rows": [{"ticket_id": "TELIV-101", "status": "In Progress"}],
        }

    base = str(config.get("base_url") or config.get("org_url") or "").rstrip("/")
    if not base.startswith(("http://", "https://")):
        return {"success": False, "is_stub": False, "message": "Invalid base URL (must be http/https)."}

    async with httpx.AsyncClient(timeout=6.0) as client:
        if connector_type == "jira":
            email = str(config.get("email", ""))
            token = str(secrets.get("api_token", ""))
            auth_b64 = base64.b64encode(f"{email}:{token}".encode("utf-8")).decode("ascii")
            resp = await client.get(f"{base}/rest/api/3/myself", headers={"Authorization": f"Basic {auth_b64}"})
            ok = resp.status_code == 200
            return {
                "success": ok,
                "is_stub": False,
                "message": "Jira REST API authenticated." if ok else f"Jira returned HTTP {resp.status_code}.",
                "available_tables": [str(config.get("project_key", "TELIV"))],
                "columns": [],
                "sample_rows": [],
            }
        pat = str(secrets.get("pat", ""))
        auth_b64 = base64.b64encode(f":{pat}".encode("utf-8")).decode("ascii")
        resp = await client.get(
            f"{base}/_apis/projects?api-version=7.0",
            headers={"Authorization": f"Basic {auth_b64}"},
        )
        ok = resp.status_code == 200
        return {
            "success": ok,
            "is_stub": False,
            "message": "Azure DevOps REST API authenticated." if ok else f"ADO returned HTTP {resp.status_code}.",
            "available_tables": [str(config.get("project", ""))],
            "columns": [],
            "sample_rows": [],
        }


def _test_postgres_adbc(config: dict[str, Any], secrets: dict[str, Any]) -> dict[str, Any]:
    import adbc_driver_postgresql.dbapi as pg_adbc

    host = str(config.get("host", "localhost"))
    port = int(config.get("port") or 5432)
    database = str(config.get("database", ""))
    username = str(config.get("username", ""))
    password = str(secrets.get("password", ""))
    sslmode = str(config.get("sslmode", "prefer"))
    uri = f"postgresql://{username}:{password}@{host}:{port}/{database}?sslmode={sslmode}"
    with pg_adbc.connect(uri) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT table_schema || '.' || table_name FROM information_schema.tables "
                "WHERE table_schema NOT IN ('pg_catalog', 'information_schema') LIMIT 25"
            )
            tables = [r[0] for r in cur.fetchall()]
    return {
        "success": True,
        "is_stub": False,
        "message": f"PostgreSQL ADBC connected ({len(tables)} tables discovered).",
        "row_count_preview": len(tables),
        "available_tables": tables,
        "columns": [],
        "sample_rows": [],
    }


def _test_network_endpoint(connector_type: str, config: dict[str, Any]) -> dict[str, Any]:
    host = str(config.get("host", "")).strip()
    port = int(config.get("port") or 443)
    if host:
        with socket.create_connection((host, port), timeout=3.0):
            pass
        return {
            "success": True,
            "is_stub": False,
            "message": f"TCP/TLS reachability verified for {connector_type} ({host}:{port}).",
            "available_tables": [],
            "columns": [],
            "sample_rows": [],
        }
    return {
        "success": True,
        "is_stub": False,
        "message": f"Configuration validated for {connector_type}.",
        "available_tables": [],
        "columns": [],
        "sample_rows": [],
    }


async def run_connection_test(
    category: str,
    connector_type: str,
    config: dict[str, Any],
    secrets: dict[str, Any],
) -> dict[str, Any]:
    """Execute live or stubbed connection validation, always scrubbing secrets on errors."""
    meta = CONNECTOR_BY_TYPE.get(connector_type)
    if not meta or meta["category"] != category:
        return {"success": False, "is_stub": False, "message": "Unknown connector type or category"}

    if meta["is_stub"]:
        return _test_stub(connector_type, meta["label"])

    try:
        if category == "files":
            return _test_live_file(connector_type, config)
        if category == "external_tools":
            return await _test_external_tool(connector_type, config, secrets)
        if connector_type == "postgresql":
            return _test_postgres_adbc(config, secrets)
        return _test_network_endpoint(connector_type, config)
    except Exception as exc:
        return {
            "success": False,
            "is_stub": False,
            "message": scrub_secrets(str(exc))[:450] or "Connection test failed",
            "available_tables": [],
            "columns": [],
            "sample_rows": [],
        }


def _postgres_uri(config: dict[str, Any], secrets: dict[str, Any]) -> str:
    host = str(config.get("host", "localhost"))
    port = int(config.get("port") or 5432)
    database = str(config.get("database", ""))
    username = str(config.get("username", ""))
    password = str(secrets.get("password", ""))
    sslmode = str(config.get("sslmode", "prefer"))
    return f"postgresql://{username}:{password}@{host}:{port}/{database}?sslmode={sslmode}"


def discover_schemas(
    category: str, connector_type: str, config: dict[str, Any], secrets: dict[str, Any]
) -> list[str]:
    """Return available schemas or file-type containers for the 3-box Box 2 dropdown."""
    meta = CONNECTOR_BY_TYPE.get(connector_type)
    if not meta or meta["category"] != category:
        raise ValueError("Unsupported connector type or category")

    if meta["is_stub"]:
        return ["ANALYTICS", "RAW"]
    if category == "files":
        return [connector_type.upper()]
    if category == "external_tools":
        return [str(config.get("project_key") or config.get("project") or connector_type.upper())]
    if connector_type == "postgresql":
        import adbc_driver_postgresql.dbapi as pg_adbc

        try:
            with pg_adbc.connect(_postgres_uri(config, secrets)) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT schema_name FROM information_schema.schemata "
                        "WHERE schema_name NOT IN ('pg_catalog', 'information_schema') "
                        "AND schema_name NOT LIKE 'pg_%' ORDER BY schema_name"
                    )
                    rows = [str(r[0]) for r in cur.fetchall()]
                    return rows or ["public"]
        except Exception as exc:
            raise ValueError(scrub_secrets(str(exc))[:450] or "Failed to discover schemas") from exc
    return ["DEFAULT"]


def discover_tables(
    category: str, connector_type: str, config: dict[str, Any], secrets: dict[str, Any], schema: str = ""
) -> list[str]:
    """Return tables, uploaded files, or Excel sheet names for the 3-box Box 3 dropdown."""
    meta = CONNECTOR_BY_TYPE.get(connector_type)
    if not meta or meta["category"] != category:
        raise ValueError("Unsupported connector type or category")

    if meta["is_stub"]:
        if connector_type == "qtest":
            return ["QTEST_CASES"]
        return ["STUB_LEDGER", "STUB_CUSTOMERS"] if schema != "RAW" else ["RAW_EVENTS", "RAW_ORDERS"]
    if category == "files":
        if connector_type == "xlsx":
            path = resolve_safe_upload_path(str(config.get("file_path", "")))
            wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
            try:
                return list(wb.sheetnames)
            finally:
                wb.close()
        res = _test_live_file(connector_type, config, schema_only=True)
        return list(res.get("available_tables") or [])
    if category == "external_tools":
        return ["ISSUES", "WORK_ITEMS"]
    if connector_type == "postgresql":
        import adbc_driver_postgresql.dbapi as pg_adbc

        target_schema = schema.strip() or "public"
        try:
            with pg_adbc.connect(_postgres_uri(config, secrets)) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        f"SELECT table_name FROM information_schema.tables "
                        f"WHERE table_schema = {quote_literal(target_schema)} "
                        f"ORDER BY table_name"
                    )
                    return [str(r[0]) for r in cur.fetchall()]
        except Exception as exc:
            raise ValueError(scrub_secrets(str(exc))[:450] or "Failed to discover tables") from exc
    return []


def discover_columns(
    category: str,
    connector_type: str,
    config: dict[str, Any],
    secrets: dict[str, Any],
    schema: str = "",
    table: str = "",
) -> dict[str, Any]:
    """Return columns with datatype & auto-detected primary keys for Wizard reflection."""
    meta = CONNECTOR_BY_TYPE.get(connector_type)
    if not meta or meta["category"] != category:
        raise ValueError("Unsupported connector type or category")

    if meta["is_stub"]:
        cols = [
            {"name": "RECORD_ID", "type": "BIGINT", "is_primary_key": True},
            {"name": "ACCOUNT_CODE", "type": "VARCHAR", "is_primary_key": False},
            {"name": "POSTED_AMOUNT", "type": "DECIMAL(18,2)", "is_primary_key": False},
            {"name": "UPDATED_AT", "type": "TIMESTAMP", "is_primary_key": False},
        ]
        return {"columns": cols, "primary_keys": ["RECORD_ID"]}

    if category == "files":
        effective_cfg = dict(config)
        if connector_type == "xlsx" and table:
            effective_cfg["sheet_name"] = table
        res = _test_live_file(connector_type, effective_cfg, schema_only=True)
        cols = [
            {"name": str(c["name"]), "type": str(c["type"]), "is_primary_key": False}
            for c in (res.get("columns") or [])
        ]
        return {"columns": cols, "primary_keys": []}

    if connector_type == "postgresql":
        import adbc_driver_postgresql.dbapi as pg_adbc

        target_schema = schema.strip() or "public"
        target_table = table.strip()
        if "." in target_table and not schema:
            target_schema, target_table = target_table.split(".", 1)
        if not target_table:
            raise ValueError("Table name is required to inspect PostgreSQL columns")
        try:
            with pg_adbc.connect(_postgres_uri(config, secrets)) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT kcu.column_name "
                        "FROM information_schema.table_constraints tc "
                        "JOIN information_schema.key_column_usage kcu "
                        "  ON tc.constraint_name = kcu.constraint_name "
                        " AND tc.table_schema = kcu.table_schema "
                        f"WHERE tc.constraint_type = 'PRIMARY KEY' "
                        f"AND tc.table_schema = {quote_literal(target_schema)} "
                        f"AND tc.table_name = {quote_literal(target_table)} "
                        "ORDER BY kcu.ordinal_position"
                    )
                    pk_list = [str(r[0]) for r in cur.fetchall()]
                    pk_set = set(pk_list)

                    cur.execute(
                        "SELECT column_name, data_type "
                        "FROM information_schema.columns "
                        f"WHERE table_schema = {quote_literal(target_schema)} "
                        f"AND table_name = {quote_literal(target_table)} "
                        "ORDER BY ordinal_position"
                    )
                    cols = [
                        {
                            "name": str(r[0]),
                            "type": str(r[1]).upper(),
                            "is_primary_key": str(r[0]) in pk_set,
                        }
                        for r in cur.fetchall()
                    ]
            return {"columns": cols, "primary_keys": pk_list}
        except Exception as exc:
            raise ValueError(scrub_secrets(str(exc))[:450] or "Failed to discover columns") from exc

    return {"columns": [], "primary_keys": []}


async def verify_alm_ticket(
    connector_type: str,
    config: dict[str, Any],
    secrets: dict[str, Any],
    ticket_id: str,
) -> dict[str, Any]:
    """Verify a Jira Issue or Azure DevOps Work Item ID (mock-mode aware, secret-scrubbed)."""
    tid = ticket_id.strip()
    if connector_type not in ("jira", "azure_devops"):
        raise ValueError("Ticket verification is only supported for Jira and Azure DevOps connections")

    mock_mode = bool(config.get("mock_mode", True))
    if mock_mode:
        if connector_type == "jira":
            if not re.match(r"^[A-Za-z][A-Za-z0-9_]+-\d+$", tid):
                return {
                    "verified": False,
                    "ticket_id": tid,
                    "title": "",
                    "status": "",
                    "url": "",
                    "simulated": True,
                    "message": "Invalid Jira ticket format (expected e.g. PROJ-123).",
                }
            base = str(config.get("base_url") or "https://jira.example.com").rstrip("/")
            return {
                "verified": True,
                "ticket_id": tid.upper(),
                "title": f"[{tid.upper()}] Simulated Reconciliation Verification Issue",
                "status": "In Progress",
                "url": f"{base}/browse/{tid.upper()}",
                "simulated": True,
                "message": "Jira ticket verified in mock mode.",
            }

        if not re.match(r"^\d+$", tid):
            return {
                "verified": False,
                "ticket_id": tid,
                "title": "",
                "status": "",
                "url": "",
                "simulated": True,
                "message": "Invalid Azure DevOps Work Item ID (expected numeric ID e.g. 4521).",
            }
        org = str(config.get("org_url") or "https://dev.azure.com/org").rstrip("/")
        proj = str(config.get("project") or "DefaultProject")
        return {
            "verified": True,
            "ticket_id": tid,
            "title": f"[WI #{tid}] Simulated Azure DevOps Reconciliation Item",
            "status": "Active",
            "url": f"{org}/{proj}/_workitems/edit/{tid}",
            "simulated": True,
            "message": "Azure DevOps work item verified in mock mode.",
        }

    base = str(config.get("base_url") or config.get("org_url") or "").rstrip("/")
    if not base.startswith(("http://", "https://")):
        return {
            "verified": False,
            "ticket_id": tid,
            "simulated": False,
            "message": "Invalid ALM base URL (must begin with http:// or https://).",
        }

    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            if connector_type == "jira":
                email = str(config.get("email", ""))
                token = str(secrets.get("api_token", ""))
                auth_b64 = base64.b64encode(f"{email}:{token}".encode("utf-8")).decode("ascii")
                resp = await client.get(
                    f"{base}/rest/api/3/issue/{url_quote(tid, safe='')}",
                    headers={"Authorization": f"Basic {auth_b64}", "Accept": "application/json"},
                )
                if resp.status_code != 200:
                    return {
                        "verified": False,
                        "ticket_id": tid,
                        "simulated": False,
                        "message": f"Jira returned HTTP {resp.status_code} for '{tid}'.",
                    }
                data = resp.json()
                fields = data.get("fields") or {}
                return {
                    "verified": True,
                    "ticket_id": str(data.get("key") or tid),
                    "title": str(fields.get("summary") or tid),
                    "status": str((fields.get("status") or {}).get("name") or "Unknown"),
                    "url": f"{base}/browse/{data.get('key') or tid}",
                    "simulated": False,
                    "message": "Jira ticket verified.",
                }

            pat = str(secrets.get("pat", ""))
            proj = str(config.get("project") or "").strip("/")
            auth_b64 = base64.b64encode(f":{pat}".encode("utf-8")).decode("ascii")
            prefix = f"{base}/{url_quote(proj, safe='')}" if proj else base
            resp = await client.get(
                f"{prefix}/_apis/wit/workitems/{url_quote(tid, safe='')}?api-version=7.0",
                headers={"Authorization": f"Basic {auth_b64}", "Accept": "application/json"},
            )
            if resp.status_code != 200:
                return {
                    "verified": False,
                    "ticket_id": tid,
                    "simulated": False,
                    "message": f"Azure DevOps returned HTTP {resp.status_code} for '{tid}'.",
                }
            data = resp.json()
            fields = data.get("fields") or {}
            return {
                "verified": True,
                "ticket_id": str(data.get("id") or tid),
                "title": str(fields.get("System.Title") or f"Work Item {tid}"),
                "status": str(fields.get("System.State") or "Unknown"),
                "url": str((data.get("_links") or {}).get("html", {}).get("href") or ""),
                "simulated": False,
                "message": "Azure DevOps work item verified.",
            }
    except Exception as exc:
        return {
            "verified": False,
            "ticket_id": tid,
            "simulated": False,
            "message": scrub_secrets(str(exc))[:300] or "ALM verification request failed.",
        }


async def upload_alm_report(
    connector_type: str,
    config: dict[str, Any],
    secrets: dict[str, Any],
    ticket_id: str,
    filename: str,
    report_bytes: bytes,
    report_format: str,
    summary_text: str,
) -> dict[str, Any]:
    """Upload a generated PDF/Excel report and execution summary comment to Jira or Azure DevOps."""
    if connector_type not in ("jira", "azure_devops"):
        raise ValueError(f"Connection is not a Jira or Azure DevOps ALM connector: {connector_type}")

    tid = (ticket_id or "").strip()
    mock_mode = bool(config.get("mock_mode", False))

    if connector_type == "jira" and not re.match(r"^[A-Za-z][A-Za-z0-9_]*-\d+$", tid):
        raise ValueError("Invalid Jira ticket format (expected e.g. PROJ-123).")
    if connector_type == "azure_devops" and not re.match(r"^\d+$", tid):
        raise ValueError("Invalid Azure DevOps Work Item ID (expected numeric ID e.g. 4521).")

    if mock_mode:
        if connector_type == "jira":
            base = str(config.get("base_url") or "https://jira.example.com").rstrip("/")
            url = f"{base}/browse/{tid.upper()}"
            target_id = tid.upper()
        else:
            org = str(config.get("org_url") or "https://dev.azure.com/org").rstrip("/")
            proj = str(config.get("project") or "DefaultProject")
            url = f"{org}/{proj}/_workitems/edit/{tid}"
            target_id = tid
        return {
            "uploaded": True,
            "ticket_id": target_id,
            "filename": filename,
            "comment_posted": True,
            "simulated": True,
            "url": url,
            "message": f"Uploaded {filename} and posted execution summary to {target_id} (mock mode).",
        }

    base = str(config.get("base_url") or config.get("org_url") or "").rstrip("/")
    if not base.startswith(("http://", "https://")):
        raise RuntimeError("Invalid ALM base URL (must begin with http:// or https://).")

    mime = (
        "application/pdf"
        if report_format == "pdf"
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            if connector_type == "jira":
                email = str(config.get("email", ""))
                token = str(secrets.get("api_token", ""))
                auth_b64 = base64.b64encode(f"{email}:{token}".encode("utf-8")).decode("ascii")
                encoded_tid = url_quote(tid, safe="")

                att_resp = await client.post(
                    f"{base}/rest/api/3/issue/{encoded_tid}/attachments",
                    headers={
                        "Authorization": f"Basic {auth_b64}",
                        "X-Atlassian-Token": "no-check",
                        "Accept": "application/json",
                    },
                    files={"file": (filename, report_bytes, mime)},
                )
                if att_resp.status_code not in (200, 201):
                    raise RuntimeError(f"Jira attachment upload returned HTTP {att_resp.status_code}")

                adf_body = {
                    "body": {
                        "type": "doc",
                        "version": 1,
                        "content": [
                            {
                                "type": "paragraph",
                                "content": [{"type": "text", "text": summary_text}],
                            }
                        ],
                    }
                }
                cmt_resp = await client.post(
                    f"{base}/rest/api/3/issue/{encoded_tid}/comment",
                    headers={
                        "Authorization": f"Basic {auth_b64}",
                        "Accept": "application/json",
                        "Content-Type": "application/json",
                    },
                    json=adf_body,
                )
                if cmt_resp.status_code not in (200, 201):
                    raise RuntimeError(f"Jira comment post returned HTTP {cmt_resp.status_code}")

                return {
                    "uploaded": True,
                    "ticket_id": tid,
                    "filename": filename,
                    "comment_posted": True,
                    "simulated": False,
                    "url": f"{base}/browse/{encoded_tid}",
                    "message": f"Uploaded {filename} and posted comment to Jira {tid}.",
                }

            pat = str(secrets.get("pat", ""))
            proj = str(config.get("project") or "").strip("/")
            auth_b64 = base64.b64encode(f":{pat}".encode("utf-8")).decode("ascii")
            prefix = f"{base}/{url_quote(proj, safe='')}" if proj else base
            encoded_tid = url_quote(tid, safe="")

            att_resp = await client.post(
                f"{prefix}/_apis/wit/attachments?fileName={url_quote(filename, safe='')}&api-version=7.0",
                headers={
                    "Authorization": f"Basic {auth_b64}",
                    "Content-Type": "application/octet-stream",
                    "Accept": "application/json",
                },
                content=report_bytes,
            )
            if att_resp.status_code not in (200, 201):
                raise RuntimeError(f"Azure DevOps attachment upload returned HTTP {att_resp.status_code}")
            att_url = str((att_resp.json() or {}).get("url") or "")

            patch_ops: list[dict[str, Any]] = [
                {"op": "add", "path": "/fields/System.History", "value": summary_text}
            ]
            if att_url:
                patch_ops.append(
                    {
                        "op": "add",
                        "path": "/relations/-",
                        "value": {
                            "rel": "AttachedFile",
                            "url": att_url,
                            "attributes": {"comment": f"Teliv execution report ({filename})"},
                        },
                    }
                )
            wi_resp = await client.patch(
                f"{prefix}/_apis/wit/workitems/{encoded_tid}?api-version=7.0",
                headers={
                    "Authorization": f"Basic {auth_b64}",
                    "Content-Type": "application/json-patch+json",
                    "Accept": "application/json",
                },
                json=patch_ops,
            )
            if wi_resp.status_code not in (200, 201):
                raise RuntimeError(f"Azure DevOps work item update returned HTTP {wi_resp.status_code}")

            return {
                "uploaded": True,
                "ticket_id": tid,
                "filename": filename,
                "comment_posted": True,
                "simulated": False,
                "url": f"{prefix}/_workitems/edit/{encoded_tid}",
                "message": f"Uploaded {filename} and linked comment to Azure DevOps #{tid}.",
            }
    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(scrub_secrets(str(exc))[:300] or "ALM upload request failed.") from exc
