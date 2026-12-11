"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Layers,
  Mail,
  Pencil,
  Play,
  Plus,
  ShieldAlert,
  SkipForward,
  Trash2,
  XCircle,
} from "lucide-react";
import { AppShell } from "@/components/layout/AppShell";
import { SuiteModal } from "@/components/suites/SuiteModal";
import { SuiteProgressModal } from "@/components/suites/SuiteProgressModal";
import { useAuth } from "@/contexts/AuthContext";
import { apiRequest, SuiteRunItem, TestCaseItem, TestSuite } from "@/lib/api";
import { formatDuration } from "@/lib/format";

function StatusBadge({ status }: { status: string }) {
  if (status === "PASS") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-emerald-400/35 bg-emerald-500/20 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-200">
        <CheckCircle2 className="h-3 w-3" /> PASS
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
  if (status === "SKIPPED") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-amber-400/35 bg-amber-500/20 px-2.5 py-0.5 text-[11px] font-semibold text-amber-200">
        <SkipForward className="h-3 w-3" /> SKIPPED
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-blue-400/35 bg-blue-500/20 px-2.5 py-0.5 text-[11px] font-semibold text-blue-200">
      <Clock className="h-3 w-3" /> {status}
    </span>
  );
}

export default function SuitesPage() {
  const { user, activeProjectId, hasPermission } = useAuth();
  const [suites, setSuites] = useState<TestSuite[]>([]);
  const [testCases, setTestCases] = useState<TestCaseItem[]>([]);
  const [suiteRuns, setSuiteRuns] = useState<SuiteRunItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const [showModal, setShowModal] = useState(false);
  const [editingSuite, setEditingSuite] = useState<TestSuite | null>(null);
  const [liveSuiteRun, setLiveSuiteRun] = useState<{ id: string; name: string } | null>(null);
  const [expandedRuns, setExpandedRuns] = useState<Record<string, boolean>>({});
  const [startingSuiteId, setStartingSuiteId] = useState<string | null>(null);

  const canCrud = user?.is_superadmin || hasPermission("tests.crud");
  const canExecute = user?.is_superadmin || hasPermission("tests.execute");

  const [refreshTick, setRefreshTick] = useState(0);

  const loadData = useCallback(() => {
    setRefreshTick((t) => t + 1);
  }, []);

  useEffect(() => {
    if (!user || !activeProjectId) return;
    let cancelled = false;
    async function fetchSuites() {
      try {
        const [suitesRes, tcRes, runsRes] = await Promise.all([
          apiRequest<TestSuite[]>(`/api/v1/suites?project_id=${activeProjectId}`),
          apiRequest<TestCaseItem[]>(`/api/v1/test-cases?project_id=${activeProjectId}`),
          apiRequest<SuiteRunItem[]>(`/api/v1/suites/runs?project_id=${activeProjectId}`),
        ]);
        if (!cancelled) {
          setSuites(suitesRes);
          setTestCases(tcRes);
          setSuiteRuns(runsRes);
          setError("");
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to load suites");
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }
    fetchSuites();
    return () => {
      cancelled = true;
    };
  }, [user, activeProjectId, refreshTick]);

  async function handleRunSuite(suite: TestSuite) {
    if (startingSuiteId === suite.id) return;
    setStartingSuiteId(suite.id);
    setError("");
    try {
      const run = await apiRequest<SuiteRunItem>(`/api/v1/suites/${suite.id}/run`, {
        method: "POST",
      });
      setLiveSuiteRun({ id: run.id, name: suite.name });
      loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start suite run");
    } finally {
      setStartingSuiteId(null);
    }
  }

  async function handleDeleteSuite(suite: TestSuite) {
    setError("");
    try {
      await apiRequest(`/api/v1/suites/${suite.id}`, { method: "DELETE" });
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete suite");
    }
  }

  return (
    <AppShell
      title="Test Suites"
      subtitle="Bundle Reconciliation and Data Quality jobs for parallel or stop-on-failure sequential execution."
      actions={
        canCrud ? (
          <button
            type="button"
            onClick={() => {
              setEditingSuite(null);
              setShowModal(true);
            }}
            className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-4 py-2 text-sm font-semibold text-white hover:brightness-110 transition"
          >
            <Plus className="h-4 w-4" /> New Test Suite
          </button>
        ) : undefined
      }
    >
      {error && (
        <div className="rounded-2xl border border-rose-500/40 bg-rose-500/15 px-4 py-3 text-sm text-rose-200">
          {error}
        </div>
      )}

      {/* Suite Cards Grid */}
      {loading ? (
        <div className="glass-surface p-8 text-center text-sm text-slate-300">Loading project suites...</div>
      ) : suites.length === 0 ? (
        <div className="glass-surface flex flex-col items-center justify-center p-10 text-center">
          <Layers className="h-10 w-10 text-blue-300" />
          <h3 className="mt-3 font-[family-name:var(--font-space)] text-lg font-bold text-white">
            No Test Suites Yet
          </h3>
          <p className="mt-1 max-w-md text-xs text-slate-300">
            Combine Reconciliation and Data Quality jobs into reusable suites that run in Parallel or ordered Sequential pipelines.
          </p>
          {canCrud && (
            <button
              type="button"
              onClick={() => {
                setEditingSuite(null);
                setShowModal(true);
              }}
              className="mt-5 inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-4 py-2 text-xs font-semibold text-white hover:brightness-110 transition"
            >
              <Plus className="h-4 w-4" /> Create First Suite
            </button>
          )}
        </div>
      ) : (
        <section className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {suites.map((suite) => (
            <div key={suite.id} className="glass-surface flex flex-col justify-between p-5">
              <div>
                <div className="flex items-start justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                        suite.execution_mode === "PARALLEL"
                          ? "border border-blue-400/35 bg-blue-500/20 text-blue-200"
                          : "border border-violet-400/35 bg-violet-500/20 text-violet-200"
                      }`}
                    >
                      {suite.execution_mode === "PARALLEL" ? "Parallel" : "Sequential"}
                    </span>
                    {suite.execution_mode === "SEQUENTIAL" && suite.stop_on_failure && (
                      <span className="inline-flex items-center gap-1 rounded-full border border-amber-400/35 bg-amber-500/15 px-2 py-0.5 text-[10px] font-semibold text-amber-200">
                        <ShieldAlert className="h-3 w-3" /> Stop on Failure
                      </span>
                    )}
                  </div>
                  {suite.last_run && <StatusBadge status={suite.last_run.status} />}
                </div>

                <h3 className="mt-3 font-[family-name:var(--font-space)] text-base font-bold text-white">
                  {suite.name}
                </h3>
                <p className="mt-1 line-clamp-2 text-xs text-slate-300">
                  {suite.description || `${suite.items.length} bundled test case(s)`}
                </p>

                <div className="mt-4 flex flex-wrap items-center gap-3 text-xs text-slate-300">
                  <span className="tabular-mono rounded-lg border border-white/10 bg-white/[0.04] px-2.5 py-1">
                    {suite.items.length} Test{suite.items.length === 1 ? "" : "s"}
                  </span>
                  {suite.notification_emails_json.length > 0 && (
                    <span className="inline-flex items-center gap-1 rounded-lg border border-white/10 bg-white/[0.04] px-2.5 py-1 text-slate-200">
                      <Mail className="h-3 w-3 text-blue-300" /> {suite.notification_emails_json.length}
                    </span>
                  )}
                </div>
              </div>

              <div className="mt-5 flex items-center justify-between gap-2 border-t border-white/10 pt-3.5">
                {canExecute ? (
                  <button
                    type="button"
                    disabled={startingSuiteId === suite.id}
                    onClick={() => handleRunSuite(suite)}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:brightness-110 disabled:opacity-50 transition"
                  >
                    <Play className="h-3.5 w-3.5" />{" "}
                    {startingSuiteId === suite.id ? "Starting..." : "Run Suite"}
                  </button>
                ) : (
                  <span />
                )}
                {canCrud && (
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => {
                        setEditingSuite(suite);
                        setShowModal(true);
                      }}
                      className="rounded-lg border border-white/10 bg-white/5 p-1.5 text-slate-300 hover:bg-white/10 hover:text-white transition"
                      title="Edit suite"
                    >
                      <Pencil className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => handleDeleteSuite(suite)}
                      className="rounded-lg border border-white/10 bg-white/5 p-1.5 text-rose-300 hover:bg-rose-500/20 transition"
                      title="Delete suite"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                )}
              </div>
            </div>
          ))}
        </section>
      )}

      {/* Suite Run History (Expandable Dense Table) */}
      <section className="glass-dense overflow-hidden">
        <div className="flex items-center justify-between border-b border-white/10 px-6 py-4">
          <div>
            <h2 className="font-[family-name:var(--font-space)] text-base font-semibold text-white">
              Suite Run History
            </h2>
            <p className="text-xs text-slate-300">
              Expand any suite run to inspect individual child tests and open detailed Report Dashboards.
            </p>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-white/10 bg-white/[0.03] text-xs uppercase tracking-wider text-slate-300">
              <tr>
                <th className="w-10 px-4 py-3"></th>
                <th className="px-4 py-3 font-semibold">Suite</th>
                <th className="px-4 py-3 font-semibold">Mode</th>
                <th className="px-4 py-3 font-semibold">Status</th>
                <th className="px-4 py-3 font-semibold">Summary (Pass / Fail / Skip)</th>
                <th className="px-4 py-3 font-semibold">Duration</th>
                <th className="px-4 py-3 font-semibold">Started</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/10">
              {suiteRuns.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-6 py-8 text-center text-xs text-slate-400">
                    No suite executions recorded for this project yet.
                  </td>
                </tr>
              ) : (
                suiteRuns.map((sr) => {
                  const isOpen = !!expandedRuns[sr.id];
                  return (
                    <React.Fragment key={sr.id}>
                      <tr className="hover:bg-white/[0.04] transition">
                        <td className="px-4 py-3">
                          <button
                            type="button"
                            onClick={() => setExpandedRuns((prev) => ({ ...prev, [sr.id]: !isOpen }))}
                            className="rounded-lg p-1 text-slate-300 hover:bg-white/10"
                            aria-label="Toggle child runs"
                          >
                            {isOpen ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
                          </button>
                        </td>
                        <td className="px-4 py-3 font-medium text-white">{sr.suite_name || "Suite"}</td>
                        <td className="px-4 py-3 text-xs text-slate-300">{sr.execution_mode}</td>
                        <td className="px-4 py-3">
                          <StatusBadge status={sr.status} />
                        </td>
                        <td className="px-4 py-3 tabular-mono text-xs text-slate-200">
                          <span className="text-emerald-300">{sr.passed_tests}</span> /{" "}
                          <span className="text-rose-300">{sr.failed_tests}</span> /{" "}
                          <span className="text-amber-300">{sr.skipped_tests}</span>
                          <span className="ml-1.5 text-slate-400">({sr.total_tests} total)</span>
                        </td>
                        <td className="px-4 py-3 tabular-mono text-xs text-slate-300">
                          {formatDuration(sr.duration_ms)}
                        </td>
                        <td className="px-4 py-3 tabular-mono text-xs text-slate-300">
                          {new Date(sr.created_at).toLocaleString()}
                        </td>
                      </tr>
                      {isOpen && (
                        <tr className="bg-slate-950/90">
                          <td colSpan={7} className="px-10 py-3">
                            <div className="space-y-1.5">
                              {sr.test_runs.map((tr, i) => (
                                <div
                                  key={tr.id}
                                  className="flex items-center justify-between rounded-xl border border-white/10 bg-white/[0.03] px-4 py-2 text-xs"
                                >
                                  <div className="flex items-center gap-3">
                                    <span className="tabular-mono text-slate-400">#{i + 1}</span>
                                    <span className="font-medium text-white">{tr.test_case_name}</span>
                                    <span className="rounded bg-white/10 px-1.5 py-0.5 text-[10px] text-slate-300">
                                      {tr.test_type === "DATA_QUALITY" ? "DQ" : "Recon"}
                                    </span>
                                  </div>
                                  <div className="flex items-center gap-4">
                                    {tr.duration_ms !== null && (
                                      <span className="tabular-mono text-slate-400">
                                        {formatDuration(tr.duration_ms)}
                                      </span>
                                    )}
                                    {tr.match_accuracy_pct !== null && (
                                      <span className="tabular-mono text-slate-300">
                                        {tr.match_accuracy_pct.toFixed(2)}%
                                      </span>
                                    )}
                                    <StatusBadge status={tr.status} />
                                    {["PASS", "FAIL", "ERROR"].includes(tr.status) && (
                                      <Link
                                        href={`/runs/${tr.id}`}
                                        className="inline-flex items-center gap-1 text-blue-300 hover:text-white transition"
                                      >
                                        Report <ArrowRight className="h-3 w-3" />
                                      </Link>
                                    )}
                                  </div>
                                </div>
                              ))}
                            </div>
                          </td>
                        </tr>
                      )}
                    </React.Fragment>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </section>

      {showModal && activeProjectId && (
        <SuiteModal
          projectId={activeProjectId}
          testCases={testCases}
          editingSuite={editingSuite}
          onClose={() => setShowModal(false)}
          onSaved={() => {
            setShowModal(false);
            loadData();
          }}
        />
      )}

      <SuiteProgressModal
        suiteRunId={liveSuiteRun?.id || null}
        suiteName={liveSuiteRun?.name || ""}
        onClose={() => setLiveSuiteRun(null)}
        onCompleted={loadData}
      />
    </AppShell>
  );
}
