"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowRight,
  Ban,
  CheckCircle2,
  Clock,
  Loader2,
  Radio,
  SkipForward,
  StopCircle,
  X,
  XCircle,
} from "lucide-react";
import { API_BASE_URL, apiRequest, cancelSuiteRun, notifyActiveRunsRefresh, SuiteRunItem } from "@/lib/api";

interface SuiteLivePayload {
  suite_run_id: string;
  status: string;
  execution_mode: string;
  total_tests: number;
  passed_tests: number;
  failed_tests: number;
  skipped_tests: number;
  completed_tests: number;
  items: {
    test_run_id: string;
    test_case_id: string;
    test_case_name: string;
    status: string;
    progress_pct: number;
    match_accuracy_pct: number | null;
  }[];
}

function StatusPill({ status }: { status: string }) {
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
  if (status === "CANCELLED") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-slate-400/35 bg-slate-500/20 px-2.5 py-0.5 text-[11px] font-semibold text-slate-200">
        <Ban className="h-3 w-3" /> CANCELLED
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
  if (status === "RUNNING") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-blue-400/35 bg-blue-500/20 px-2.5 py-0.5 text-[11px] font-semibold text-blue-200">
        <Loader2 className="h-3 w-3 animate-spin" /> RUNNING
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-white/15 bg-white/10 px-2.5 py-0.5 text-[11px] font-semibold text-slate-300">
      <Clock className="h-3 w-3" /> {status}
    </span>
  );
}

export function SuiteProgressModal({
  suiteRunId,
  suiteName,
  onClose,
  onCompleted,
}: {
  suiteRunId: string | null;
  suiteName: string;
  onClose: () => void;
  onCompleted?: () => void;
}) {
  const [stateRecord, setStateRecord] = useState<{
    forId: string | null;
    payload: SuiteLivePayload | null;
  }>({ forId: null, payload: null });
  const [transport, setTransport] = useState<"ws" | "poll">("poll");
  const [stopping, setStopping] = useState(false);

  const state = stateRecord.forId === suiteRunId ? stateRecord.payload : null;

  useEffect(() => {
    if (!suiteRunId) return;
    notifyActiveRunsRefresh();
    let active = true;
    let ws: WebSocket | null = null;
    let pollTimer: ReturnType<typeof setInterval> | null = null;
    let notified = false;

    const handleSnapshot = (snap: SuiteLivePayload) => {
      if (!active) return;
      setStateRecord({ forId: suiteRunId, payload: snap });
      if (["PASS", "FAIL", "ERROR", "CANCELLED"].includes(snap.status) && !notified) {
        notified = true;
        notifyActiveRunsRefresh();
        onCompleted?.();
      }
    };

    async function fetchOnce() {
      try {
        const res = await apiRequest<SuiteRunItem>(`/api/v1/suites/runs/${suiteRunId}`);
        handleSnapshot({
          suite_run_id: res.id,
          status: res.status,
          execution_mode: res.execution_mode,
          total_tests: res.total_tests,
          passed_tests: res.passed_tests,
          failed_tests: res.failed_tests,
          skipped_tests: res.skipped_tests,
          completed_tests: res.passed_tests + res.failed_tests + res.skipped_tests,
          items: res.test_runs.map((tr) => ({
            test_run_id: tr.id,
            test_case_id: tr.test_case_id,
            test_case_name: tr.test_case_name,
            status: tr.status,
            progress_pct: tr.progress_pct,
            match_accuracy_pct: tr.match_accuracy_pct,
          })),
        });
      } catch {
        // ignore transient poll errors
      }
    }

    fetchOnce();
    pollTimer = setInterval(fetchOnce, 1200);

    const token = typeof window !== "undefined" ? localStorage.getItem("teliv_token") : null;
    if (token) {
      try {
        const wsBase = API_BASE_URL.replace(/^http/i, "ws");
        ws = new WebSocket(`${wsBase}/api/v1/suites/runs/${suiteRunId}/ws?token=${encodeURIComponent(token)}`);
        ws.onopen = () => active && setTransport("ws");
        ws.onmessage = (evt) => {
          try {
            handleSnapshot(JSON.parse(evt.data) as SuiteLivePayload);
          } catch {
            // ignore
          }
        };
      } catch {
        // fallback polling stays active
      }
    }

    return () => {
      active = false;
      if (pollTimer) clearInterval(pollTimer);
      if (ws && ws.readyState < 2) ws.close();
    };
  }, [suiteRunId, onCompleted]);

  if (!suiteRunId) return null;

  const total = state?.total_tests || 0;
  const done = state?.completed_tests || 0;
  const pct = total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0;
  const isTerminal = state ? ["PASS", "FAIL", "ERROR", "CANCELLED"].includes(state.status) : false;

  async function handleStopSuite() {
    if (!suiteRunId || stopping) return;
    setStopping(true);
    try {
      const res = await cancelSuiteRun(suiteRunId);
      setStateRecord({
        forId: suiteRunId,
        payload: {
          suite_run_id: res.id,
          status: res.status,
          execution_mode: res.execution_mode,
          total_tests: res.total_tests,
          passed_tests: res.passed_tests,
          failed_tests: res.failed_tests,
          skipped_tests: res.skipped_tests,
          completed_tests: res.passed_tests + res.failed_tests + res.skipped_tests,
          items: res.test_runs.map((tr) => ({
            test_run_id: tr.id,
            test_case_id: tr.test_case_id,
            test_case_name: tr.test_case_name,
            status: tr.status,
            progress_pct: tr.progress_pct,
            match_accuracy_pct: tr.match_accuracy_pct,
          })),
        },
      });
      onCompleted?.();
    } catch {
      // ignore if already settled
    } finally {
      setStopping(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/75 p-4 backdrop-blur-md">
      <div className="glass-surface w-full max-w-2xl p-6 shadow-2xl">
        <div className="flex items-start justify-between gap-4 border-b border-white/10 pb-4">
          <div>
            <div className="flex items-center gap-2">
              <span className="inline-flex items-center gap-1 rounded-full border border-blue-400/30 bg-blue-500/15 px-2 py-0.5 text-[10px] font-semibold text-blue-200">
                <Radio className="h-3 w-3" /> {transport === "ws" ? "Live WebSocket" : "Live Sync"}
              </span>
              <StatusPill status={state?.status || "QUEUED"} />
            </div>
            <h2 className="mt-2 font-[family-name:var(--font-space)] text-lg font-bold text-white">{suiteName}</h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl border border-white/10 bg-white/5 p-2 text-slate-300 hover:bg-white/10 hover:text-white"
            aria-label="Run in background"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Overall Suite Progress Bar */}
        <div className="mt-5">
          <div className="flex items-center justify-between text-xs text-slate-300">
            <span>
              Suite Progress ({done} / {total} tests settled)
            </span>
            <span className="tabular-mono font-semibold text-white">{pct}%</span>
          </div>
          <div className="mt-2 h-2.5 w-full overflow-hidden rounded-full bg-white/10">
            <div
              className={`h-full rounded-full transition-all duration-300 ${
                state?.status === "CANCELLED"
                  ? "bg-slate-400"
                  : state?.status === "FAIL" || state?.status === "ERROR"
                  ? "bg-gradient-to-r from-rose-500 to-amber-500"
                  : "bg-gradient-to-r from-blue-500 to-violet-500"
              }`}
              style={{ width: `${pct}%` }}
            />
          </div>
        </div>

        {/* Ordered Child Runs */}
        <div className="mt-5 max-h-72 overflow-y-auto rounded-2xl border border-white/15 bg-slate-950/80 divide-y divide-white/10">
          {!state ? (
            <div className="flex items-center gap-2.5 px-4 py-4 text-xs text-slate-300">
              <Loader2 className="h-4 w-4 animate-spin text-blue-300" />
              <span>Initializing suite execution (0%)...</span>
            </div>
          ) : null}
          {(state?.items || []).map((item, idx) => (
            <div key={item.test_run_id} className="flex items-center justify-between gap-3 px-4 py-3">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="tabular-mono text-xs text-slate-400">#{idx + 1}</span>
                  <span className="truncate text-sm font-medium text-white">{item.test_case_name}</span>
                </div>
                {item.match_accuracy_pct !== null && (
                  <p className="mt-0.5 tabular-mono text-[11px] text-slate-400">
                    Accuracy: {item.match_accuracy_pct.toFixed(2)}%
                  </p>
                )}
              </div>
              <div className="flex items-center gap-3 shrink-0">
                <StatusPill status={item.status} />
                {["PASS", "FAIL", "ERROR"].includes(item.status) && (
                  <Link
                    href={`/runs/${item.test_run_id}`}
                    className="inline-flex items-center gap-1 text-blue-300 hover:text-white transition"
                  >
                    Report <ArrowRight className="h-3 w-3" />
                  </Link>
                )}
              </div>
            </div>
          ))}
        </div>

        <div className="mt-5 flex items-center justify-between gap-3">
          {!isTerminal ? (
            <button
              type="button"
              disabled={stopping}
              onClick={() => void handleStopSuite()}
              className="inline-flex items-center gap-2 rounded-xl border border-rose-400/45 bg-rose-500/20 px-4 py-2 text-xs font-semibold text-rose-100 hover:bg-rose-500/30 disabled:opacity-60 transition"
            >
              <StopCircle className="h-4 w-4" />
              {stopping ? "Stopping..." : "Stop Execution"}
            </button>
          ) : (
            <span />
          )}
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-5 py-2 text-xs font-semibold text-white hover:brightness-110 transition"
          >
            {isTerminal ? "Done" : "Run in Background"}
          </button>
        </div>
      </div>
    </div>
  );
}
