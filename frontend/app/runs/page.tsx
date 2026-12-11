"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Ban,
  CheckCircle2,
  Clock,
  ExternalLink,
  Filter,
  Loader2,
  Radio,
  Search,
  Sparkles,
  StopCircle,
  XCircle,
} from "lucide-react";
import { AppShell } from "@/components/layout/AppShell";
import { LiveExecutionModal } from "@/components/wizard/LiveExecutionModal";
import { useAuth } from "@/contexts/AuthContext";
import {
  apiRequest,
  cancelTestRun,
  notifyActiveRunsRefresh,
  TestRunItem,
} from "@/lib/api";
import { formatDuration } from "@/lib/format";

function StatusBadge({ status }: { status: TestRunItem["status"] }) {
  if (status === "PASS") {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/35 bg-emerald-500/15 px-2.5 py-0.5 text-xs font-semibold text-emerald-300">
        <CheckCircle2 className="h-3.5 w-3.5" />
        PASS
      </span>
    );
  }
  if (status === "FAIL") {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full border border-rose-400/35 bg-rose-500/15 px-2.5 py-0.5 text-xs font-semibold text-rose-300">
        <XCircle className="h-3.5 w-3.5" />
        FAIL
      </span>
    );
  }
  if (status === "CANCELLED") {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-400/35 bg-slate-500/20 px-2.5 py-0.5 text-xs font-semibold text-slate-300">
        <Ban className="h-3.5 w-3.5 text-amber-300" />
        CANCELLED
      </span>
    );
  }
  if (status === "ERROR") {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-400/35 bg-amber-500/15 px-2.5 py-0.5 text-xs font-semibold text-amber-300">
        <AlertTriangle className="h-3.5 w-3.5" />
        ERROR
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-blue-400/35 bg-blue-500/15 px-2.5 py-0.5 text-xs font-semibold text-blue-200">
      <Loader2 className="h-3.5 w-3.5 animate-spin" />
      {status}
    </span>
  );
}

export default function RunsPage() {
  const { user, activeProjectId, activeProject } = useAuth();
  const [runs, setRuns] = useState<TestRunItem[]>([]);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("ALL");
  const [typeFilter, setTypeFilter] = useState("ALL");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [refreshTick, setRefreshTick] = useState(0);
  const [stoppingIds, setStoppingIds] = useState<Record<string, boolean>>({});
  const [liveRun, setLiveRun] = useState<{
    id: string;
    name: string;
    testType: "RECONCILIATION" | "DATA_QUALITY";
  } | null>(null);

  const hasActiveRuns = runs.some((r) => r.status === "QUEUED" || r.status === "RUNNING");

  useEffect(() => {
    if (!user || !activeProjectId) return;
    let cancelled = false;

    const timer = setTimeout(async () => {
      if (!cancelled && refreshTick === 0) {
        setLoading(true);
        setError("");
      }
      const params = new URLSearchParams({
        project_id: activeProjectId,
        limit: "100",
      });
      if (statusFilter !== "ALL") params.set("status", statusFilter);
      if (typeFilter !== "ALL") params.set("test_type", typeFilter);
      if (search.trim()) params.set("search", search.trim());

      try {
        const res = await apiRequest<TestRunItem[]>(`/api/v1/runs?${params.toString()}`);
        if (!cancelled) {
          setRuns(res);
          setError("");
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to load run history");
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }, 150);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [user, activeProjectId, search, statusFilter, typeFilter, refreshTick]);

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

  return (
    <AppShell
      title="Run History & Reports"
      subtitle={`Execution ledger and interactive reconciliation reports for ${activeProject?.name || "Active Project"}`}
      actions={
        <div className="flex items-center gap-2">
          <Link
            href="/reconciliation"
            className="inline-flex items-center gap-1.5 rounded-xl border border-white/15 bg-slate-950/70 px-3.5 py-2 text-xs font-semibold text-slate-200 transition hover:bg-white/10"
          >
            Reconciliation Hub
          </Link>
          <Link
            href="/data-quality"
            className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-3.5 py-2 text-xs font-semibold text-white shadow-lg shadow-blue-900/30 transition hover:opacity-95"
          >
            <Sparkles className="h-3.5 w-3.5" />
            Data Quality
          </Link>
        </div>
      }
    >
      {/* Filter Bar */}
      <section className="glass-surface p-4">
        <div className="flex flex-wrap items-center gap-3">
          <div className="relative min-w-[240px] flex-1">
            <Search className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search by test case name..."
              className="w-full rounded-xl border border-white/15 bg-slate-950/75 py-2 pr-3.5 pl-10 text-sm text-slate-100 placeholder:text-slate-500 focus:border-blue-400/60 focus:outline-none"
            />
          </div>

          <div className="flex items-center gap-2">
            <Filter className="h-4 w-4 text-slate-400" />
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              aria-label="Filter by Status"
              className="rounded-xl border border-white/15 bg-slate-950/80 px-3 py-2 text-xs font-medium text-slate-200 focus:border-blue-400/60 focus:outline-none"
            >
              <option value="ALL">All Statuses</option>
              <option value="PASS">PASS</option>
              <option value="FAIL">FAIL</option>
              <option value="CANCELLED">CANCELLED</option>
              <option value="ERROR">ERROR</option>
              <option value="RUNNING">RUNNING</option>
              <option value="QUEUED">QUEUED</option>
            </select>

            <select
              value={typeFilter}
              onChange={(e) => setTypeFilter(e.target.value)}
              aria-label="Filter by Type"
              className="rounded-xl border border-white/15 bg-slate-950/80 px-3 py-2 text-xs font-medium text-slate-200 focus:border-blue-400/60 focus:outline-none"
            >
              <option value="ALL">All Types</option>
              <option value="RECONCILIATION">RECONCILIATION</option>
              <option value="DATA_QUALITY">DATA_QUALITY</option>
            </select>
          </div>
        </div>
      </section>

      {error && (
        <div className="rounded-2xl border border-rose-500/40 bg-rose-500/15 px-4 py-3 text-sm text-rose-200">
          {error}
        </div>
      )}

      {/* High-Density Run Ledger */}
      <section className="glass-dense overflow-hidden">
        <div className="flex items-center justify-between border-b border-white/10 px-5 py-3.5">
          <div className="flex items-center gap-2">
            <Activity className="h-4 w-4 text-blue-400" />
            <h2 className="text-sm font-semibold text-white">Executed Test Runs</h2>
          </div>
          <span className="font-mono text-xs text-slate-400">
            {loading ? "Refreshing..." : `${runs.length} runs`}
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full min-w-[960px] text-left text-xs">
            <thead className="border-b border-white/10 bg-white/[0.03] text-[11px] font-semibold tracking-wider text-slate-400 uppercase">
              <tr>
                <th className="px-5 py-3">Test Case</th>
                <th className="px-4 py-3">Type</th>
                <th className="px-4 py-3">Source -&gt; Target</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3 text-right">Match Accuracy</th>
                <th className="px-4 py-3 text-right">Duration</th>
                <th className="px-4 py-3">Executed By</th>
                <th className="px-4 py-3">Timestamp</th>
                <th className="px-5 py-3 text-right">Report</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/5">
              {runs.length === 0 ? (
                <tr>
                  <td colSpan={9} className="px-5 py-12 text-center text-sm text-slate-400">
                    {loading
                      ? "Loading execution history..."
                      : "No runs match the active filters. Execute a test from Reconciliation Hub or Data Quality."}
                  </td>
                </tr>
              ) : (
                runs.map((run) => {
                  const isDQ = run.test_type === "DATA_QUALITY";
                  const acc =
                    run.match_accuracy_pct !== null && run.match_accuracy_pct !== undefined
                      ? `${run.match_accuracy_pct.toFixed(2)}%`
                      : "--";
                  return (
                    <tr key={run.id} className="transition hover:bg-white/[0.04]">
                      <td className="px-5 py-3.5">
                        <div className="font-semibold text-slate-100">
                          {run.test_case_name || "Untitled Test Case"}
                        </div>
                        <div className="mt-0.5 font-mono text-[11px] text-slate-500">
                          {run.id.slice(0, 8)}
                        </div>
                      </td>
                      <td className="px-4 py-3.5">
                        <span
                          className={`inline-flex rounded-lg border px-2 py-0.5 font-mono text-[10px] font-semibold ${
                            isDQ
                              ? "border-violet-400/30 bg-violet-500/15 text-violet-200"
                              : "border-blue-400/30 bg-blue-500/15 text-blue-200"
                          }`}
                        >
                          {run.test_type || "RECONCILIATION"}
                        </span>
                      </td>
                      <td className="px-4 py-3.5 text-slate-300">
                        <div className="flex max-w-[260px] flex-wrap items-center gap-1.5 font-mono text-[11px]">
                          <span className="truncate text-slate-200" title={run.source_dataset}>
                            {run.source_dataset || "Source"}
                          </span>
                          {!isDQ && (
                            <>
                              <ArrowRight className="h-3 w-3 shrink-0 text-slate-500" />
                              <span className="truncate text-slate-300" title={run.target_dataset}>
                                {run.target_dataset || "Target"}
                              </span>
                            </>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-3.5">
                        <StatusBadge status={run.status} />
                        {(run.status === "QUEUED" || run.status === "RUNNING") && (
                          <div className="mt-1.5 w-44 space-y-1">
                            <div className="flex items-center justify-between text-[10px] font-mono text-blue-200">
                              <span className="max-w-[130px] truncate">{run.current_stage}</span>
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
                      <td className="px-4 py-3.5 text-right font-mono text-sm font-semibold text-white">
                        {acc}
                      </td>
                      <td className="px-4 py-3.5 text-right font-mono text-slate-300">
                        <span className="inline-flex items-center gap-1">
                          <Clock className="h-3 w-3 text-slate-500" />
                          {formatDuration(run.duration_ms)}
                        </span>
                      </td>
                      <td className="px-4 py-3.5 text-slate-300">
                        {run.executed_by_email || "System"}
                      </td>
                      <td className="px-4 py-3.5 font-mono text-[11px] text-slate-400">
                        {new Date(run.completed_at || run.created_at).toLocaleString()}
                      </td>
                      <td className="px-5 py-3.5 text-right">
                        {run.status === "QUEUED" || run.status === "RUNNING" ? (
                          <div className="inline-flex items-center gap-2">
                            <button
                              type="button"
                              onClick={() =>
                                setLiveRun({
                                  id: run.id,
                                  name: run.test_case_name || "Active Run",
                                  testType:
                                    run.test_type === "DATA_QUALITY"
                                      ? "DATA_QUALITY"
                                      : "RECONCILIATION",
                                })
                              }
                              className="inline-flex items-center gap-1.5 rounded-xl border border-blue-400/35 bg-blue-500/15 px-3 py-1.5 text-xs font-semibold text-blue-200 transition hover:bg-blue-500/25"
                            >
                              <Radio className="h-3 w-3 animate-pulse" />
                              Live Status
                            </button>
                            <button
                              type="button"
                              onClick={() => handleStopRun(run.id)}
                              disabled={Boolean(stoppingIds[run.id])}
                              className="inline-flex items-center gap-1.5 rounded-xl border border-rose-400/40 bg-rose-500/15 px-3 py-1.5 text-xs font-semibold text-rose-200 transition hover:bg-rose-500/25 disabled:opacity-50"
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
                            className="inline-flex items-center gap-1.5 rounded-xl border border-blue-400/35 bg-blue-500/15 px-3 py-1.5 text-xs font-semibold text-blue-200 transition hover:bg-blue-500/25"
                          >
                            View Report
                            <ExternalLink className="h-3 w-3" />
                          </Link>
                        )}
                      </td>
                    </tr>
                  );
                })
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
