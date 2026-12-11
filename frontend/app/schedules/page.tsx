"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import React, { useCallback, useEffect, useState } from "react";
import { CalendarClock, Mail, Pencil, Plus, Trash2 } from "lucide-react";
import { AppShell } from "@/components/layout/AppShell";
import { ScheduleModal } from "@/components/schedules/ScheduleModal";
import { useAuth } from "@/contexts/AuthContext";
import { apiRequest, ScheduleItem, TestCaseItem, TestSuite } from "@/lib/api";

const WEEKDAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function formatCadence(s: ScheduleItem): string {
  if (s.frequency === "WEEKLY") {
    const day = s.day_of_week !== null && WEEKDAY_NAMES[s.day_of_week] ? WEEKDAY_NAMES[s.day_of_week] : "Mon";
    return `Weekly (${day}) at ${s.run_time} ${s.timezone}`;
  }
  const label = s.frequency === "ONCE" ? "Once" : "Daily";
  return `${label} at ${s.run_time} ${s.timezone}`;
}

export default function SchedulesPage() {
  const { user, activeProjectId, hasPermission } = useAuth();
  const [schedules, setSchedules] = useState<ScheduleItem[]>([]);
  const [testCases, setTestCases] = useState<TestCaseItem[]>([]);
  const [suites, setSuites] = useState<TestSuite[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [showModal, setShowModal] = useState(false);
  const [editing, setEditing] = useState<ScheduleItem | null>(null);

  const canSchedule = user?.is_superadmin || hasPermission("suites.schedule");

  const [refreshTick, setRefreshTick] = useState(0);

  const loadData = useCallback(() => {
    setRefreshTick((t) => t + 1);
  }, []);

  useEffect(() => {
    if (!user || !activeProjectId) return;
    let cancelled = false;
    async function fetchSchedules() {
      try {
        const [schedRes, tcRes, suiteRes] = await Promise.all([
          apiRequest<ScheduleItem[]>(`/api/v1/schedules?project_id=${activeProjectId}`),
          apiRequest<TestCaseItem[]>(`/api/v1/test-cases?project_id=${activeProjectId}`),
          apiRequest<TestSuite[]>(`/api/v1/suites?project_id=${activeProjectId}`),
        ]);
        if (!cancelled) {
          setSchedules(schedRes);
          setTestCases(tcRes);
          setSuites(suiteRes);
          setError("");
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to load schedules");
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }
    fetchSchedules();
    return () => {
      cancelled = true;
    };
  }, [user, activeProjectId, refreshTick]);

  async function handleToggle(s: ScheduleItem) {
    setError("");
    try {
      await apiRequest<ScheduleItem>(`/api/v1/schedules/${s.id}/toggle`, { method: "PATCH" });
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to toggle schedule");
    }
  }

  async function handleDelete(s: ScheduleItem) {
    setError("");
    try {
      await apiRequest(`/api/v1/schedules/${s.id}`, { method: "DELETE" });
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete schedule");
    }
  }

  return (
    <AppShell
      title="Schedules"
      subtitle="Automated Celery Beat cron triggers (Once, Daily, Weekly) with timezone precision."
      actions={
        canSchedule ? (
          <button
            type="button"
            onClick={() => {
              setEditing(null);
              setShowModal(true);
            }}
            className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-4 py-2 text-sm font-semibold text-white hover:brightness-110 transition"
          >
            <Plus className="h-4 w-4" /> New Schedule
          </button>
        ) : undefined
      }
    >
      {error && (
        <div className="rounded-2xl border border-rose-500/40 bg-rose-500/15 px-4 py-3 text-sm text-rose-200">
          {error}
        </div>
      )}

      <section className="glass-dense overflow-hidden">
        <div className="flex items-center justify-between border-b border-white/10 px-6 py-4">
          <div className="flex items-center gap-2.5">
            <CalendarClock className="h-5 w-5 text-blue-300" />
            <div>
              <h2 className="font-[family-name:var(--font-space)] text-base font-semibold text-white">
                Configured Project Schedules
              </h2>
              <p className="text-xs text-slate-300">
                Active schedules are evaluated every 60 seconds by Celery Beat.
              </p>
            </div>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-white/10 bg-white/[0.03] text-xs uppercase tracking-wider text-slate-300">
              <tr>
                <th className="px-5 py-3 font-semibold">Schedule Name</th>
                <th className="px-5 py-3 font-semibold">Target</th>
                <th className="px-5 py-3 font-semibold">Cadence</th>
                <th className="px-5 py-3 font-semibold">Next Run</th>
                <th className="px-5 py-3 font-semibold">Last Run</th>
                <th className="px-5 py-3 font-semibold">Alerts</th>
                <th className="px-5 py-3 font-semibold">Active</th>
                {canSchedule && <th className="px-5 py-3 text-right font-semibold">Actions</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-white/10">
              {loading ? (
                <tr>
                  <td colSpan={canSchedule ? 8 : 7} className="px-6 py-8 text-center text-xs text-slate-400">
                    Loading schedules...
                  </td>
                </tr>
              ) : schedules.length === 0 ? (
                <tr>
                  <td colSpan={canSchedule ? 8 : 7} className="px-6 py-10 text-center text-xs text-slate-400">
                    No schedules configured for this project yet.
                  </td>
                </tr>
              ) : (
                schedules.map((s) => (
                  <tr key={s.id} className="hover:bg-white/[0.04] transition">
                    <td className="px-5 py-3.5 font-medium text-white">{s.name}</td>
                    <td className="px-5 py-3.5">
                      <div className="flex items-center gap-2">
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                            s.target_type === "TEST_SUITE"
                              ? "border border-violet-400/35 bg-violet-500/20 text-violet-200"
                              : "border border-blue-400/35 bg-blue-500/20 text-blue-200"
                          }`}
                        >
                          {s.target_type === "TEST_SUITE" ? "Suite" : "Job"}
                        </span>
                        <span className="text-xs text-slate-200">{s.target_name || s.target_id.slice(0, 8)}</span>
                      </div>
                    </td>
                    <td className="px-5 py-3.5 text-xs text-slate-200">{formatCadence(s)}</td>
                    <td className="px-5 py-3.5 tabular-mono text-xs text-blue-200">
                      {s.next_run_at ? new Date(s.next_run_at).toLocaleString() : "—"}
                    </td>
                    <td className="px-5 py-3.5 tabular-mono text-xs text-slate-400">
                      {s.last_run_at ? new Date(s.last_run_at).toLocaleString() : "Never"}
                    </td>
                    <td className="px-5 py-3.5">
                      {s.notification_emails_json.length > 0 ? (
                        <span className="inline-flex items-center gap-1 rounded-full border border-white/15 bg-white/10 px-2 py-0.5 text-[11px] text-slate-200">
                          <Mail className="h-3 w-3 text-blue-300" /> {s.notification_emails_json.length}
                        </span>
                      ) : (
                        <span className="text-xs text-slate-500">—</span>
                      )}
                    </td>
                    <td className="px-5 py-3.5">
                      <button
                        type="button"
                        role="switch"
                        aria-checked={s.is_active}
                        disabled={!canSchedule}
                        onClick={() => handleToggle(s)}
                        className={`relative h-5 w-10 rounded-full transition disabled:opacity-50 ${
                          s.is_active ? "bg-emerald-500" : "bg-slate-700"
                        }`}
                        title={s.is_active ? "Active (click to pause)" : "Paused (click to resume)"}
                      >
                        <span
                          className={`absolute top-0.5 left-0.5 h-4 w-4 rounded-full bg-white transition ${
                            s.is_active ? "translate-x-5" : "translate-x-0"
                          }`}
                        />
                      </button>
                    </td>
                    {canSchedule && (
                      <td className="px-5 py-3.5 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => {
                              setEditing(s);
                              setShowModal(true);
                            }}
                            className="rounded-lg border border-white/10 bg-white/5 p-1.5 text-slate-300 hover:bg-white/10 hover:text-white transition"
                            title="Edit schedule"
                          >
                            <Pencil className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => handleDelete(s)}
                            className="rounded-lg border border-white/10 bg-white/5 p-1.5 text-rose-300 hover:bg-rose-500/20 transition"
                            title="Delete schedule"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </td>
                    )}
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      {showModal && activeProjectId && (
        <ScheduleModal
          projectId={activeProjectId}
          testCases={testCases}
          suites={suites}
          editingSchedule={editing}
          onClose={() => setShowModal(false)}
          onSaved={() => {
            setShowModal(false);
            loadData();
          }}
        />
      )}
    </AppShell>
  );
}
