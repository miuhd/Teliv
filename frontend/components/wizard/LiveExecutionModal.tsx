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
  Loader2,
  Radio,
  StopCircle,
  X,
  XCircle,
} from "lucide-react";
import { API_BASE_URL, apiRequest, cancelTestRun, notifyActiveRunsRefresh, TestRunItem } from "@/lib/api";

interface LiveExecutionModalProps {
  runId: string | null;
  testCaseName: string;
  testType: "RECONCILIATION" | "DATA_QUALITY";
  onClose: () => void;
  onCompleted?: (run: {
    status: string;
    progress_pct: number;
    match_accuracy_pct: number | null;
  }) => void;
}

interface ProgressState {
  status: string;
  progress_pct: number;
  current_stage: string;
  match_accuracy_pct: number | null;
  error_message: string;
  transport: "ws" | "poll";
}

const RECON_STAGES = [
  { threshold: 10, label: "Loading & filtering datasets" },
  { threshold: 25, label: "Count validation" },
  { threshold: 40, label: "Unique key validation" },
  { threshold: 55, label: "Duplicate key isolation" },
  { threshold: 70, label: "Orphan record detection" },
  { threshold: 85, label: "Mismatch & Null Two-Pass Hash diff" },
  { threshold: 100, label: "Completed & Parquet evidence saved" },
];

const DQ_STAGES = [
  { threshold: 10, label: "Loading source dataset & filters" },
  { threshold: 50, label: "Evaluating vectorized DuckDB DQ assertions" },
  { threshold: 100, label: "Completed & Parquet violations saved" },
];

export function LiveExecutionModal({
  runId,
  testCaseName,
  testType,
  onClose,
  onCompleted,
}: LiveExecutionModalProps) {
  const [stateRecord, setStateRecord] = useState<{
    forRunId: string | null;
    data: ProgressState;
  }>({
    forRunId: null,
    data: {
      status: "QUEUED",
      progress_pct: 0,
      current_stage: "Initializing execution...",
      match_accuracy_pct: null,
      error_message: "",
      transport: "ws",
    },
  });

  const state: ProgressState =
    stateRecord.forRunId === runId
      ? stateRecord.data
      : {
          status: "QUEUED",
          progress_pct: 0,
          current_stage: "Initializing execution...",
          match_accuracy_pct: null,
          error_message: "",
          transport: "ws",
        };

  const [stopping, setStopping] = useState(false);

  useEffect(() => {
    if (!runId) return;
    notifyActiveRunsRefresh();
    let cancelled = false;
    let pollTimer: ReturnType<typeof setInterval> | null = null;
    let ws: WebSocket | null = null;

    const applyUpdate = (
      payload: Partial<ProgressState>,
      transport: "ws" | "poll"
    ) => {
      if (cancelled) return;
      const nextStatus = payload.status || "QUEUED";
      const nextPct = payload.progress_pct ?? 0;
      const nextAcc = payload.match_accuracy_pct ?? null;
      setStateRecord({
        forRunId: runId,
        data: {
          status: nextStatus,
          progress_pct: nextPct,
          current_stage: payload.current_stage || "Initializing execution...",
          match_accuracy_pct: nextAcc,
          error_message: payload.error_message || "",
          transport,
        },
      });

      if (["PASS", "FAIL", "ERROR", "CANCELLED"].includes(nextStatus)) {
        if (pollTimer) {
          clearInterval(pollTimer);
          pollTimer = null;
        }
        notifyActiveRunsRefresh();
        onCompleted?.({
          status: nextStatus,
          progress_pct: nextPct,
          match_accuracy_pct: nextAcc,
        });
      }
    };

    const startPollingFallback = () => {
      if (pollTimer || cancelled) return;
      const pollOnce = async () => {
        try {
          const res = await apiRequest<TestRunItem>(`/api/v1/runs/${runId}/status`);
          applyUpdate(res, "poll");
        } catch {
          // transient fetch failure handled on next tick
        }
      };
      void pollOnce();
      pollTimer = setInterval(() => {
        void pollOnce();
      }, 1000);
    };

    const token =
      typeof window !== "undefined" ? localStorage.getItem("teliv_token") : null;
    if (token && typeof WebSocket !== "undefined") {
      try {
        const wsBase = API_BASE_URL.replace(/^http/i, "ws");
        ws = new WebSocket(
          `${wsBase}/api/v1/runs/${runId}/ws?token=${encodeURIComponent(token)}`
        );
        ws.onmessage = (evt) => {
          try {
            const msg = JSON.parse(evt.data);
            applyUpdate(msg, "ws");
          } catch {
            // ignore malformed frame
          }
        };
        ws.onerror = () => {
          startPollingFallback();
        };
        ws.onclose = () => {
          startPollingFallback();
        };
      } catch {
        startPollingFallback();
      }
    } else {
      startPollingFallback();
    }

    // Immediate initial status fetch in case WS completes before mount
    void apiRequest<TestRunItem>(`/api/v1/runs/${runId}/status`)
      .then((res) => applyUpdate(res, ws ? "ws" : "poll"))
      .catch(() => {});

    return () => {
      cancelled = true;
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.close();
      }
      if (pollTimer) clearInterval(pollTimer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runId]);

  if (!runId) return null;

  const isTerminal = ["PASS", "FAIL", "ERROR", "CANCELLED"].includes(state.status);
  const stages = testType === "RECONCILIATION" ? RECON_STAGES : DQ_STAGES;

  async function handleStopExecution() {
    if (!runId || stopping) return;
    setStopping(true);
    try {
      const updated = await cancelTestRun(runId);
      setStateRecord((prev) => ({
        forRunId: runId,
        data: {
          ...(prev.forRunId === runId ? prev.data : state),
          status: updated.status,
          progress_pct: updated.progress_pct,
          current_stage: updated.current_stage,
          error_message: updated.error_message || "",
        },
      }));
      onCompleted?.({
        status: updated.status,
        progress_pct: updated.progress_pct,
        match_accuracy_pct: updated.match_accuracy_pct,
      });
    } catch {
      // ignore if already settled
    } finally {
      setStopping(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/75 p-4 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-label="Live Test Execution Progress"
    >
      <div className="glass-dense w-full max-w-xl p-6 space-y-5">
        {/* Header */}
        <div className="flex items-start justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-blue-600/80 to-violet-600/80 border border-white/15">
              {isTerminal ? (
                state.status === "PASS" ? (
                  <CheckCircle2 className="h-5 w-5 text-emerald-300" />
                ) : state.status === "FAIL" ? (
                  <AlertTriangle className="h-5 w-5 text-amber-300" />
                ) : state.status === "CANCELLED" ? (
                  <Ban className="h-5 w-5 text-slate-300" />
                ) : (
                  <XCircle className="h-5 w-5 text-rose-300" />
                )
              ) : (
                <Activity className="h-5 w-5 text-white animate-pulse" />
              )}
            </div>
            <div>
              <h3 className="font-[family-name:var(--font-space)] text-base font-bold text-white">
                {testCaseName || "Test Execution"}
              </h3>
              <p className="tabular-mono text-xs text-slate-400">Run ID: {runId}</p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <span className="inline-flex items-center gap-1 rounded-full border border-white/15 bg-slate-900/80 px-2.5 py-1 text-[11px] text-slate-300">
              <Radio className="h-3 w-3 text-blue-400" />
              {state.transport === "ws" ? "Live WebSocket" : "Status Poll"}
            </span>
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg p-1.5 text-slate-400 hover:bg-white/10 hover:text-white"
              aria-label="Close execution modal"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Glowing Progress Bar */}
        <div className="space-y-2">
          <div className="flex items-center justify-between text-xs">
            <span className="font-medium text-slate-200">{state.current_stage}</span>
            <span className="tabular-mono font-bold text-blue-300">{state.progress_pct}%</span>
          </div>
          <div className="h-3 w-full overflow-hidden rounded-full border border-white/10 bg-slate-900">
            <div
              className={`h-full rounded-full transition-all duration-300 ${
                state.status === "ERROR"
                  ? "bg-rose-500"
                  : state.status === "CANCELLED"
                  ? "bg-slate-400"
                  : state.status === "FAIL"
                  ? "bg-amber-500"
                  : state.status === "PASS"
                  ? "bg-emerald-500"
                  : "bg-gradient-to-r from-blue-500 via-indigo-500 to-violet-500 shadow-[0_0_16px_rgba(99,102,241,0.75)]"
              }`}
              style={{ width: `${Math.min(100, Math.max(4, state.progress_pct))}%` }}
            />
          </div>
        </div>

        {/* Step Checklist */}
        <div className="space-y-2 rounded-2xl border border-white/10 bg-slate-900/60 p-3.5">
          {stages.map((st) => {
            const done = state.progress_pct >= st.threshold || (isTerminal && state.status !== "ERROR");
            const active =
              !isTerminal &&
              !done &&
              state.progress_pct >= st.threshold - 15;
            return (
              <div key={st.threshold} className="flex items-center justify-between text-xs">
                <div className="flex items-center gap-2.5">
                  {done ? (
                    <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0" />
                  ) : active ? (
                    <Loader2 className="h-4 w-4 text-blue-400 animate-spin shrink-0" />
                  ) : (
                    <span className="h-4 w-4 rounded-full border border-white/20 shrink-0" />
                  )}
                  <span className={done ? "text-slate-100" : active ? "text-blue-200 font-medium" : "text-slate-400"}>
                    {st.label}
                  </span>
                </div>
                <span className="tabular-mono text-[11px] text-slate-400">{st.threshold}%</span>
              </div>
            );
          })}
        </div>

        {/* Active Controls: Stop Execution & Run in Background */}
        {!isTerminal && (
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-white/10 pt-4">
            <button
              type="button"
              disabled={stopping}
              onClick={() => void handleStopExecution()}
              className="inline-flex items-center gap-2 rounded-xl border border-rose-400/45 bg-rose-500/20 px-4 py-2 text-xs font-semibold text-rose-100 hover:bg-rose-500/30 disabled:opacity-60 transition"
            >
              <StopCircle className="h-4 w-4" />
              {stopping ? "Stopping..." : "Stop Execution"}
            </button>
            <button
              type="button"
              onClick={onClose}
              className="rounded-xl border border-white/15 bg-white/10 px-4 py-2 text-xs font-medium text-slate-200 hover:bg-white/15 transition"
            >
              Run in Background
            </button>
          </div>
        )}

        {/* Terminal Result Summary */}
        {isTerminal && (
          <div
            className={`rounded-2xl border p-4 flex flex-wrap items-center justify-between gap-3 ${
              state.status === "PASS"
                ? "border-emerald-400/35 bg-emerald-500/15"
                : state.status === "FAIL"
                ? "border-amber-400/35 bg-amber-500/15"
                : state.status === "CANCELLED"
                ? "border-slate-400/35 bg-slate-500/20"
                : "border-rose-400/35 bg-rose-500/15"
            }`}
          >
            <div>
              <div className="flex items-center gap-2">
                <span
                  className={`rounded-full px-2.5 py-0.5 text-xs font-bold ${
                    state.status === "PASS"
                      ? "bg-emerald-500/30 text-emerald-200"
                      : state.status === "FAIL"
                      ? "bg-amber-500/30 text-amber-200"
                      : state.status === "CANCELLED"
                      ? "bg-slate-500/40 text-slate-200"
                      : "bg-rose-500/30 text-rose-200"
                  }`}
                >
                  {state.status}
                </span>
                {state.match_accuracy_pct !== null && (
                  <span className="tabular-mono text-sm font-bold text-white">
                    {state.match_accuracy_pct.toFixed(2)}% Accuracy
                  </span>
                )}
              </div>
              {state.error_message && (
                <p className="mt-1.5 text-xs text-rose-200">{state.error_message}</p>
              )}
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={onClose}
                className="rounded-xl border border-white/15 bg-white/10 px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-white/15"
              >
                Close
              </button>
              <Link
                href={`/runs/${runId}`}
                className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-4 py-2 text-xs font-semibold text-white hover:opacity-95 transition"
              >
                View Report <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
