// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

export function formatDuration(durationMs?: number | null): string {
  if (
    durationMs === null ||
    durationMs === undefined ||
    typeof durationMs !== "number" ||
    !Number.isFinite(durationMs) ||
    durationMs < 0
  ) {
    return "-";
  }
  const ms = durationMs;
  if (ms < 1000) {
    return `${Math.round(ms)} ms`;
  }
  const secs = ms / 1000;
  if (Number(secs.toFixed(2)) < 60) {
    return `${secs.toFixed(2)} s`;
  }
  const totalTenths = Math.round(ms / 100);
  if (totalTenths < 36000) {
    const mins = Math.floor(totalTenths / 600);
    const remTenths = totalTenths % 600;
    return `${mins}m ${(remTenths / 10).toFixed(1)}s`;
  }
  const totalSecs = Math.round(ms / 1000);
  const hours = Math.floor(totalSecs / 3600);
  const rem = totalSecs % 3600;
  const mins = Math.floor(rem / 60);
  const remSecs = rem % 60;
  return `${hours}h ${String(mins).padStart(2, "0")}m ${String(remSecs).padStart(2, "0")}s`;
}
