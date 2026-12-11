import io

import openpyxl
import pytest

from app.core.mailer import clear_outbox, get_outbox, send_run_notification_email
from app.engine.report_exporter import (
    export_run_csv,
    export_run_excel,
    export_run_pdf,
    format_duration_ms,
)


def test_format_duration_ms_all_tiers() -> None:
    assert format_duration_ms(None) == "-"
    assert format_duration_ms(-100) == "-"
    assert format_duration_ms(float("nan")) == "-"
    assert format_duration_ms(float("inf")) == "-"
    assert format_duration_ms(0) == "0 ms"
    assert format_duration_ms(450) == "450 ms"
    assert format_duration_ms(12450) == "12.45 s"
    assert format_duration_ms(1004820) == "16m 44.8s"
    assert format_duration_ms(3735000) == "1h 02m 15s"


def test_exports_include_human_readable_duration() -> None:
    run_data = {
        "id": "11111111-1111-1111-1111-111111111111",
        "test_case_name": "Duration Smoke Recon",
        "test_type": "RECONCILIATION",
        "status": "PASS",
        "match_accuracy_pct": 100.0,
        "source_dataset": "src.csv",
        "target_dataset": "tgt.csv",
        "duration_ms": 1004820,
        "executed_by_email": "qa@teliv.io",
        "completed_at": "2026-12-11T00:00:00Z",
        "evidence_dir": "",
        "summary_metrics_json": {"source_total_count": 10, "target_total_count": 10, "exact_match_count": 10},
    }

    csv_text = export_run_csv(run_data)
    assert "Duration,16m 44.8s" in csv_text

    xlsx_bytes = export_run_excel(run_data)
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    ws = wb["Summary"]
    summary_values = [cell for row in ws.iter_rows(values_only=True) for cell in row]
    assert "16m 44.8s" in summary_values

    pdf_bytes = export_run_pdf(run_data)
    assert pdf_bytes.startswith(b"%PDF-")


@pytest.mark.asyncio
async def test_mailer_formats_duration_ms_when_supplied() -> None:
    clear_outbox()
    res = await send_run_notification_email(
        recipients=["qa@teliv.io"],
        title="Long ETL Job",
        kind="Test Case",
        status_label="PASS",
        accuracy_pct=100.0,
        summary_rows=[("Duration", format_duration_ms(3735000))],
    )
    assert res["delivered"] is True
    outbox = get_outbox()
    assert len(outbox) == 1
    assert "1h 02m 15s" in outbox[0]["text_preview"]
    clear_outbox()
