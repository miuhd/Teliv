# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import csv
import html
import io
import json
import math
import re
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.core.formatters import format_duration_ms
from app.engine.duckdb_manager import read_parquet_rows_bounded

EXCEL_ROW_CAP = 50000
PDF_SAMPLE_CAP = 20

_DANGEROUS_PREFIXES = ("=", "+", "@", "\t", "\r")
_PLAIN_NEGATIVE_RE = re.compile(r"^-\d+(?:\.\d+)?$")


def sanitize_spreadsheet_cell(value: Any, *, for_excel: bool = False) -> Any:
    """Neutralize CSV/Excel formula injection while preserving valid finite numbers (including negatives)."""
    if value is None:
        return None if for_excel else ""
    if isinstance(value, bool):
        return value if for_excel else ("true" if value else "false")
    if isinstance(value, (int, float)):
        if math.isfinite(float(value)):
            return value if for_excel else str(value)
        return str(value)

    text = str(value)
    if not text:
        return text
    stripped = text.lstrip(" ")
    if stripped.startswith(_DANGEROUS_PREFIXES):
        return f"'{text}"
    if stripped.startswith("-") and not _PLAIN_NEGATIVE_RE.match(stripped.strip()):
        return f"'{text}"
    return text


def sanitize_content_disposition_filename(name: str) -> str:
    """Produce a safe Content-Disposition filename free of path separators, quotes, or CRLF."""
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", (name or "").strip())
    base = re.sub(r"\.{2,}", "_", base)
    base = re.sub(r"_+", "_", base).strip("._-")
    return base[:120] or "teliv_report"


def _load_artifact_safe(evidence_dir: Path | None, artifact: str, limit: int) -> tuple[list[str], list[dict[str, Any]], int]:
    if not evidence_dir:
        return [], [], 0
    try:
        return read_parquet_rows_bounded(evidence_dir, artifact, limit=limit)
    except (FileNotFoundError, ValueError):
        return [], [], 0


def _expand_mismatch_rows(raw_rows: list[dict[str, Any]]) -> tuple[list[str], list[dict[str, Any]]]:
    """Flatten mismatches.parquet into PK-aligned columns with Source -> Target comparison columns."""
    diff_cols: list[str] = []
    seen_cols: set[str] = set()
    parsed: list[tuple[str, str, dict[str, Any]]] = []

    for row in raw_rows:
        pk = str(row.get("primary_key", ""))
        mm_cols_raw = str(row.get("mismatched_columns", "[]"))
        try:
            diffs = json.loads(str(row.get("diffs_json", "{}")))
            if not isinstance(diffs, dict):
                diffs = {}
        except Exception:
            diffs = {}
        for col_name in diffs.keys():
            if col_name not in seen_cols:
                seen_cols.add(col_name)
                diff_cols.append(col_name)
        parsed.append((pk, mm_cols_raw, diffs))

    headers = ["primary_key", "mismatched_columns"]
    for col in diff_cols:
        headers.append(f"{col} (Source)")
        headers.append(f"{col} (Target)")

    flat_rows: list[dict[str, Any]] = []
    for pk, mm_cols_raw, diffs in parsed:
        out: dict[str, Any] = {"primary_key": pk, "mismatched_columns": mm_cols_raw}
        for col in diff_cols:
            pair = diffs.get(col)
            if isinstance(pair, dict):
                out[f"{col} (Source)"] = pair.get("source")
                out[f"{col} (Target)"] = pair.get("target")
            else:
                out[f"{col} (Source)"] = ""
                out[f"{col} (Target)"] = ""
        flat_rows.append(out)
    return headers, flat_rows


def _build_kpi_rows(run_data: dict[str, Any]) -> list[tuple[str, Any]]:
    metrics = dict(run_data.get("summary_metrics_json") or {})
    test_type = str(run_data.get("test_type", "RECONCILIATION"))
    base = [
        ("Test Case", run_data.get("test_case_name", "")),
        ("Test Type", test_type),
        ("Status", run_data.get("status", "")),
        (
            "Match Accuracy %",
            f"{run_data['match_accuracy_pct']:.2f}%"
            if run_data.get("match_accuracy_pct") is not None
            else "N/A",
        ),
        ("Source Dataset", run_data.get("source_dataset", "")),
        ("Target Dataset", run_data.get("target_dataset", "") or "N/A"),
        ("Duration", format_duration_ms(run_data.get("duration_ms"))),
        ("Executed By", run_data.get("executed_by_email", "") or "System"),
        ("Completed At", str(run_data.get("completed_at") or run_data.get("created_at") or "")),
    ]
    if test_type == "DATA_QUALITY":
        base.extend(
            [
                ("Total Dataset Rows", metrics.get("total_rows", 0)),
                ("Total Rules", metrics.get("total_rules", 0)),
                ("Passed Rules", metrics.get("passed_rules", 0)),
                ("Failed Rules", metrics.get("failed_rules", 0)),
            ]
        )
    else:
        base.extend(
            [
                ("Source Total Count", metrics.get("source_total_count", 0)),
                ("Target Total Count", metrics.get("target_total_count", 0)),
                ("Source Unique Keys", metrics.get("source_unique_keys", 0)),
                ("Target Unique Keys", metrics.get("target_unique_keys", 0)),
                ("Source Duplicate Keys", metrics.get("source_duplicate_keys", 0)),
                ("Target Duplicate Keys", metrics.get("target_duplicate_keys", 0)),
                ("Source Orphans", metrics.get("source_orphan_count", 0)),
                ("Target Orphans", metrics.get("target_orphan_count", 0)),
                ("Mismatched Keys", metrics.get("mismatched_key_count", 0)),
                ("Exact Matches", metrics.get("exact_match_count", 0)),
            ]
        )
    if run_data.get("error_message"):
        base.append(("Error Message", run_data["error_message"]))
    return base


def export_run_csv(run_data: dict[str, Any]) -> str:
    """Render an execution report as formula-safe CSV text."""
    buf = io.StringIO()
    writer = csv.writer(buf)

    writer.writerow(["Section", "Metric / Field", "Value"])
    for label, val in _build_kpi_rows(run_data):
        writer.writerow(["Summary", sanitize_spreadsheet_cell(label), sanitize_spreadsheet_cell(val)])
    writer.writerow([])

    evidence_dir = Path(run_data["evidence_dir"]) if run_data.get("evidence_dir") else None
    test_type = str(run_data.get("test_type", "RECONCILIATION"))
    metrics = dict(run_data.get("summary_metrics_json") or {})

    if test_type == "DATA_QUALITY":
        writer.writerow(["Rule Results", "Rule Name", "Rule Type", "Column", "Status", "Violations"])
        for res in metrics.get("results") or []:
            writer.writerow(
                [
                    "DQ Rule",
                    sanitize_spreadsheet_cell(res.get("name", "")),
                    sanitize_spreadsheet_cell(res.get("rule_type", "")),
                    sanitize_spreadsheet_cell(res.get("column", "")),
                    "PASS" if res.get("passed") else "FAIL",
                    sanitize_spreadsheet_cell(res.get("violation_count", 0)),
                ]
            )
        for res in metrics.get("results") or []:
            art = res.get("artifact")
            if art and not res.get("passed"):
                cols, rows, total = _load_artifact_safe(evidence_dir, str(art), EXCEL_ROW_CAP)
                if rows:
                    writer.writerow([])
                    writer.writerow([f"Violations: {sanitize_spreadsheet_cell(res.get('name', art))}", f"Total: {total}"])
                    writer.writerow([sanitize_spreadsheet_cell(c) for c in cols])
                    for r in rows:
                        writer.writerow([sanitize_spreadsheet_cell(r.get(c)) for c in cols])
        return buf.getvalue()

    # Reconciliation evidence sections
    mm_cols, mm_raw, mm_total = _load_artifact_safe(evidence_dir, "mismatches", EXCEL_ROW_CAP)
    if mm_raw:
        headers, flat = _expand_mismatch_rows(mm_raw)
        writer.writerow(["Cell Mismatches", f"Showing {len(flat)} of {mm_total}"])
        writer.writerow([sanitize_spreadsheet_cell(h) for h in headers])
        for row in flat:
            writer.writerow([sanitize_spreadsheet_cell(row.get(h)) for h in headers])
        writer.writerow([])

    for art, title in [
        ("source_orphans", "Source Orphans"),
        ("target_orphans", "Target Orphans"),
        ("source_duplicates", "Source Duplicates"),
        ("target_duplicates", "Target Duplicates"),
        ("matched_sample", "Matched Sample"),
    ]:
        cols, rows, total = _load_artifact_safe(evidence_dir, art, EXCEL_ROW_CAP if art != "matched_sample" else 10)
        if rows:
            writer.writerow([title, f"Showing {len(rows)} of {total}"])
            writer.writerow([sanitize_spreadsheet_cell(c) for c in cols])
            for r in rows:
                writer.writerow([sanitize_spreadsheet_cell(r.get(c)) for c in cols])
            writer.writerow([])

    return buf.getvalue()


_HDR_FILL = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
_HDR_FONT = Font(color="F8FAFC", bold=True, size=10)
_SUB_FILL = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")


def _write_table_sheet(
    wb: openpyxl.Workbook,
    title: str,
    headers: list[str],
    rows: list[list[Any]],
    truncated_note: str | None = None,
) -> None:
    ws = wb.create_sheet(title=title[:31])
    ws.freeze_panes = "A2"
    ws.append([sanitize_spreadsheet_cell(h, for_excel=True) for h in headers])
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = _HDR_FILL
        cell.font = _HDR_FONT
        cell.alignment = Alignment(vertical="center")

    if rows:
        for row in rows:
            ws.append([sanitize_spreadsheet_cell(v, for_excel=True) for v in row])
    else:
        ws.append(["No records found for this section."])

    if truncated_note:
        ws.append([])
        ws.append([sanitize_spreadsheet_cell(truncated_note, for_excel=True)])

    for idx in range(1, len(headers) + 1):
        letter_col = get_column_letter(idx)
        sample_vals = [str(ws.cell(row=r, column=idx).value or "") for r in range(1, min(ws.max_row, 50) + 1)]
        width = min(48, max(14, max((len(v) for v in sample_vals), default=14) + 4))
        ws.column_dimensions[letter_col].width = width


def export_run_excel(run_data: dict[str, Any]) -> bytes:
    """Render a multi-sheet styled Excel workbook capped safely at 50k rows per evidence sheet."""
    wb = openpyxl.Workbook()
    summary_ws = wb.active
    summary_ws.title = "Summary"
    summary_ws.freeze_panes = "A2"
    summary_ws.append(["Field", "Value"])
    for idx in (1, 2):
        c = summary_ws.cell(row=1, column=idx)
        c.fill = _HDR_FILL
        c.font = _HDR_FONT

    for label, val in _build_kpi_rows(run_data):
        summary_ws.append([sanitize_spreadsheet_cell(label, for_excel=True), sanitize_spreadsheet_cell(val, for_excel=True)])
    summary_ws.column_dimensions["A"].width = 28
    summary_ws.column_dimensions["B"].width = 64

    evidence_dir = Path(run_data["evidence_dir"]) if run_data.get("evidence_dir") else None
    test_type = str(run_data.get("test_type", "RECONCILIATION"))
    metrics = dict(run_data.get("summary_metrics_json") or {})

    if test_type == "DATA_QUALITY":
        dq_headers = ["Rule ID", "Rule Name", "Type", "Column", "Status", "Total Rows", "Violations", "Artifact"]
        dq_rows = [
            [
                r.get("id", ""),
                r.get("name", ""),
                r.get("rule_type", ""),
                r.get("column", "") or "(Table)",
                "PASS" if r.get("passed") else "FAIL",
                r.get("total_rows", 0),
                r.get("violation_count", 0),
                r.get("artifact", ""),
            ]
            for r in (metrics.get("results") or [])
        ]
        _write_table_sheet(wb, "DQ Results", dq_headers, dq_rows)

        for r in metrics.get("results") or []:
            art = r.get("artifact")
            if art and not r.get("passed"):
                cols, rows, total = _load_artifact_safe(evidence_dir, str(art), EXCEL_ROW_CAP)
                note = f"Truncated to {EXCEL_ROW_CAP} of {total} total rows." if total > EXCEL_ROW_CAP else None
                sheet_name = f"Fail_{str(r.get('id', 'rule'))[:24]}"
                _write_table_sheet(wb, sheet_name, cols or ["info"], [[row.get(c) for c in cols] for row in rows], note)
    else:
        _, mm_raw, mm_total = _load_artifact_safe(evidence_dir, "mismatches", EXCEL_ROW_CAP)
        if mm_raw:
            mm_headers, mm_flat = _expand_mismatch_rows(mm_raw)
            mm_rows = [[r.get(h) for h in mm_headers] for r in mm_flat]
        else:
            mm_headers, mm_rows = ["primary_key", "mismatched_columns"], []
        mm_note = f"Truncated to {EXCEL_ROW_CAP} of {mm_total} rows." if mm_total > EXCEL_ROW_CAP else None
        _write_table_sheet(wb, "Cell Mismatches", mm_headers, mm_rows, mm_note)

        for art, sheet_title, cap in [
            ("source_orphans", "Source Orphans", EXCEL_ROW_CAP),
            ("target_orphans", "Target Orphans", EXCEL_ROW_CAP),
            ("source_duplicates", "Source Duplicates", EXCEL_ROW_CAP),
            ("target_duplicates", "Target Duplicates", EXCEL_ROW_CAP),
            ("matched_sample", "Matched Sample", 10),
        ]:
            cols, rows, total = _load_artifact_safe(evidence_dir, art, cap)
            note = f"Truncated to {cap} of {total} rows." if total > cap and cap == EXCEL_ROW_CAP else None
            _write_table_sheet(
                wb,
                sheet_title,
                cols or ["primary_key"],
                [[r.get(c) for c in cols] for r in rows] if cols else [],
                note,
            )

        null_summary = metrics.get("null_summary") or {}
        validations = dict(run_data.get("validations_json") or {})
        if validations.get("null", True) or null_summary:
            null_rows = [
                [col, stats.get("source_nulls", 0), stats.get("target_nulls", 0), stats.get("diff", 0)]
                for col, stats in null_summary.items()
            ]
            _write_table_sheet(wb, "Null Summary", ["Column", "Source Nulls", "Target Nulls", "Difference"], null_rows)

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def export_run_pdf(run_data: dict[str, Any]) -> bytes:
    """Generate an executive QA sign-off PDF report via ReportLab."""
    out = io.BytesIO()
    doc = SimpleDocTemplate(
        out,
        pagesize=letter,
        rightMargin=0.55 * inch,
        leftMargin=0.55 * inch,
        topMargin=0.55 * inch,
        bottomMargin=0.55 * inch,
        title=sanitize_content_disposition_filename(str(run_data.get("test_case_name", "Teliv Report"))),
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("TelivTitle", parent=styles["Heading1"], fontSize=16, textColor=colors.HexColor("#0F172A"), spaceAfter=6)
    subtitle_style = ParagraphStyle("TelivSub", parent=styles["Normal"], fontSize=9, textColor=colors.HexColor("#475569"), spaceAfter=10)
    section_style = ParagraphStyle("TelivSec", parent=styles["Heading2"], fontSize=11, textColor=colors.HexColor("#1E3A8A"), spaceBefore=10, spaceAfter=6)
    cell_style = ParagraphStyle("TelivCell", parent=styles["Normal"], fontSize=8, leading=10)

    story: list[Any] = [
        Paragraph("TELIV — Enterprise Data Verification & QA Sign-Off", title_style),
        Paragraph(
            f"Run ID: {html.escape(str(run_data.get('id', '')))} | Test Case: {html.escape(str(run_data.get('test_case_name', '')))}",
            subtitle_style,
        ),
    ]

    status_str = str(run_data.get("status", ""))
    acc = run_data.get("match_accuracy_pct")
    acc_txt = f"{acc:.2f}%" if acc is not None else "N/A"
    banner_color = (
        colors.HexColor("#065F46")
        if status_str == "PASS"
        else colors.HexColor("#9F1239")
    )
    banner = Table([[f"STATUS: {status_str}   |   ACCURACY: {acc_txt}"]], colWidths=[7.3 * inch])
    banner.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), banner_color),
                ("TEXTCOLOR", (0, 0), (-1, -1), colors.white),
                ("FONTNAME", (0, 0), (-1, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 10),
                ("PADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.extend([banner, Spacer(1, 10)])

    story.append(Paragraph("Execution Summary & KPIs", section_style))
    kpi_rows = [[Paragraph("<b>Metric</b>", cell_style), Paragraph("<b>Value</b>", cell_style)]]
    for label, val in _build_kpi_rows(run_data):
        kpi_rows.append(
            [Paragraph(html.escape(str(label)), cell_style), Paragraph(html.escape(str(val)), cell_style)]
        )
    kpi_tbl = Table(kpi_rows, colWidths=[2.3 * inch, 5.0 * inch], repeatRows=1)
    kpi_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E2E8F0")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("PADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(kpi_tbl)

    metrics = dict(run_data.get("summary_metrics_json") or {})
    test_type = str(run_data.get("test_type", "RECONCILIATION"))
    evidence_dir = Path(run_data["evidence_dir"]) if run_data.get("evidence_dir") else None

    if test_type == "DATA_QUALITY":
        story.append(Paragraph("Data Quality Rule Breakdown", section_style))
        dq_rows = [["Rule Name", "Type", "Column", "Status", "Violations"]]
        for r in metrics.get("results") or []:
            dq_rows.append(
                [
                    Paragraph(html.escape(str(r.get("name", ""))), cell_style),
                    str(r.get("rule_type", "")),
                    str(r.get("column", "") or "(Table)"),
                    "PASS" if r.get("passed") else "FAIL",
                    str(r.get("violation_count", 0)),
                ]
            )
        tbl = Table(dq_rows, colWidths=[2.2 * inch, 1.5 * inch, 1.4 * inch, 0.9 * inch, 1.3 * inch], repeatRows=1)
        tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E2E8F0")),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("PADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(tbl)
    else:
        col_mm = metrics.get("column_mismatch_counts") or {}
        if col_mm:
            story.append(Paragraph("Column-Level Mismatch Breakdown", section_style))
            cm_rows = [["Column", "Mismatched Records"]] + [[str(k), str(v)] for k, v in col_mm.items()]
            cm_tbl = Table(cm_rows, colWidths=[4.5 * inch, 2.8 * inch], repeatRows=1)
            cm_tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E2E8F0")),
                        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                        ("FONTSIZE", (0, 0), (-1, -1), 8),
                        ("PADDING", (0, 0), (-1, -1), 4),
                    ]
                )
            )
            story.append(cm_tbl)

        null_summary = metrics.get("null_summary") or {}
        if null_summary:
            story.append(Paragraph("Null Count Breakdown (Source vs Target)", section_style))
            ns_rows = [["Column", "Source Nulls", "Target Nulls", "Diff"]] + [
                [str(k), str(v.get("source_nulls", 0)), str(v.get("target_nulls", 0)), str(v.get("diff", 0))]
                for k, v in null_summary.items()
            ]
            ns_tbl = Table(ns_rows, colWidths=[3.1 * inch, 1.4 * inch, 1.4 * inch, 1.4 * inch], repeatRows=1)
            ns_tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E2E8F0")),
                        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                        ("FONTSIZE", (0, 0), (-1, -1), 8),
                        ("PADDING", (0, 0), (-1, -1), 4),
                    ]
                )
            )
            story.append(ns_tbl)

        _, mm_raw, mm_total = _load_artifact_safe(evidence_dir, "mismatches", PDF_SAMPLE_CAP)
        if mm_raw:
            story.append(Paragraph(f"Top Cell Discrepancy Samples (Showing {len(mm_raw)} of {mm_total})", section_style))
            sample_rows = [[Paragraph("<b>Primary Key</b>", cell_style), Paragraph("<b>Mismatched Columns</b>", cell_style), Paragraph("<b>Source vs Target Diffs</b>", cell_style)]]
            for r in mm_raw:
                sample_rows.append(
                    [
                        Paragraph(html.escape(str(r.get("primary_key", ""))[:120]), cell_style),
                        Paragraph(html.escape(str(r.get("mismatched_columns", ""))[:120]), cell_style),
                        Paragraph(html.escape(str(r.get("diffs_json", ""))[:220]), cell_style),
                    ]
                )
            s_tbl = Table(sample_rows, colWidths=[1.8 * inch, 1.8 * inch, 3.7 * inch], repeatRows=1)
            s_tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E2E8F0")),
                        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("PADDING", (0, 0), (-1, -1), 4),
                    ]
                )
            )
            story.append(s_tbl)

    doc.build(story)
    return out.getvalue()
