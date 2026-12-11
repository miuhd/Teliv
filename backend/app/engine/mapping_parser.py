# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import csv
import io
import re
from typing import Any

import openpyxl

_MAX_MAPPING_BYTES = 10 * 1024 * 1024  # 10 MB

_HEADER_ALIASES: dict[str, set[str]] = {
    "source_col": {"source_column", "src_col", "source_col", "src_column", "source", "src"},
    "target_col": {"target_column", "tgt_col", "target_col", "tgt_column", "target", "tgt"},
    "is_pk": {"is_primary_key", "primary_key", "pk", "is_pk", "key"},
    "transform_rule": {"transform_rule", "rule", "transformation", "transform", "expression"},
    "tolerance": {"tolerance", "numeric_tolerance", "tol"},
    "trim_whitespace": {"trim_whitespace", "trim", "trim_ws"},
    "case_insensitive": {"case_insensitive", "ignore_case", "case_fold"},
    "empty_as_null": {"empty_as_null", "blank_as_null"},
}

_TRUTHY = {"true", "yes", "y", "1", "pk", "x"}


class MappingParserError(ValueError):
    """Raised when an uploaded STM mapping file is invalid or unreadable."""


def _normalize_header(raw: Any) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", str(raw or "").strip().lower()).strip("_")
    return cleaned


def _parse_bool(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    return str(raw or "").strip().lower() in _TRUTHY


def _read_csv_rows(content: bytes) -> list[list[Any]]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise MappingParserError("CSV file must be valid UTF-8") from exc
    reader = csv.reader(io.StringIO(text))
    return [list(row) for row in reader]


def _read_xlsx_rows(content: bytes) -> list[list[Any]]:
    try:
        wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:
        raise MappingParserError("Invalid or corrupted .xlsx workbook") from exc
    try:
        if not wb.sheetnames:
            raise MappingParserError("Excel workbook contains no sheets")
        ws = wb[wb.sheetnames[0]]
        return [list(row) for row in ws.iter_rows(values_only=True)]
    finally:
        wb.close()


def parse_mapping_document(filename: str, content: bytes) -> dict[str, Any]:
    """Parse a .csv or .xlsx Source-to-Target Mapping document into Wizard mapping JSON."""
    if not content:
        raise MappingParserError("Mapping document is empty")
    if len(content) > _MAX_MAPPING_BYTES:
        raise MappingParserError("Mapping document exceeds 10 MB limit")

    lower_name = (filename or "").strip().lower()
    if lower_name.endswith(".csv"):
        raw_rows = _read_csv_rows(content)
    elif lower_name.endswith(".xlsx"):
        raw_rows = _read_xlsx_rows(content)
    else:
        raise MappingParserError("Only .csv and .xlsx mapping documents are supported")

    # Find first non-empty header row
    header_idx = None
    for idx, row in enumerate(raw_rows):
        if any(str(cell or "").strip() for cell in row):
            header_idx = idx
            break
    if header_idx is None:
        raise MappingParserError("Mapping document has no header row")

    headers = [_normalize_header(c) for c in raw_rows[header_idx]]
    col_indices: dict[str, int] = {}
    for canonical, aliases in _HEADER_ALIASES.items():
        for idx, hdr in enumerate(headers):
            if hdr in aliases and canonical not in col_indices:
                col_indices[canonical] = idx
                break

    if "source_col" not in col_indices:
        raise MappingParserError(
            "Missing required header: expected 'source_column' (or alias such as 'src_col' / 'source')"
        )

    column_mappings: list[dict[str, Any]] = []
    primary_keys: list[str] = []
    warnings: list[str] = []
    seen_sources: set[str] = set()

    for row_offset, row in enumerate(raw_rows[header_idx + 1 :], start=header_idx + 2):
        if not any(str(cell or "").strip() for cell in row):
            continue

        def _val(key: str) -> str:
            idx = col_indices.get(key)
            if idx is None or idx >= len(row) or row[idx] is None:
                return ""
            return str(row[idx]).strip()

        src_col = _val("source_col")
        if not src_col:
            warnings.append(f"Row {row_offset}: skipped row with blank source column")
            continue

        if src_col in seen_sources:
            warnings.append(f"Row {row_offset}: duplicate source column '{src_col}' included")
        seen_sources.add(src_col)

        tgt_col = _val("target_col")
        if not tgt_col:
            tgt_col = src_col
            warnings.append(f"Row {row_offset}: target column missing for '{src_col}', defaulted to '{src_col}'")

        tol_raw = _val("tolerance")
        tolerance: float | None = None
        if tol_raw:
            try:
                tolerance = float(tol_raw)
                if tolerance < 0:
                    warnings.append(f"Row {row_offset}: negative tolerance '{tol_raw}' ignored")
                    tolerance = None
            except ValueError:
                warnings.append(f"Row {row_offset}: invalid numeric tolerance '{tol_raw}' ignored")
                tolerance = None

        transform_rule = _val("transform_rule")
        is_pk = _parse_bool(_val("is_pk"))
        if is_pk and src_col not in primary_keys:
            primary_keys.append(src_col)

        entry: dict[str, Any] = {
            "source_col": src_col,
            "target_col": tgt_col,
            "transform_rule": transform_rule or None,
            "tolerance": tolerance,
        }
        if _parse_bool(_val("trim_whitespace")):
            entry["trim_whitespace"] = True
        if _parse_bool(_val("case_insensitive")):
            entry["case_insensitive"] = True
        if _parse_bool(_val("empty_as_null")):
            entry["empty_as_null"] = True

        column_mappings.append(entry)

    if not column_mappings:
        raise MappingParserError("Mapping document contained headers but no valid mapping rows")

    return {
        "column_mappings": column_mappings,
        "primary_keys": primary_keys,
        "warnings": warnings,
    }


def generate_mapping_template(fmt: str = "csv") -> tuple[bytes, str, str]:
    """Generate a downloadable CSV or XLSX Source-to-Target Mapping sample template."""
    headers = [
        "source_column",
        "target_column",
        "is_primary_key",
        "transform_rule",
        "tolerance",
        "trim_whitespace",
        "case_insensitive",
    ]
    sample_rows = [
        ["order_id", "ORDER_ID", "true", "TRIM", "", "true", "false"],
        ["customer_code", "CUSTOMER_CODE", "false", "UPPER", "", "true", "true"],
        ["posted_amount", "POSTED_AMOUNT", "false", "ROUND:2", "0.01", "false", "false"],
    ]

    normalized = fmt.strip().lower()
    if normalized == "xlsx":
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "MappingTemplate"
        ws.append(headers)
        for row in sample_rows:
            ws.append(row)
        buf = io.BytesIO()
        wb.save(buf)
        return (
            buf.getvalue(),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "teliv_mapping_template.xlsx",
        )

    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(headers)
    writer.writerows(sample_rows)
    return out.getvalue().encode("utf-8"), "text/csv", "teliv_mapping_template.csv"
