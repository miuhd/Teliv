"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import React, { useCallback, useEffect, useState } from "react";
import { Activity, ChevronDown, ChevronUp, Eye, Loader2, StopCircle } from "lucide-react";
import { SuiteProgressModal } from "@/components/suites/SuiteProgressModal";
import { LiveExecutionModal } from "@/components/wizard/LiveExecutionModal";
import { useAuth } from "@/contexts/AuthContext";
import {
  ActiveRunItem,
  ActiveRunsResponse,
  apiRequest,
  cancelSuiteRun,
  cancelTestRun,
} from "@/lib/api";

export function ActiveRunsMonitor() {
  const { user, activeProjectId } = useAuth();
  const [items, setItems] = useState<ActiveRunItem[]>([]);
  const [collapsed, setCollapsed] = useState(false);
  const [stoppingIds, setStoppingIds] = useState<Record<string, boolean>>({});

  const [inspectTestRun, setInspectTestRun] = useState<{
    id: string;
    name: string;
    testType: "RECONCILIATION" | "DATA_QUALITY";
  } | null>(null);
  const [inspectSuiteRun, setInspectSuiteRun] = useState<{ id: string; name: string } | null>(null);

  const fetchActive = useCallback(async () => {
    if (!user || !activeProjectId) return;
    if (typeof document !== "undefined" && document.hidden) return;
    try {
      const res = await apiRequest<ActiveRunsResponse>(
        `/api/v1/runs/active?project_id=${activeProjectId}`
      );
      setItems(res.items || []);
    } catch {
      // ignore transient network errors during background poll
    }
  }, [user, activeProjectId]);

  useEffect(() => {
    if (!user || !activeProjectId) return;

    const kickoff = setTimeout(() => {
      void fetchActive();
    }, 0);
    const interval = setInterval(() => {
      void fetchActive();
    }, 2500);

    const onVisibility = () => {
      if (!document.hidden) void fetchActive();
    };
    const onCustomRefresh = () => {
      void fetchActive();
    };

    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("teliv:active-runs-refresh", onCustomRefresh);
    return () => {
      clearTimeout(kickoff);
      clearInterval(interval);
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("teliv:active-runs-refresh", onCustomRefresh);
    };
  }, [user, activeProjectId, fetchActive]);

  async function handleStop(item: ActiveRunItem) {
    setStoppingIds((prev) => ({ ...prev, [item.id]: true }));
    try {
      if (item.kind === "SUITE_RUN") {
        await cancelSuiteRun(item.id);
      } else {
        await cancelTestRun(item.id);
      }
      await fetchActive();
    } catch {
      // ignore if already settled
    } finally {
      setStoppingIds((prev) => ({ ...prev, [item.id]: false }));
    }
  }

  return (
    <>
      {items.length > 0 && (
        <aside
          aria-label="Live Validation Monitor"
          className="glass-dense fixed right-5 bottom-5 z-40 w-[340px] max-w-[calc(100vw-2.5rem)] overflow-hidden border border-blue-400/35 shadow-2xl shadow-blue-950/60"
        >
          <div className="flex items-center justify-between border-b border-white/10 bg-white/[0.04] px-4 py-2.5">
            <div className="flex items-center gap-2">
              <span className="relative flex h-2.5 w-2.5">
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-blue-400 opacity-75" />
                <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-blue-500" />
              </span>
              <span className="text-xs font-semibold text-white">
                {items.length} Running
              </span>
            </div>
            <button
              type="button"
              onClick={() => setCollapsed((c) => !c)}
              className="rounded-lg p-1 text-slate-300 hover:bg-white/10 hover:text-white"
              aria-label={collapsed ? "Expand active runs" : "Collapse active runs"}
            >
              {collapsed ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
            </button>
          </div>

          {!collapsed && (
            <div className="max-h-72 space-y-2.5 overflow-y-auto p-3">
              {items.map((item) => {
                const isStopping = Boolean(stoppingIds[item.id]);
                return (
                  <div
                    key={item.id}
                    className="rounded-xl border border-white/10 bg-slate-900/80 p-3 space-y-2"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5">
                          {isStopping ? (
                            <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-rose-300" />
                          ) : (
                            <Activity className="h-3.5 w-3.5 shrink-0 text-blue-400" />
                          )}
                          <p className="truncate text-xs font-semibold text-white">
                            {item.test_case_name}
                          </p>
                        </div>
                        <p className="mt-0.5 truncate text-[11px] text-slate-300">
                          {item.current_stage}
                        </p>
                      </div>
                      <span className="tabular-mono shrink-0 text-[11px] font-bold text-blue-300">
                        {item.progress_pct}%
                      </span>
                    </div>

                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/10">
                      <div
                        className="h-full rounded-full bg-gradient-to-r from-blue-500 to-violet-500 transition-all duration-300"
                        style={{ width: `${Math.min(100, Math.max(4, item.progress_pct))}%` }}
                      />
                    </div>

                    <div className="flex items-center justify-end gap-1.5 pt-0.5">
                      <button
                        type="button"
                        onClick={() => {
                          if (item.kind === "SUITE_RUN") {
                            setInspectSuiteRun({ id: item.id, name: item.test_case_name });
                          } else {
                            setInspectTestRun({
                              id: item.id,
                              name: item.test_case_name,
                              testType:
                                item.test_type === "DATA_QUALITY"
                                  ? "DATA_QUALITY"
                                  : "RECONCILIATION",
                            });
                          }
                        }}
                        className="inline-flex items-center gap-1 rounded-lg border border-blue-400/30 bg-blue-500/15 px-2.5 py-1 text-[11px] font-semibold text-blue-200 hover:bg-blue-500/25 transition"
                      >
                        <Eye className="h-3 w-3" /> Inspect
                      </button>
                      <button
                        type="button"
                        disabled={isStopping}
                        onClick={() => void handleStop(item)}
                        className="inline-flex items-center gap-1 rounded-lg border border-rose-400/35 bg-rose-500/15 px-2.5 py-1 text-[11px] font-semibold text-rose-200 hover:bg-rose-500/25 disabled:opacity-50 transition"
                      >
                        <StopCircle className="h-3 w-3" /> {isStopping ? "Stopping..." : "Stop"}
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </aside>
      )}

      {inspectTestRun && (
        <LiveExecutionModal
          runId={inspectTestRun.id}
          testCaseName={inspectTestRun.name}
          testType={inspectTestRun.testType}
          onClose={() => setInspectTestRun(null)}
          onCompleted={() => void fetchActive()}
        />
      )}

      {inspectSuiteRun && (
        <SuiteProgressModal
          suiteRunId={inspectSuiteRun.id}
          suiteName={inspectSuiteRun.name}
          onClose={() => setInspectSuiteRun(null)}
          onCompleted={() => void fetchActive()}
        />
      )}
    </>
  );
}
