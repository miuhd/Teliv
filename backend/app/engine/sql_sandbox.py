# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import re
from typing import Any


class SqlSandboxError(ValueError):
    """Raised when a user-supplied identifier, filter, or expression violates SQL sandboxing."""


_FORBIDDEN_KEYWORDS = {
    "DROP",
    "ALTER",
    "CREATE",
    "INSERT",
    "UPDATE",
    "DELETE",
    "MERGE",
    "TRUNCATE",
    "REPLACE",
    "ATTACH",
    "DETACH",
    "COPY",
    "EXPORT",
    "IMPORT",
    "PRAGMA",
    "SET",
    "RESET",
    "CALL",
    "EXEC",
    "EXECUTE",
    "LOAD",
    "INSTALL",
    "VACUUM",
    "GRANT",
    "REVOKE",
    "UNION",
    "INTERSECT",
    "EXCEPT",
    "SELECT",
    "FROM",
    "JOIN",
    "WITH",
    "INTO",
    "HAVING",
    "GROUP",
    "ORDER",
    "LIMIT",
    "OFFSET",
    "READ_CSV",
    "READ_CSV_AUTO",
    "READ_PARQUET",
    "READ_JSON",
    "READ_JSON_AUTO",
    "READ_TEXT",
    "READ_BLOB",
    "GLOB",
    "PARQUET_SCAN",
    "SQLITE_SCAN",
    "POSTGRES_SCAN",
    "MYSQL_SCAN",
    "READ_ADBC",
    "HTTP",
    "HTTPS",
    "SYSTEM",
    "SHELL",
    "GETENV",
    "DUCKDB_TABLES",
    "DUCKDB_SETTINGS",
    "CURRENT_SETTING",
    "EXISTS",
}

_SAFE_FUNCTIONS = {
    "UPPER",
    "LOWER",
    "TRIM",
    "LTRIM",
    "RTRIM",
    "LENGTH",
    "ROUND",
    "FLOOR",
    "CEIL",
    "ABS",
    "COALESCE",
    "NULLIF",
    "IFNULL",
    "CONCAT",
    "SUBSTR",
    "SUBSTRING",
    "CAST",
    "TRY_CAST",
    "REGEXP_MATCHES",
    "TO_TIMESTAMP",
    "STRFTIME",
    "TRY_STRPTIME",
    "YEAR",
    "MONTH",
    "DAY",
}

_SQL_EXPRESSION_KEYWORDS = {
    "AND",
    "OR",
    "NOT",
    "IS",
    "NULL",
    "TRUE",
    "FALSE",
    "IN",
    "BETWEEN",
    "LIKE",
    "ILIKE",
    "ESCAPE",
    "CASE",
    "WHEN",
    "THEN",
    "ELSE",
    "END",
    "AS",
}

_ALLOWED_CAST_TYPES = {
    "VARCHAR",
    "TEXT",
    "BIGINT",
    "INTEGER",
    "INT",
    "DOUBLE",
    "FLOAT",
    "DECIMAL",
    "BOOLEAN",
    "DATE",
    "TIMESTAMP",
}


def quote_ident(name: str) -> str:
    """Validate and double-quote a SQL identifier safely."""
    if not isinstance(name, str) or not name.strip():
        raise SqlSandboxError("SQL identifier must be a non-empty string")
    if len(name) > 256:
        raise SqlSandboxError("SQL identifier exceeds maximum length")
    if any(ord(ch) < 32 for ch in name):
        raise SqlSandboxError("SQL identifier contains forbidden control characters")
    escaped = name.replace('"', '""')
    return f'"{escaped}"'


def quote_literal(value: str) -> str:
    """Quote a string literal safely for DuckDB SQL."""
    if "\x00" in value:
        raise SqlSandboxError("String literal contains null byte")
    escaped = value.replace("'", "''")
    return f"'{escaped}'"


def _strip_string_literals_and_check_comments(expr: str) -> tuple[str, list[str]]:
    """Strip single-quoted literals while preserving quoted identifiers and checking syntax."""
    if "\x00" in expr:
        raise SqlSandboxError("SQL expression contains null byte")

    out_chars: list[str] = []
    double_quoted_idents: list[str] = []
    i = 0
    n = len(expr)
    depth = 0
    while i < n:
        ch = expr[i]
        if ch == "'":
            i += 1
            closed = False
            while i < n:
                if expr[i] == "'":
                    if i + 1 < n and expr[i + 1] == "'":
                        i += 2
                        continue
                    closed = True
                    i += 1
                    break
                i += 1
            if not closed:
                raise SqlSandboxError("Unterminated string literal in SQL expression")
            out_chars.append(" ' ' ")
            continue
        if ch == '"':
            i += 1
            ident_buf: list[str] = []
            closed = False
            while i < n:
                if expr[i] == '"':
                    if i + 1 < n and expr[i + 1] == '"':
                        ident_buf.append('"')
                        i += 2
                        continue
                    closed = True
                    i += 1
                    break
                ident_buf.append(expr[i])
                i += 1
            if not closed:
                raise SqlSandboxError("Unterminated quoted identifier in SQL expression")
            double_quoted_idents.append("".join(ident_buf))
            out_chars.append(" ")
            continue
        if ch == "-" and i + 1 < n and expr[i + 1] == "-":
            raise SqlSandboxError("SQL line comments (--) are forbidden")
        if ch == "/" and i + 1 < n and expr[i + 1] == "*":
            raise SqlSandboxError("SQL block comments (/*) are forbidden")
        if ch in (";", "$", "`", "{", "}", "\\"):
            raise SqlSandboxError(f"Forbidden SQL token '{ch}' in expression")
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                raise SqlSandboxError("Unbalanced parentheses in SQL expression")
        out_chars.append(ch)
        i += 1

    if depth != 0:
        raise SqlSandboxError("Unbalanced parentheses in SQL expression")

    return "".join(out_chars), double_quoted_idents


def validate_sql_expression(expr: str, allowed_columns: set[str] | None = None) -> str:
    """Validate a boolean filter or CASE expression against SQL injection."""
    if not isinstance(expr, str) or not expr.strip():
        raise SqlSandboxError("SQL expression must not be empty")
    cleaned = expr.strip()
    skeleton, quoted_idents = _strip_string_literals_and_check_comments(cleaned)

    if allowed_columns is not None:
        for q_ident in quoted_idents:
            if q_ident not in allowed_columns:
                raise SqlSandboxError(f"Unknown or unpermitted column '{q_ident}' in expression")

    # Reject any forbidden SQL keyword or table function anywhere in the unquoted skeleton
    word_matches = list(re.finditer(r"[A-Za-z_][A-Za-z0-9_]*", skeleton))
    for idx, match in enumerate(word_matches):
        token = match.group(0)
        upper_tok = token.upper()
        if upper_tok in _FORBIDDEN_KEYWORDS:
            raise SqlSandboxError(f"Forbidden SQL keyword '{token}' in expression")

        # If followed immediately by '(', verify function name is in safe scalar allowlist
        rest = skeleton[match.end() :].lstrip()
        if rest.startswith("("):
            if upper_tok not in _SAFE_FUNCTIONS and upper_tok not in _SQL_EXPRESSION_KEYWORDS:
                raise SqlSandboxError(f"Function '{token}' is not permitted in sandboxed SQL expressions")
            continue

        # Check allowed cast target type immediately after AS inside CAST(... AS TYPE)
        prev_tok = word_matches[idx - 1].group(0).upper() if idx > 0 else ""
        if prev_tok == "AS" and upper_tok in _ALLOWED_CAST_TYPES:
            continue

        if (
            upper_tok in _SQL_EXPRESSION_KEYWORDS
            or upper_tok in _SAFE_FUNCTIONS
            or (allowed_columns is not None and token in allowed_columns)
        ):
            continue

        if allowed_columns is not None:
            raise SqlSandboxError(f"Unknown or unpermitted identifier '{token}' in SQL expression")

    return cleaned


def coerce_varchar_numeric_comparisons(expr: str, varchar_columns: set[str]) -> str:
    """Wrap bare VARCHAR column numeric comparisons with TRY_CAST(... AS DOUBLE) so CSV text columns never Binder/Conversion fail."""
    if not expr or not varchar_columns:
        return expr

    literals: list[str] = []

    def _mask_lit(m: re.Match[str]) -> str:
        idx = len(literals)
        literals.append(m.group(0))
        return f"\x01LIT_{idx}\x01"

    masked = re.sub(r"'(?:''|[^'])*'", _mask_lit, expr)
    col_variants: dict[str, str] = {}
    for col in varchar_columns:
        col_variants[f'"{col}"'] = col
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", col):
            col_variants[col] = col

    if not col_variants:
        return expr

    escaped_alts = sorted((re.escape(k) for k in col_variants), key=len, reverse=True)
    col_group = "|".join(escaped_alts)

    # 1. col <op> number
    p_left = re.compile(rf"(?<![.\w\"])({col_group})\s*(=|<>|!=|<=|>=|<|>)\s*([+-]?\d+(?:\.\d+)?)\b")
    masked = p_left.sub(
        lambda m: f"TRY_CAST({quote_ident(col_variants[m.group(1)])} AS DOUBLE) {m.group(2)} {m.group(3)}",
        masked,
    )

    # 2. number <op> col
    p_right = re.compile(rf"\b([+-]?\d+(?:\.\d+)?)\s*(=|<>|!=|<=|>=|<|>)\s*({col_group})(?![.\w\"])")
    masked = p_right.sub(
        lambda m: f"{m.group(1)} {m.group(2)} TRY_CAST({quote_ident(col_variants[m.group(3)])} AS DOUBLE)",
        masked,
    )

    # 3. col [NOT] BETWEEN num AND num
    p_bet = re.compile(
        rf"(?<![.\w\"])({col_group})\s+((?:NOT\s+)?BETWEEN)\s+([+-]?\d+(?:\.\d+)?)\s+AND\s+([+-]?\d+(?:\.\d+)?)\b",
        re.IGNORECASE,
    )
    masked = p_bet.sub(
        lambda m: f"TRY_CAST({quote_ident(col_variants[m.group(1)])} AS DOUBLE) {m.group(2)} {m.group(3)} AND {m.group(4)}",
        masked,
    )

    for idx, lit in enumerate(literals):
        masked = masked.replace(f"\x01LIT_{idx}\x01", lit)
    return masked


def build_starts_with_clause(column: str, prefix: str, allowed_columns: set[str] | None = None) -> str:
    """Build a safe STARTS WITH filter predicate with escaped LIKE wildcards."""
    if allowed_columns is not None and column not in allowed_columns:
        raise SqlSandboxError(f"Column '{column}' does not exist in dataset")
    col_sql = quote_ident(column)
    escaped_prefix = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"CAST({col_sql} AS VARCHAR) LIKE {quote_literal(escaped_prefix + '%')} ESCAPE '\\'"


def build_order_by_clause(
    order_by: str | list[dict[str, str]],
    allowed_columns: set[str] | None = None,
) -> str:
    """Parse and sanitize ORDER BY specifications."""
    clauses: list[str] = []
    if isinstance(order_by, str):
        parts = [p.strip() for p in order_by.split(",") if p.strip()]
        if not parts:
            raise SqlSandboxError("Empty ORDER BY clause")
        for part in parts:
            if any(tok in part for tok in (";", "--", "/*", "(", ")")):
                raise SqlSandboxError("Invalid ORDER BY specification")
            tokens = part.rsplit(maxsplit=1)
            if len(tokens) == 2 and tokens[1].upper() in ("ASC", "DESC"):
                col, direction = tokens[0].strip(), tokens[1].upper()
            else:
                col, direction = part, "ASC"
            if col.startswith('"') and col.endswith('"') and len(col) >= 2:
                col = col[1:-1].replace('""', '"')
            if allowed_columns is not None and col not in allowed_columns:
                raise SqlSandboxError(f"ORDER BY column '{col}' does not exist in dataset")
            clauses.append(f"{quote_ident(col)} {direction}")
    elif isinstance(order_by, list):
        for item in order_by:
            col = str(item.get("column", "")).strip()
            direction = str(item.get("direction", "ASC")).strip().upper()
            if direction not in ("ASC", "DESC"):
                raise SqlSandboxError(f"Invalid sort direction '{direction}'")
            if allowed_columns is not None and col not in allowed_columns:
                raise SqlSandboxError(f"ORDER BY column '{col}' does not exist in dataset")
            clauses.append(f"{quote_ident(col)} {direction}")
    else:
        raise SqlSandboxError("Unsupported ORDER BY format")
    return ", ".join(clauses)


def validate_limit(limit: Any) -> int:
    """Validate a positive bounded row limit."""
    if isinstance(limit, bool) or not isinstance(limit, int):
        try:
            limit = int(limit)
        except (TypeError, ValueError) as exc:
            raise SqlSandboxError("LIMIT must be a positive integer") from exc
    if limit < 1 or limit > 10_000_000:
        raise SqlSandboxError("LIMIT must be between 1 and 10,000,000")
    return limit


def compile_transform_expr(
    source_col: str,
    rule: str | None,
    allowed_columns: set[str] | None = None,
) -> str:
    """Compile a column transformation rule into a sandboxed DuckDB SQL expression."""
    ident = quote_ident(source_col)
    if not rule or not str(rule).strip() or str(rule).strip().upper() == "NONE":
        return ident

    raw = str(rule).strip()
    upper = raw.upper()

    if upper == "TRIM":
        return f"TRIM(CAST({ident} AS VARCHAR))"
    if upper == "UPPER":
        return f"UPPER(CAST({ident} AS VARCHAR))"
    if upper == "LOWER":
        return f"LOWER(CAST({ident} AS VARCHAR))"
    if upper.startswith("PREFIX:"):
        prefix_val = raw.split(":", 1)[1]
        return f"CASE WHEN {ident} IS NULL THEN NULL ELSE CONCAT({quote_literal(prefix_val)}, CAST({ident} AS VARCHAR)) END"
    if upper.startswith("SUFFIX:"):
        suffix_val = raw.split(":", 1)[1]
        return f"CASE WHEN {ident} IS NULL THEN NULL ELSE CONCAT(CAST({ident} AS VARCHAR), {quote_literal(suffix_val)}) END"
    if upper.startswith("ROUND:"):
        arg = raw.split(":", 1)[1].strip()
        try:
            digits = int(arg)
        except ValueError as exc:
            raise SqlSandboxError("ROUND precision must be an integer") from exc
        if digits < 0 or digits > 12:
            raise SqlSandboxError("ROUND precision must be between 0 and 12")
        return f"ROUND(TRY_CAST({ident} AS DOUBLE), {digits})"
    if upper.startswith("CAST:"):
        target_type = raw.split(":", 1)[1].strip().upper()
        if target_type not in _ALLOWED_CAST_TYPES:
            raise SqlSandboxError(f"Unsupported CAST target type '{target_type}'")
        return f"TRY_CAST({ident} AS {target_type})"
    if upper.startswith("CASE "):
        safe_case = validate_sql_expression(raw, allowed_columns=allowed_columns)
        return f"({safe_case})"

    raise SqlSandboxError(f"Unsupported or unsafe transform rule '{raw}'")
