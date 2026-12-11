"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Ban,
  CheckCircle2,
  Clock,
  Download,
  FileSpreadsheet,
  FileText,
  Loader2,
  Send,
  ShieldCheck,
  Sparkles,
  User as UserIcon,
  XCircle,
} from "lucide-react";
import { AppShell } from "@/components/layout/AppShell";
import { AlmUploadModal } from "@/components/reports/AlmUploadModal";
import { DqReportView } from "@/components/reports/DqReportView";
import { EvidenceDrawer } from "@/components/reports/EvidenceDrawer";
import { ReconChartsGrid } from "@/components/reports/ReconChartsGrid";
import { useAuth } from "@/contexts/AuthContext";
import {
  apiRequest,
  downloadAuthenticatedFile,
  TestRunDetailItem,
} from "@/lib/api";
import { formatDuration } from "@/lib/format";

export default function RunReportDetailPage() {
  const params = useParams<{ runId: string }>();
  const runId = params?.runId || "";
  const { user } = useAuth();

  const [run, setRun] = useState<TestRunDetailItem | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [exportingFmt, setExportingFmt] = useState<string | null>(null);
  const [exportErr, setExportErr] = useState("");

  const [drawerState, setDrawerState] = useState<{
    artifact: string | null;
    title: string;
    columnFilter: string | null;
  }>({ artifact: null, title: "", columnFilter: null });

  const [almOpen, setAlmOpen] = useState(false);

  useEffect(() => {
    if (!user || !runId) return;
    let cancelled = false;
    apiRequest<TestRunDetailItem>(`/api/v1/runs/${runId}`)
      .then((res) => {
        if (!cancelled) {
          setRun(res);
          setError("");
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to load report details");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [user, runId]);

  async function handleExport(fmt: "csv" | "xlsx" | "pdf") {
    if (!run) return;
    setExportingFmt(fmt);
    setExportErr("");
    try {
      await downloadAuthenticatedFile(
        `/api/v1/runs/${run.id}/export?format=${fmt}`,
        `teliv_report_${run.id.slice(0, 8)}.${fmt}`
      );
    } catch (err) {
      setExportErr(err instanceof Error ? err.message : `Failed to export ${fmt.toUpperCase()}`);
    } finally {
      setExportingFmt(null);
    }
  }

  function openDrawer(artifact: string, title: string, columnFilter?: string) {
    setDrawerState({
      artifact,
      title,
      columnFilter: columnFilter || null,
    });
  }

  const isDQ = run?.test_type === "DATA_QUALITY";
  const metrics = run?.summary_metrics_json || {};
  const accStr =
    run?.match_accuracy_pct !== null && run?.match_accuracy_pct !== undefined
      ? `${run.match_accuracy_pct.toFixed(2)}%`
      : "N/A";

  const totalDiscrepancies = isDQ
    ? Number(metrics.failed_rules || 0)
    : Number(metrics.source_duplicate_keys || 0) +
      Number(metrics.target_duplicate_keys || 0) +
      Number(metrics.source_orphan_count || 0) +
      Number(metrics.target_orphan_count || 0) +
      Number(metrics.mismatched_key_count || 0);

  return (
    <AppShell
      title={run?.test_case_name || "Execution Report"}
      subtitle={
        run
          ? `${isDQ ? "Data Quality" : "Reconciliation"} Analytics · Run ${run.id.slice(0, 8)}`
          : "Loading execution report..."
      }
      actions={
        <div className="flex flex-wrap items-center gap-2">
          <Link
            href="/runs"
            className="inline-flex items-center gap-1.5 rounded-xl border border-white/15 bg-slate-950/70 px-3 py-2 text-xs font-semibold text-slate-200 transition hover:bg-white/10"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Run History
          </Link>

          {run && (
            <>
              <button
                type="button"
                disabled={exportingFmt !== null}
                onClick={() => handleExport("csv")}
                className="inline-flex items-center gap-1.5 rounded-xl border border-white/15 bg-slate-950/75 px-3 py-2 text-xs font-semibold text-slate-200 transition hover:bg-white/10 disabled:opacity-50"
              >
                {exportingFmt === "csv" ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Download className="h-3.5 w-3.5 text-blue-300" />
                )}
                Download CSV
              </button>

              <button
                type="button"
                disabled={exportingFmt !== null}
                onClick={() => handleExport("xlsx")}
                className="inline-flex items-center gap-1.5 rounded-xl border border-white/15 bg-slate-950/75 px-3 py-2 text-xs font-semibold text-slate-200 transition hover:bg-white/10 disabled:opacity-50"
              >
                {exportingFmt === "xlsx" ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <FileSpreadsheet className="h-3.5 w-3.5 text-emerald-300" />
                )}
                Download Excel
              </button>

              <button
                type="button"
                disabled={exportingFmt !== null}
                onClick={() => handleExport("pdf")}
                className="inline-flex items-center gap-1.5 rounded-xl border border-white/15 bg-slate-950/75 px-3 py-2 text-xs font-semibold text-slate-200 transition hover:bg-white/10 disabled:opacity-50"
              >
                {exportingFmt === "pdf" ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <FileText className="h-3.5 w-3.5 text-rose-300" />
                )}
                Download PDF
              </button>

              <button
                type="button"
                onClick={() => setAlmOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-3.5 py-2 text-xs font-semibold text-white shadow-lg shadow-blue-900/30 transition hover:opacity-95"
              >
                <Send className="h-3.5 w-3.5" />
                Upload to Jira / Azure DevOps
              </button>
            </>
          )}
        </div>
      }
    >
      {exportErr && (
        <div className="rounded-2xl border border-rose-500/40 bg-rose-500/15 px-4 py-3 text-sm text-rose-200">
          {exportErr}
        </div>
      )}

      {loading ? (
        <div className="glass-surface flex h-64 items-center justify-center gap-2.5 text-sm text-slate-300">
          <Loader2 className="h-5 w-5 animate-spin text-blue-400" />
          Loading report telemetry &amp; Parquet artifacts...
        </div>
      ) : error || !run ? (
        <div className="rounded-2xl border border-rose-500/40 bg-rose-500/15 p-5 text-sm text-rose-200">
          {error || "Execution report not found."}
        </div>
      ) : (
        <div className="space-y-6">
          {/* 1. Header & Status Banner */}
          <section className="glass-surface p-6">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="space-y-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={`rounded-lg border px-2.5 py-0.5 font-mono text-[11px] font-semibold ${
                      isDQ
                        ? "border-violet-400/35 bg-violet-500/15 text-violet-200"
                        : "border-blue-400/35 bg-blue-500/15 text-blue-200"
                    }`}
                  >
                    {run.test_type}
                  </span>
                  <span className="inline-flex items-center gap-1.5 rounded-lg border border-white/15 bg-slate-950/70 px-2.5 py-0.5 font-mono text-[11px] text-slate-200">
                    {run.source_dataset || "Source Dataset"}
                  </span>
                  {!isDQ && (
                    <>
                      <ArrowRight className="h-3.5 w-3.5 text-slate-400" />
                      <span className="inline-flex items-center gap-1.5 rounded-lg border border-white/15 bg-slate-950/70 px-2.5 py-0.5 font-mono text-[11px] text-slate-200">
                        {run.target_dataset || "Target Dataset"}
                      </span>
                    </>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-4 text-xs text-slate-400">
                  <span className="inline-flex items-center gap-1.5">
                    <Clock className="h-3.5 w-3.5 text-blue-400" />
                    Duration: <strong className="font-mono text-slate-200">{formatDuration(run.duration_ms)}</strong>
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <UserIcon className="h-3.5 w-3.5 text-violet-400" />
                    Executed By: <strong className="text-slate-200">{run.executed_by_email || "System"}</strong>
                  </span>
                  <span className="font-mono">
                    {new Date(run.completed_at || run.created_at).toLocaleString()}
                  </span>
                </div>
              </div>

              {/* Prominent Glowing Status & Accuracy Badge */}
              {run.status === "PASS" ? (
                <div className="inline-flex items-center gap-2.5 rounded-2xl border border-emerald-400/45 bg-emerald-500/15 px-4 py-2.5 text-sm font-semibold text-emerald-200 shadow-lg shadow-emerald-950/40">
                  <CheckCircle2 className="h-5 w-5 text-emerald-300" />
                  <span>PASS — {accStr} Match Accuracy</span>
                </div>
              ) : run.status === "FAIL" ? (
                <div className="inline-flex items-center gap-2.5 rounded-2xl border border-rose-400/45 bg-rose-500/15 px-4 py-2.5 text-sm font-semibold text-rose-200 shadow-lg shadow-rose-950/40">
                  <XCircle className="h-5 w-5 text-rose-300" />
                  <span>FAIL — {accStr} Accuracy (Discrepancies Found)</span>
                </div>
              ) : run.status === "CANCELLED" ? (
                <div className="inline-flex items-center gap-2.5 rounded-2xl border border-slate-400/40 bg-slate-500/20 px-4 py-2.5 text-sm font-semibold text-slate-200">
                  <Ban className="h-5 w-5 text-amber-300" />
                  <span>CANCELLED — Execution Stopped by User</span>
                </div>
              ) : run.status === "ERROR" ? (
                <div className="inline-flex items-center gap-2.5 rounded-2xl border border-amber-400/45 bg-rose-500/20 px-4 py-2.5 text-sm font-semibold text-amber-200">
                  <AlertTriangle className="h-5 w-5 text-amber-300" />
                  <span>ERROR — Execution Interrupted</span>
                </div>
              ) : (
                <div className="inline-flex items-center gap-2.5 rounded-2xl border border-blue-400/45 bg-blue-500/15 px-4 py-2.5 text-sm font-semibold text-blue-200">
                  <Loader2 className="h-5 w-5 animate-spin text-blue-300" />
                  <span>
                    {run.status} ({run.progress_pct}%)
                  </span>
                </div>
              )}
            </div>

            {run.status === "ERROR" && run.error_message && (
              <div className="mt-4 rounded-xl border border-rose-500/40 bg-rose-500/10 p-3.5 font-mono text-xs text-rose-200">
                <strong className="mr-2 font-sans text-rose-300">Sanitized Engine Error:</strong>
                {run.error_message}
              </div>
            )}
          </section>

          {/* 2. Summary KPI Cards Row */}
          {isDQ ? (
            <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <div className="glass-surface p-5">
                <div className="text-xs font-medium text-slate-400">Total Dataset Rows</div>
                <div className="mt-2 font-mono text-2xl font-bold text-white">
                  {Number(metrics.total_rows || 0).toLocaleString()}
                </div>
              </div>
              <div className="glass-surface p-5">
                <div className="text-xs font-medium text-slate-400">Total DQ Rules</div>
                <div className="mt-2 font-mono text-2xl font-bold text-white">
                  {Number(metrics.total_rules || 0)}
                </div>
              </div>
              <div className="glass-surface p-5">
                <div className="flex items-center justify-between text-xs font-medium text-slate-400">
                  <span>Passed Rules</span>
                  <ShieldCheck className="h-4 w-4 text-emerald-400" />
                </div>
                <div className="mt-2 font-mono text-2xl font-bold text-emerald-300">
                  {Number(metrics.passed_rules || 0)}
                </div>
              </div>
              <div className="glass-surface p-5">
                <div className="flex items-center justify-between text-xs font-medium text-slate-400">
                  <span>Failed Rules</span>
                  <Sparkles className="h-4 w-4 text-rose-400" />
                </div>
                <div className="mt-2 font-mono text-2xl font-bold text-rose-300">
                  {Number(metrics.failed_rules || 0)}
                </div>
              </div>
            </section>
          ) : (
            <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <div className="glass-surface p-5">
                <div className="text-xs font-medium text-slate-400">Total Records (Src vs Tgt)</div>
                <div className="mt-2 font-mono text-xl font-bold text-white">
                  {Number(metrics.source_total_count || 0).toLocaleString()}{" "}
                  <span className="text-slate-500">/</span>{" "}
                  {Number(metrics.target_total_count || 0).toLocaleString()}
                </div>
                <div className="mt-1 font-mono text-[11px] text-slate-400">
                  Diff: {Number(metrics.count_diff || 0)}
                </div>
              </div>

              <div className="glass-surface p-5">
                <div className="text-xs font-medium text-slate-400">Unique Key Count (Src vs Tgt)</div>
                <div className="mt-2 font-mono text-xl font-bold text-white">
                  {Number(metrics.source_unique_keys || 0).toLocaleString()}{" "}
                  <span className="text-slate-500">/</span>{" "}
                  {Number(metrics.target_unique_keys || 0).toLocaleString()}
                </div>
                <div className="mt-1 font-mono text-[11px] text-slate-400">
                  Common Keys: {Number(metrics.common_unique_keys || 0).toLocaleString()}
                </div>
              </div>

              <button
                type="button"
                onClick={() => openDrawer("matched_sample", "Matched Records Sample")}
                className="glass-surface text-left p-5 transition hover:border-emerald-400/40"
              >
                <div className="flex items-center justify-between text-xs font-medium text-slate-400">
                  <span>Exact Matches</span>
                  <ShieldCheck className="h-4 w-4 text-emerald-400" />
                </div>
                <div className="mt-2 font-mono text-2xl font-bold text-emerald-300">
                  {Number(metrics.exact_match_count || 0).toLocaleString()}
                </div>
                <div className="mt-1 text-[11px] text-emerald-300/80">Click to preview 10 matched rows</div>
              </button>

              <button
                type="button"
                onClick={() => openDrawer("mismatches", "Cell-to-Cell Mismatches")}
                className="glass-surface text-left p-5 transition hover:border-rose-400/40"
              >
                <div className="flex items-center justify-between text-xs font-medium text-slate-400">
                  <span>Total Discrepancies</span>
                  <XCircle className="h-4 w-4 text-rose-400" />
                </div>
                <div className="mt-2 font-mono text-2xl font-bold text-rose-300">
                  {totalDiscrepancies.toLocaleString()}
                </div>
                <div className="mt-1 font-mono text-[11px] text-slate-400">
                  Dups:{" "}
                  {Number(metrics.source_duplicate_keys || 0) +
                    Number(metrics.target_duplicate_keys || 0)}{" "}
                  · Orphans:{" "}
                  {Number(metrics.source_orphan_count || 0) +
                    Number(metrics.target_orphan_count || 0)}{" "}
                  · Diffs: {Number(metrics.mismatched_key_count || 0)}
                </div>
              </button>
            </section>
          )}

          {/* 3. Interactive Clickable Charts & Panels */}
          {run.status !== "ERROR" &&
            (isDQ ? (
              <DqReportView
                run={run}
                onInspectArtifact={(art, ttl) => openDrawer(art, ttl)}
              />
            ) : (
              <ReconChartsGrid
                run={run}
                onInspectArtifact={(art, ttl, col) => openDrawer(art, ttl, col)}
              />
            ))}
        </div>
      )}

      {/* 4. Drill-Down Parquet Evidence Drawer */}
      {drawerState.artifact && (
        <EvidenceDrawer
          key={`${drawerState.artifact}-${drawerState.columnFilter || "all"}`}
          runId={runId}
          artifact={drawerState.artifact}
          title={drawerState.title}
          columnFilter={drawerState.columnFilter}
          onClearColumnFilter={() =>
            setDrawerState((prev) => ({ ...prev, columnFilter: null }))
          }
          onClose={() =>
            setDrawerState({ artifact: null, title: "", columnFilter: null })
          }
        />
      )}

      {/* 5. ALM Upload Modal */}
      {run && almOpen && (
        <AlmUploadModal
          open={almOpen}
          runId={run.id}
          projectId={run.project_id}
          defaultConnectionId={String(run.alm_config_json?.connection_id || "")}
          defaultTicketId={String(run.alm_config_json?.ticket_id || "")}
          onClose={() => setAlmOpen(false)}
        />
      )}
    </AppShell>
  );
}
