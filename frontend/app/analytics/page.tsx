"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import React, { useEffect, useState } from "react";
import { Activity, BarChart3, Filter, Globe, Users } from "lucide-react";
import { AppShell } from "@/components/layout/AppShell";
import { useAuth } from "@/contexts/AuthContext";
import { AnalyticsSummary, apiRequest, AuditLogItem } from "@/lib/api";

export default function AnalyticsPage() {
  const { user, activeProjectId, activeProject } = useAuth();
  const [globalScope, setGlobalScope] = useState(false);
  const [actionFilter, setActionFilter] = useState("");
  const [summary, setSummary] = useState<AnalyticsSummary | null>(null);
  const [logs, setLogs] = useState<AuditLogItem[]>([]);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!user) return;
    if (!globalScope && !activeProjectId) return;
    let cancelled = false;
    async function load() {
      setError("");
      const scopeQuery = globalScope ? "" : `project_id=${activeProjectId}`;
      const actionQuery = actionFilter ? `action=${encodeURIComponent(actionFilter)}` : "";
      const qs = [scopeQuery, actionQuery].filter(Boolean).join("&");
      try {
        const [sumRes, logRes] = await Promise.all([
          apiRequest<AnalyticsSummary>(
            `/api/v1/analytics/summary${scopeQuery ? `?${scopeQuery}` : ""}`
          ),
          apiRequest<{ total: number; items: AuditLogItem[] }>(
            `/api/v1/analytics/audit-logs${qs ? `?${qs}` : ""}`
          ),
        ]);
        if (!cancelled) {
          setSummary(sumRes);
          setLogs(logRes.items);
          setTotal(logRes.total);
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to load analytics");
        }
      }
    }
    load();
    return () => {
      cancelled = true;
    };
  }, [user, activeProjectId, globalScope, actionFilter]);

  const maxUserEvents = Math.max(
    1,
    ...(summary?.user_activity.map((u) => u.events) || [1])
  );
  const maxDayEvents = Math.max(
    1,
    ...(summary?.timeline.map((t) => t.events) || [1])
  );
  const actionOptions = Object.keys(summary?.action_breakdown || {});

  return (
    <AppShell
      title="Usage & Analytics"
      subtitle={
        globalScope
          ? "Global cross-project governance & user activity ledger"
          : `Audit trail & activity metrics scoped to ${activeProject?.name || "Active Project"}`
      }
      actions={
        user?.is_superadmin && (
          <button
            type="button"
            onClick={() => setGlobalScope((v) => !v)}
            className={`inline-flex items-center gap-2 rounded-xl border px-3.5 py-2 text-xs font-semibold transition ${
              globalScope
                ? "border-violet-400/50 bg-violet-600/30 text-white"
                : "border-white/15 bg-slate-950/70 text-slate-200 hover:bg-white/10"
            }`}
          >
            <Globe className="h-3.5 w-3.5" />
            {globalScope ? "Showing Global Scope" : "Switch to Global Scope"}
          </button>
        )
      }
    >
      {error && (
        <div className="rounded-2xl border border-rose-500/40 bg-rose-500/15 px-4 py-3 text-sm text-rose-200">
          {error}
        </div>
      )}

      {/* Top Metrics */}
      <section className="grid gap-4 sm:grid-cols-3">
        <div className="glass-surface p-5">
          <div className="flex items-center justify-between text-xs font-medium text-slate-300">
            <span>Total Audited Events</span>
            <Activity className="h-4 w-4 text-blue-400" />
          </div>
          <p className="mt-3 tabular-mono text-3xl font-bold text-white">
            {summary?.total_events ?? 0}
          </p>
        </div>

        <div className="glass-surface p-5">
          <div className="flex items-center justify-between text-xs font-medium text-slate-300">
            <span>Active Actors</span>
            <Users className="h-4 w-4 text-violet-400" />
          </div>
          <p className="mt-3 tabular-mono text-3xl font-bold text-white">
            {summary?.active_users ?? 0}
          </p>
        </div>

        <div className="glass-surface p-5">
          <div className="flex items-center justify-between text-xs font-medium text-slate-300">
            <span>Distinct Action Types</span>
            <BarChart3 className="h-4 w-4 text-emerald-400" />
          </div>
          <p className="mt-3 tabular-mono text-3xl font-bold text-white">
            {actionOptions.length}
          </p>
        </div>
      </section>

      {/* Activity Charts */}
      <section className="grid gap-5 lg:grid-cols-2">
        <div className="glass-surface p-6">
          <h2 className="font-[family-name:var(--font-space)] text-base font-semibold text-white">
            Activity by User
          </h2>
          <p className="mt-0.5 text-xs text-slate-300">Events recorded per actor</p>
          <div className="mt-5 space-y-3">
            {(summary?.user_activity || []).length === 0 ? (
              <p className="text-sm text-slate-400">No user activity recorded yet.</p>
            ) : (
              summary?.user_activity.map((item) => (
                <div key={item.email} className="space-y-1">
                  <div className="flex items-center justify-between text-xs">
                    <span className="truncate font-medium text-slate-200">{item.email}</span>
                    <span className="tabular-mono text-slate-300">{item.events}</span>
                  </div>
                  <div className="h-2 overflow-hidden rounded-full bg-slate-950/80">
                    <div
                      className="h-full rounded-full bg-gradient-to-r from-blue-500 to-violet-500"
                      style={{ width: `${Math.max(6, (item.events / maxUserEvents) * 100)}%` }}
                    />
                  </div>
                </div>
              ))
            )}
          </div>
        </div>

        <div className="glass-surface p-6">
          <h2 className="font-[family-name:var(--font-space)] text-base font-semibold text-white">
            Daily Activity Timeline
          </h2>
          <p className="mt-0.5 text-xs text-slate-300">Events grouped by UTC date</p>
          <div className="mt-5 space-y-3">
            {(summary?.timeline || []).length === 0 ? (
              <p className="text-sm text-slate-400">No timeline buckets yet.</p>
            ) : (
              summary?.timeline.map((bucket) => (
                <div key={bucket.date} className="space-y-1">
                  <div className="flex items-center justify-between text-xs">
                    <span className="tabular-mono text-slate-200">{bucket.date}</span>
                    <span className="tabular-mono text-slate-300">{bucket.events}</span>
                  </div>
                  <div className="h-2 overflow-hidden rounded-full bg-slate-950/80">
                    <div
                      className="h-full rounded-full bg-gradient-to-r from-violet-500 to-blue-400"
                      style={{ width: `${Math.max(6, (bucket.events / maxDayEvents) * 100)}%` }}
                    />
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </section>

      {/* High-Contrast Audit Ledger */}
      <section className="glass-dense overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/10 px-6 py-4">
          <div>
            <h2 className="font-[family-name:var(--font-space)] text-base font-semibold text-white">
              Audit Ledger ({total})
            </h2>
            <p className="text-xs text-slate-300">
              All credentials and tokens are scrubbed prior to persistence
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Filter className="h-4 w-4 text-slate-400" />
            <select
              aria-label="Filter by action"
              value={actionFilter}
              onChange={(e) => setActionFilter(e.target.value)}
              className="rounded-xl border border-white/15 bg-slate-900 px-3 py-1.5 text-xs text-white focus:border-blue-400 focus:outline-none"
            >
              <option value="">All Actions</option>
              {actionOptions.map((act) => (
                <option key={act} value={act}>
                  {act}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-white/10 bg-white/[0.03] text-xs uppercase tracking-wider text-slate-300">
              <tr>
                <th className="px-6 py-3 font-semibold">Timestamp</th>
                <th className="px-6 py-3 font-semibold">Actor</th>
                <th className="px-6 py-3 font-semibold">Action</th>
                <th className="px-6 py-3 font-semibold">Resource</th>
                <th className="px-6 py-3 font-semibold">Details</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/10">
              {logs.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-6 py-8 text-center text-sm text-slate-400">
                    No matching audit records found.
                  </td>
                </tr>
              ) : (
                logs.map((log) => (
                  <tr key={log.id} className="hover:bg-white/[0.04] transition">
                    <td className="whitespace-nowrap px-6 py-3.5 tabular-mono text-xs text-slate-300">
                      {new Date(log.created_at).toLocaleString()}
                    </td>
                    <td className="px-6 py-3.5 text-sm text-white">{log.actor_email || "system"}</td>
                    <td className="px-6 py-3.5">
                      <span className="rounded-full border border-violet-400/35 bg-violet-500/15 px-2.5 py-0.5 tabular-mono text-[11px] font-medium text-violet-200">
                        {log.action}
                      </span>
                    </td>
                    <td className="px-6 py-3.5 tabular-mono text-xs text-slate-300">
                      {log.resource_type}
                    </td>
                    <td className="max-w-md truncate px-6 py-3.5 tabular-mono text-xs text-slate-300">
                      {JSON.stringify(log.details)}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
    </AppShell>
  );
}
