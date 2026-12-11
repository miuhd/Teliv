"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  Activity,
  ArrowRight,
  ArrowUpRight,
  Ban,
  CalendarClock,
  CheckCircle2,
  GitCompareArrows,
  Layers,
  Loader2,
  Plus,
  Radio,
  ShieldCheck,
  StopCircle,
  TrendingUp,
  XCircle,
} from "lucide-react";
import { AppShell } from "@/components/layout/AppShell";
import { LiveExecutionModal } from "@/components/wizard/LiveExecutionModal";
import { useAuth } from "@/contexts/AuthContext";
import {
  apiRequest,
  AuditLogItem,
  cancelTestRun,
  notifyActiveRunsRefresh,
  ProjectOverviewData,
} from "@/lib/api";
import { formatDuration } from "@/lib/format";

function StatusBadge({ status }: { status: string }) {
  if (status === "PASS") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-emerald-400/35 bg-emerald-500/20 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-200">
        <CheckCircle2 className="h-3 w-3" /> PASS
      </span>
    );
  }
  if (status === "CANCELLED") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-slate-400/35 bg-slate-500/20 px-2.5 py-0.5 text-[11px] font-semibold text-slate-300">
        <Ban className="h-3 w-3 text-amber-300" /> CANCELLED
      </span>
    );
  }
  if (status === "FAIL" || status === "ERROR") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-rose-400/35 bg-rose-500/20 px-2.5 py-0.5 text-[11px] font-semibold text-rose-200">
        <XCircle className="h-3 w-3" /> {status}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-blue-400/35 bg-blue-500/20 px-2.5 py-0.5 text-[11px] font-semibold text-blue-200">
      {status}
    </span>
  );
}

export default function OverviewPage() {
  const { user, activeProjectId, activeProject, hasPermission } = useAuth();
  const [overview, setOverview] = useState<ProjectOverviewData | null>(null);
  const [recentLogs, setRecentLogs] = useState<AuditLogItem[]>([]);
  const [error, setError] = useState("");
  const [refreshTick, setRefreshTick] = useState(0);
  const [stoppingIds, setStoppingIds] = useState<Record<string, boolean>>({});
  const [liveRun, setLiveRun] = useState<{
    id: string;
    name: string;
    testType: "RECONCILIATION" | "DATA_QUALITY";
  } | null>(null);

  const hasActiveRuns = Boolean(
    overview?.recent_runs.some((r) => r.status === "QUEUED" || r.status === "RUNNING")
  );

  useEffect(() => {
    if (!user || !activeProjectId) return;
    let cancelled = false;
    async function load() {
      try {
        const [ovRes, logRes] = await Promise.all([
          apiRequest<ProjectOverviewData>(`/api/v1/analytics/overview?project_id=${activeProjectId}`),
          apiRequest<{ items: AuditLogItem[] }>(
            `/api/v1/analytics/audit-logs?project_id=${activeProjectId}&limit=6`
          ),
        ]);
        if (!cancelled) {
          setOverview(ovRes);
          setRecentLogs(logRes.items);
          setError("");
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to load project overview");
        }
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [user, activeProjectId, refreshTick]);

  useEffect(() => {
    const onRefresh = () => setRefreshTick((t) => t + 1);
    window.addEventListener("teliv:active-runs-refresh", onRefresh);
    if (!hasActiveRuns) {
      return () => window.removeEventListener("teliv:active-runs-refresh", onRefresh);
    }
    const interval = setInterval(() => {
      if (!document.hidden) {
        setRefreshTick((t) => t + 1);
      }
    }, 3000);
    return () => {
      clearInterval(interval);
      window.removeEventListener("teliv:active-runs-refresh", onRefresh);
    };
  }, [hasActiveRuns]);

  async function handleStopRun(runId: string) {
    setStoppingIds((prev) => ({ ...prev, [runId]: true }));
    try {
      await cancelTestRun(runId);
      notifyActiveRunsRefresh();
      setRefreshTick((t) => t + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to cancel execution");
    } finally {
      setStoppingIds((prev) => ({ ...prev, [runId]: false }));
    }
  }

  const canCreate = user?.is_superadmin || hasPermission("tests.crud");

  return (
    <AppShell
      title={activeProject ? `${activeProject.name} — Overview` : "Overview"}
      subtitle={
        activeProject?.description ||
        "Project-isolated control plane for DuckDB + ADBC reconciliation, data quality, and automation."
      }
      actions={
        <div className="flex flex-wrap items-center gap-2">
          {canCreate && (
            <>
              <Link
                href="/reconciliation"
                className="inline-flex items-center gap-1.5 rounded-xl border border-white/15 bg-white/10 px-3.5 py-2 text-xs font-semibold text-white hover:bg-white/15 transition"
              >
                <Plus className="h-3.5 w-3.5 text-blue-300" /> New Reconciliation
              </Link>
              <Link
                href="/data-quality"
                className="inline-flex items-center gap-1.5 rounded-xl border border-white/15 bg-white/10 px-3.5 py-2 text-xs font-semibold text-white hover:bg-white/15 transition"
              >
                <ShieldCheck className="h-3.5 w-3.5 text-violet-300" /> New DQ Check
              </Link>
              <Link
                href="/suites"
                className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-4 py-2 text-xs font-semibold text-white hover:brightness-110 transition"
              >
                <Layers className="h-3.5 w-3.5" /> New Suite
              </Link>
            </>
          )}
        </div>
      }
    >
      {error && (
        <div className="rounded-2xl border border-rose-500/40 bg-rose-500/15 px-4 py-3 text-sm text-rose-200">
          {error}
        </div>
      )}

      {/* 4 Live Frosted KPI Cards */}
      <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <div className="glass-surface p-5">
          <div className="flex items-center justify-between text-slate-300">
            <span className="text-xs font-medium">Total Tests Run</span>
            <Activity className="h-4 w-4 text-blue-400" />
          </div>
          <p className="mt-3 tabular-mono text-3xl font-bold text-white">
            {overview ? overview.total_runs : "—"}
          </p>
          <p className="mt-1 text-xs text-slate-300">Executed in {activeProject?.name || "project"}</p>
        </div>

        <div className="glass-surface p-5">
          <div className="flex items-center justify-between text-slate-300">
            <span className="text-xs font-medium">Overall Pass Rate</span>
            <TrendingUp className="h-4 w-4 text-emerald-400" />
          </div>
          <p className="mt-3 tabular-mono text-3xl font-bold text-white">
            {overview && overview.pass_rate_pct !== null ? `${overview.pass_rate_pct.toFixed(1)}%` : "—"}
          </p>
          <p className="mt-1 text-xs text-slate-300">Across settled Reconciliation &amp; DQ runs</p>
        </div>

        <div className="glass-surface p-5">
          <div className="flex items-center justify-between text-slate-300">
            <span className="text-xs font-medium">Active Suites</span>
            <Layers className="h-4 w-4 text-violet-400" />
          </div>
          <p className="mt-3 tabular-mono text-3xl font-bold text-white">
            {overview ? overview.active_suites : "—"}
          </p>
          <Link href="/suites" className="mt-1 inline-flex items-center gap-1 text-xs text-blue-300 hover:text-white">
            Manage Suites <ArrowUpRight className="h-3 w-3" />
          </Link>
        </div>

        <div className="glass-surface p-5">
          <div className="flex items-center justify-between text-slate-300">
            <span className="text-xs font-medium">Active Schedules</span>
            <CalendarClock className="h-4 w-4 text-blue-300" />
          </div>
          <p className="mt-3 tabular-mono text-3xl font-bold text-white">
            {overview ? overview.active_schedules : "—"}
          </p>
          <Link
            href="/schedules"
            className="mt-1 inline-flex items-center gap-1 text-xs text-blue-300 hover:text-white"
          >
            View Cron Cadence <ArrowUpRight className="h-3 w-3" />
          </Link>
        </div>
      </section>

      {/* Live Recent Executions Table */}
      <section className="glass-dense overflow-hidden">
        <div className="flex items-center justify-between border-b border-white/10 px-6 py-4">
          <div>
            <h2 className="font-[family-name:var(--font-space)] text-base font-semibold text-white">
              Recent Executions
            </h2>
            <p className="text-xs text-slate-300">
              Latest 10 runs scoped to {activeProject?.name || "selected project"} — click any run for full evidence.
            </p>
          </div>
          <Link href="/runs" className="text-xs font-medium text-blue-300 hover:text-white transition">
            All Runs &rarr;
          </Link>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-white/10 bg-white/[0.03] text-xs uppercase tracking-wider text-slate-300">
              <tr>
                <th className="px-6 py-3 font-semibold">Test Job</th>
                <th className="px-6 py-3 font-semibold">Type</th>
                <th className="px-6 py-3 font-semibold">Datasets</th>
                <th className="px-6 py-3 font-semibold">Status</th>
                <th className="px-6 py-3 font-semibold">Accuracy</th>
                <th className="px-6 py-3 font-semibold">Duration</th>
                <th className="px-6 py-3 font-semibold">Started</th>
                <th className="px-6 py-3 text-right font-semibold">Report</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/10">
              {!overview || overview.recent_runs.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-6 py-8 text-center text-xs text-slate-400">
                    No test executions recorded for this project yet. Launch a Reconciliation or DQ check above.
                  </td>
                </tr>
              ) : (
                overview.recent_runs.map((run) => (
                  <tr key={run.id} className="hover:bg-white/[0.04] transition">
                    <td className="px-6 py-3.5 font-medium text-white">{run.test_case_name || run.id.slice(0, 8)}</td>
                    <td className="px-6 py-3.5">
                      <span className="inline-flex items-center gap-1 rounded-full border border-white/15 bg-white/5 px-2.5 py-0.5 text-[11px] text-slate-200">
                        {run.test_type === "DATA_QUALITY" ? (
                          <ShieldCheck className="h-3 w-3 text-violet-300" />
                        ) : (
                          <GitCompareArrows className="h-3 w-3 text-blue-300" />
                        )}
                        {run.test_type === "DATA_QUALITY" ? "DQ" : "Recon"}
                      </span>
                    </td>
                    <td className="max-w-xs truncate px-6 py-3.5 text-xs text-slate-300">
                      {run.source_dataset || "—"}
                      {run.target_dataset ? ` -> ${run.target_dataset}` : ""}
                    </td>
                    <td className="px-6 py-3.5">
                      <StatusBadge status={run.status} />
                      {(run.status === "QUEUED" || run.status === "RUNNING") && (
                        <div className="mt-1.5 w-40 space-y-1">
                          <div className="flex items-center justify-between text-[10px] font-mono text-blue-200">
                            <span className="max-w-[115px] truncate">{run.current_stage}</span>
                            <span>{run.progress_pct}%</span>
                          </div>
                          <div className="h-1 w-full overflow-hidden rounded-full bg-slate-800">
                            <div
                              className="h-full rounded-full bg-gradient-to-r from-blue-500 to-violet-500 transition-all duration-300"
                              style={{
                                width: `${Math.min(100, Math.max(0, run.progress_pct))}%`,
                              }}
                            />
                          </div>
                        </div>
                      )}
                    </td>
                    <td className="px-6 py-3.5 tabular-mono text-xs text-slate-200">
                      {run.match_accuracy_pct !== null ? `${run.match_accuracy_pct.toFixed(2)}%` : "—"}
                    </td>
                    <td className="whitespace-nowrap px-6 py-3.5 tabular-mono text-xs text-slate-300">
                      {formatDuration(run.duration_ms)}
                    </td>
                    <td className="whitespace-nowrap px-6 py-3.5 tabular-mono text-xs text-slate-400">
                      {new Date(run.created_at).toLocaleString()}
                    </td>
                    <td className="px-6 py-3.5 text-right">
                      {run.status === "QUEUED" || run.status === "RUNNING" ? (
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() =>
                              setLiveRun({
                                id: run.id,
                                name: run.test_case_name || run.id.slice(0, 8),
                                testType:
                                  run.test_type === "DATA_QUALITY"
                                    ? "DATA_QUALITY"
                                    : "RECONCILIATION",
                              })
                            }
                            className="inline-flex items-center gap-1 rounded-lg border border-blue-400/35 bg-blue-500/15 px-2.5 py-1 text-xs font-semibold text-blue-200 hover:bg-blue-500/25 transition"
                          >
                            <Radio className="h-3 w-3 animate-pulse" />
                            Live Status
                          </button>
                          <button
                            type="button"
                            onClick={() => handleStopRun(run.id)}
                            disabled={Boolean(stoppingIds[run.id])}
                            className="inline-flex items-center gap-1 rounded-lg border border-rose-400/40 bg-rose-500/15 px-2.5 py-1 text-xs font-semibold text-rose-200 hover:bg-rose-500/25 transition disabled:opacity-50"
                          >
                            {stoppingIds[run.id] ? (
                              <Loader2 className="h-3 w-3 animate-spin" />
                            ) : (
                              <StopCircle className="h-3 w-3" />
                            )}
                            Stop
                          </button>
                        </div>
                      ) : (
                        <Link
                          href={`/runs/${run.id}`}
                          className="inline-flex items-center gap-1 rounded-lg border border-blue-400/30 bg-blue-500/15 px-2.5 py-1 text-xs font-semibold text-blue-200 hover:bg-blue-500/25 transition"
                        >
                          Inspect <ArrowRight className="h-3 w-3" />
                        </Link>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      {/* Compact Recent Audit Trail */}
      <section className="glass-dense overflow-hidden">
        <div className="flex items-center justify-between border-b border-white/10 px-6 py-4">
          <h2 className="font-[family-name:var(--font-space)] text-sm font-semibold text-white">
            Recent Project Audit Activity
          </h2>
          <Link href="/analytics" className="text-xs font-medium text-blue-300 hover:text-white transition">
            Full Ledger
          </Link>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <tbody className="divide-y divide-white/10">
              {recentLogs.length === 0 ? (
                <tr>
                  <td className="px-6 py-5 text-center text-slate-400">No audit events recorded yet.</td>
                </tr>
              ) : (
                recentLogs.map((log) => (
                  <tr key={log.id} className="hover:bg-white/[0.04]">
                    <td className="whitespace-nowrap px-6 py-2.5 tabular-mono text-slate-400">
                      {new Date(log.created_at).toLocaleString()}
                    </td>
                    <td className="px-6 py-2.5 text-slate-200">{log.actor_email || "system"}</td>
                    <td className="px-6 py-2.5">
                      <span className="rounded-full border border-blue-400/30 bg-blue-500/15 px-2 py-0.5 tabular-mono text-[10px] font-medium text-blue-200">
                        {log.action}
                      </span>
                    </td>
                    <td className="px-6 py-2.5 tabular-mono text-slate-300">
                      {log.resource_type}
                      {log.resource_id ? `:${log.resource_id.slice(0, 8)}` : ""}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      <LiveExecutionModal
        runId={liveRun?.id || null}
        testCaseName={liveRun?.name || ""}
        testType={liveRun?.testType || "RECONCILIATION"}
        onClose={() => setLiveRun(null)}
        onCompleted={() => setRefreshTick((t) => t + 1)}
      />
    </AppShell>
  );
}
