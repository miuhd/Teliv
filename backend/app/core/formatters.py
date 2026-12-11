# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import math


def format_duration_ms(duration_ms: int | float | None) -> str:
    """Format an execution duration in milliseconds into human-readable tiers."""
    if duration_ms is None or isinstance(duration_ms, bool):
        return "-"
    ms = float(duration_ms)
    if not math.isfinite(ms) or ms < 0:
        return "-"
    if ms < 1000.0:
        return f"{int(round(ms))} ms"
    secs = ms / 1000.0
    if round(secs, 2) < 60.0:
        return f"{secs:.2f} s"
    total_tenths = int(round(ms / 100.0))
    if total_tenths < 36_000:
        mins, rem_tenths = divmod(total_tenths, 600)
        return f"{mins}m {rem_tenths / 10.0:.1f}s"
    total_secs = int(round(ms / 1000.0))
    hours, rem = divmod(total_secs, 3600)
    mins, rem_secs = divmod(rem, 60)
    return f"{hours}h {mins:02d}m {rem_secs:02d}s"
