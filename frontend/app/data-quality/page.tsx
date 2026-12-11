"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  ArrowLeft,
  CheckCircle2,
  Copy,
  Pencil,
  Play,
  Plus,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import { AppShell } from "@/components/layout/AppShell";
import { AlmAndScheduleCard } from "@/components/wizard/AlmAndScheduleCard";
import { DatasetSelectorPanel } from "@/components/wizard/DatasetSelectorPanel";
import { LiveExecutionModal } from "@/components/wizard/LiveExecutionModal";
import { useAuth } from "@/contexts/AuthContext";
import {
  AlmConfigJson,
  apiRequest,
  ColumnMeta,
  ConnectionItem,
  DatasetConfigJson,
  DqRuleItem,
  DqRuleType,
  ScheduleConfigJson,
  TestCaseItem,
  TestRunItem,
} from "@/lib/api";

const RULE_CATALOG: { type: DqRuleType; label: string; needsColumn: boolean; description: string }[] = [
  { type: "NOT_NULL", label: "Not Null", needsColumn: true, description: "Reject null or blank strings" },
  { type: "UNIQUE", label: "Unique Key", needsColumn: true, description: "Detect duplicate values in column" },
  { type: "REGEX", label: "Regex Pattern", needsColumn: true, description: "Match DuckDB regexp_matches()" },
  { type: "MIN_MAX_RANGE", label: "Min / Max Range", needsColumn: true, description: "Enforce numeric bounds" },
  { type: "ACCEPTED_VALUES", label: "Accepted Values", needsColumn: true, description: "Allow only listed domain values" },
  { type: "ROW_COUNT_THRESHOLD", label: "Row Count Threshold", needsColumn: false, description: "Enforce min/max total rows" },
  { type: "CUSTOM_SQL_ASSERTION", label: "Custom SQL Assertion", needsColumn: false, description: "Sandboxed SQL predicate per row" },
];

const DEFAULT_SCHEDULE: ScheduleConfigJson = {
  frequency: "NONE",
  time: "",
  day_of_week: "",
  timezone: "UTC",
};

function makeEmptyRule(idx: number, defaultCol = ""): DqRuleItem {
  return {
    id: `rule_${Date.now().toString(36)}_${idx}`,
    name: `Check ${idx + 1}`,
    rule_type: "NOT_NULL",
    column: defaultCol,
    params: { treat_empty_as_null: true },
  };
}

export default function DataQualityPage() {
  const { user, activeProjectId, activeProject, hasPermission } = useAuth();
  const canCrud = Boolean(user?.is_superadmin) || hasPermission("tests.crud");
  const canExecute = Boolean(user?.is_superadmin) || hasPermission("tests.execute");

  const [mode, setMode] = useState<"list" | "builder">("list");
  const [testCases, setTestCases] = useState<TestCaseItem[]>([]);
  const [runs, setRuns] = useState<TestRunItem[]>([]);
  const [connections, setConnections] = useState<ConnectionItem[]>([]);
  const [loadingList, setLoadingList] = useState(false);
  const [pageError, setPageError] = useState("");

  // Builder state
  const [editingId, setEditingId] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [sourceConnId, setSourceConnId] = useState("");
  const [sourceCfg, setSourceCfg] = useState<DatasetConfigJson>({ filters: {} });
  const [columns, setColumns] = useState<ColumnMeta[]>([]);
  const [rules, setRules] = useState<DqRuleItem[]>([]);
  const [almConfig, setAlmConfig] = useState<AlmConfigJson>({});
  const [emails, setEmails] = useState<string[]>([]);
  const [scheduleConfig, setScheduleConfig] = useState<ScheduleConfigJson>(DEFAULT_SCHEDULE);
  const [builderErr, setBuilderErr] = useState("");
  const [saving, setSaving] = useState(false);
  const [startingRunId, setStartingRunId] = useState<string | null>(null);

  // Live run modal
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [activeRunName, setActiveRunName] = useState("");

  const loadWorkspaceData = useCallback(async () => {
    if (!user || !activeProjectId) return;
    setLoadingList(true);
    setPageError("");
    try {
      const [tcList, connList, runList] = await Promise.all([
        apiRequest<TestCaseItem[]>(`/api/v1/test-cases?project_id=${activeProjectId}`),
        apiRequest<ConnectionItem[]>(`/api/v1/connections?project_id=${activeProjectId}`),
        apiRequest<TestRunItem[]>(`/api/v1/runs?project_id=${activeProjectId}&limit=100`),
      ]);
      setTestCases(tcList.filter((tc) => tc.test_type === "DATA_QUALITY"));
      setConnections(connList);
      setRuns(runList);
    } catch (err) {
      setPageError(err instanceof Error ? err.message : "Failed to load Data Quality Hub");
    } finally {
      setLoadingList(false);
    }
  }, [user, activeProjectId]);

  useEffect(() => {
    let cancelled = false;
    async function init() {
      await Promise.resolve();
      if (!cancelled) await loadWorkspaceData();
    }
    void init();
    return () => {
      cancelled = true;
    };
  }, [loadWorkspaceData]);

  const datasetConnections = useMemo(
    () => connections.filter((c) => c.category !== "external_tools"),
    [connections]
  );

  const connNameMap = useMemo(
    () => Object.fromEntries(connections.map((c) => [c.id, c.name])),
    [connections]
  );

  const latestRunByCase = useMemo(() => {
    const map: Record<string, TestRunItem> = {};
    for (const r of runs) {
      if (!map[r.test_case_id]) map[r.test_case_id] = r;
    }
    return map;
  }, [runs]);

  function openNewBuilder() {
    setEditingId(null);
    setName("");
    setDescription("");
    setSourceConnId("");
    setSourceCfg({ filters: {} });
    setColumns([]);
    setRules([makeEmptyRule(0)]);
    setAlmConfig({});
    setEmails(activeProject?.default_alert_emails || []);
    setScheduleConfig({ ...DEFAULT_SCHEDULE });
    setBuilderErr("");
    setMode("builder");
  }

  function hydrateFromTestCase(tc: TestCaseItem, duplicate = false) {
    setEditingId(duplicate ? null : tc.id);
    setName(duplicate ? `${tc.name} (Copy)` : tc.name);
    setDescription(tc.description);
    setSourceConnId(tc.source_connection_id);
    setSourceCfg(tc.source_config_json || { filters: {} });
    setRules(tc.dq_rules_json?.length ? tc.dq_rules_json : [makeEmptyRule(0)]);
    setAlmConfig(tc.alm_config_json || {});
    setEmails(tc.notification_emails_json || []);
    setScheduleConfig(tc.schedule_config_json || { ...DEFAULT_SCHEDULE });
    setBuilderErr("");
    setMode("builder");
  }

  const handleColumnsLoaded = useCallback((cols: ColumnMeta[]) => {
    setColumns(cols);
    if (cols.length > 0) {
      setRules((prev) =>
        prev.map((r) =>
          !r.column && r.rule_type !== "ROW_COUNT_THRESHOLD" && r.rule_type !== "CUSTOM_SQL_ASSERTION"
            ? { ...r, column: cols[0].name }
            : r
        )
      );
    }
  }, []);

  function addRule() {
    setRules((prev) => [...prev, makeEmptyRule(prev.length, columns[0]?.name || "")]);
  }

  function updateRule(idx: number, patch: Partial<DqRuleItem>) {
    setRules((prev) => prev.map((r, i) => (i === idx ? { ...r, ...patch } : r)));
  }

  function changeRuleType(idx: number, nextType: DqRuleType) {
    const defaultCol = columns[0]?.name || "";
    const defaultParams: Record<string, unknown> =
      nextType === "NOT_NULL"
        ? { treat_empty_as_null: true }
        : nextType === "REGEX"
        ? { pattern: "^[A-Za-z0-9_-]+$", allow_null: false }
        : nextType === "MIN_MAX_RANGE"
        ? { min: 0, max: 1000000, allow_null: false }
        : nextType === "ACCEPTED_VALUES"
        ? { values: ["ACTIVE", "PENDING"], allow_null: false }
        : nextType === "ROW_COUNT_THRESHOLD"
        ? { min_rows: 1, max_rows: null }
        : nextType === "CUSTOM_SQL_ASSERTION"
        ? { expression: defaultCol ? `"${defaultCol}" IS NOT NULL` : "" }
        : {};
    updateRule(idx, {
      rule_type: nextType,
      column: nextType === "ROW_COUNT_THRESHOLD" || nextType === "CUSTOM_SQL_ASSERTION" ? "" : (rules[idx].column || defaultCol),
      params: defaultParams,
    });
  }

  function removeRule(idx: number) {
    setRules((prev) => prev.filter((_, i) => i !== idx));
  }

  async function saveCheck(runAfterSave: boolean) {
    if (!activeProjectId) return;
    setBuilderErr("");
    if (!name.trim() || name.trim().length < 2) {
      setBuilderErr("Enter a Data Quality check name (at least 2 characters).");
      return;
    }
    if (!sourceConnId) {
      setBuilderErr("Select a Source Data Source.");
      return;
    }
    if (rules.length === 0) {
      setBuilderErr("Add at least one Data Quality rule.");
      return;
    }

    for (const rule of rules) {
      const meta = RULE_CATALOG.find((r) => r.type === rule.rule_type);
      if (meta?.needsColumn && !rule.column?.trim()) {
        setBuilderErr(`Rule "${rule.name}" (${rule.rule_type}) requires a column.`);
        return;
      }
      if (rule.rule_type === "REGEX" && !String(rule.params?.pattern || "").trim()) {
        setBuilderErr(`Rule "${rule.name}" requires a regex pattern.`);
        return;
      }
      if (rule.rule_type === "CUSTOM_SQL_ASSERTION" && !String(rule.params?.expression || "").trim()) {
        setBuilderErr(`Rule "${rule.name}" requires a SQL boolean assertion expression.`);
        return;
      }
      if (rule.rule_type === "ACCEPTED_VALUES" && (!Array.isArray(rule.params?.values) || (rule.params.values as string[]).length === 0)) {
        setBuilderErr(`Rule "${rule.name}" requires at least one accepted value.`);
        return;
      }
    }

    setSaving(true);
    try {
      const payload = {
        project_id: activeProjectId,
        name: name.trim(),
        description: description.trim(),
        test_type: "DATA_QUALITY",
        source_connection_id: sourceConnId,
        source_config_json: sourceCfg,
        target_connection_id: null,
        target_config_json: {},
        column_mappings_json: [],
        primary_keys_json: [],
        validations_json: {},
        dq_rules_json: rules,
        alm_config_json: almConfig,
        notification_emails_json: emails,
        schedule_config_json: scheduleConfig,
      };

      const saved = editingId
        ? await apiRequest<TestCaseItem>(`/api/v1/test-cases/${editingId}`, {
            method: "PATCH",
            body: JSON.stringify(payload),
          })
        : await apiRequest<TestCaseItem>("/api/v1/test-cases", {
            method: "POST",
            body: JSON.stringify(payload),
          });

      if (runAfterSave && canExecute) {
        const triggered = await apiRequest<TestRunItem>(`/api/v1/runs/trigger/${saved.id}`, {
          method: "POST",
        });
        setActiveRunName(saved.name);
        setActiveRunId(triggered.id);
        setMode("list");
        void loadWorkspaceData();
      } else {
        await loadWorkspaceData();
        setMode("list");
      }
    } catch (err) {
      setBuilderErr(err instanceof Error ? err.message : "Failed to save DQ check");
    } finally {
      setSaving(false);
    }
  }

  async function handleRunNow(tc: TestCaseItem) {
    if (startingRunId === tc.id) return;
    setPageError("");
    setStartingRunId(tc.id);
    try {
      const triggered = await apiRequest<TestRunItem>(`/api/v1/runs/trigger/${tc.id}`, {
        method: "POST",
      });
      setActiveRunName(tc.name);
      setActiveRunId(triggered.id);
    } catch (err) {
      setPageError(err instanceof Error ? err.message : "Failed to trigger DQ run");
    } finally {
      setStartingRunId(null);
    }
  }

  async function handleDelete(tc: TestCaseItem) {
    if (!confirm(`Delete Data Quality check "${tc.name}"?`)) return;
    try {
      await apiRequest(`/api/v1/test-cases/${tc.id}`, { method: "DELETE" });
      await loadWorkspaceData();
    } catch (err) {
      setPageError(err instanceof Error ? err.message : "Failed to delete check");
    }
  }

  return (
    <AppShell
      title="Data Quality"
      subtitle={`Vectorized single-source DuckDB & ADBC assertion suites${activeProject ? ` · ${activeProject.name}` : ""}`}
      actions={
        mode === "list" && canCrud ? (
          <button
            type="button"
            onClick={openNewBuilder}
            className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-4 py-2.5 text-sm font-semibold text-white shadow-lg shadow-blue-900/35 hover:opacity-95 transition"
          >
            <Plus className="h-4 w-4" />
            New DQ Check
          </button>
        ) : mode === "builder" ? (
          <button
            type="button"
            onClick={() => setMode("list")}
            className="inline-flex items-center gap-2 rounded-xl border border-white/15 bg-white/10 px-4 py-2 text-xs font-medium text-slate-100 hover:bg-white/15 transition"
          >
            <ArrowLeft className="h-4 w-4" />
            Back to List
          </button>
        ) : undefined
      }
    >
      {pageError && (
        <div className="mb-4 rounded-2xl border border-rose-400/35 bg-rose-500/15 px-4 py-3 text-sm text-rose-100">
          {pageError}
        </div>
      )}

      {mode === "list" ? (
        <div className="space-y-4">
          {loadingList ? (
            <div className="glass-surface p-8 text-sm text-slate-300">Loading Data Quality checks...</div>
          ) : testCases.length === 0 ? (
            <div className="glass-surface p-10 text-center space-y-3">
              <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-violet-500/15 border border-violet-400/30">
                <CheckCircle2 className="h-6 w-6 text-violet-300" />
              </div>
              <h2 className="font-[family-name:var(--font-space)] text-lg font-bold text-white">
                No Data Quality checks configured
              </h2>
              <p className="mx-auto max-w-md text-sm text-slate-300">
                Inspect any file or database table, combine Not Null, Unique, Regex, Range, Domain, Threshold, and Custom SQL assertions, and execute in seconds.
              </p>
              {canCrud && (
                <button
                  type="button"
                  onClick={openNewBuilder}
                  className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-5 py-2.5 text-sm font-semibold text-white"
                >
                  <Plus className="h-4 w-4" />
                  Create First DQ Check
                </button>
              )}
            </div>
          ) : (
            <div className="glass-dense overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead>
                    <tr className="border-b border-white/10 text-xs uppercase tracking-wider text-slate-400">
                      <th className="px-5 py-3.5 font-medium">Check Name</th>
                      <th className="px-5 py-3.5 font-medium">Dataset</th>
                      <th className="px-5 py-3.5 font-medium">Rules</th>
                      <th className="px-5 py-3.5 font-medium">Last Run</th>
                      <th className="px-5 py-3.5 font-medium text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/10">
                    {testCases.map((tc) => {
                      const lastRun = latestRunByCase[tc.id];
                      return (
                        <tr key={tc.id} className="hover:bg-white/[0.03] transition">
                          <td className="px-5 py-4 align-top">
                            <div className="font-semibold text-white">{tc.name}</div>
                            {tc.description && (
                              <div className="mt-0.5 text-xs text-slate-400 line-clamp-1">{tc.description}</div>
                            )}
                            {tc.schedule_config_json?.frequency && tc.schedule_config_json.frequency !== "NONE" && (
                              <span className="mt-1.5 inline-block rounded-full border border-blue-400/30 bg-blue-500/15 px-2 py-0.5 text-[11px] text-blue-200">
                                {tc.schedule_config_json.frequency}
                              </span>
                            )}
                          </td>
                          <td className="px-5 py-4 align-top">
                            <span className="rounded-lg border border-blue-400/30 bg-blue-500/15 px-2.5 py-1 text-xs text-blue-100">
                              {connNameMap[tc.source_connection_id] || "Source"}
                              {tc.source_config_json?.table ? ` · ${tc.source_config_json.table}` : ""}
                            </span>
                          </td>
                          <td className="px-5 py-4 align-top">
                            <div className="flex flex-wrap gap-1">
                              {tc.dq_rules_json.slice(0, 4).map((r) => (
                                <span
                                  key={r.id}
                                  className="tabular-mono rounded border border-white/15 bg-white/5 px-2 py-0.5 text-[11px] text-slate-200"
                                >
                                  {r.rule_type}
                                </span>
                              ))}
                              {tc.dq_rules_json.length > 4 && (
                                <span className="text-[11px] text-slate-400">
                                  +{tc.dq_rules_json.length - 4} more
                                </span>
                              )}
                            </div>
                          </td>
                          <td className="px-5 py-4 align-top">
                            {lastRun ? (
                              <span
                                className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                                  lastRun.status === "PASS"
                                    ? "bg-emerald-500/20 text-emerald-200 border border-emerald-400/30"
                                    : lastRun.status === "FAIL"
                                    ? "bg-amber-500/20 text-amber-200 border border-amber-400/30"
                                    : lastRun.status === "ERROR"
                                    ? "bg-rose-500/20 text-rose-200 border border-rose-400/30"
                                    : "bg-blue-500/20 text-blue-200 border border-blue-400/30"
                                }`}
                              >
                                {lastRun.status}
                                {lastRun.match_accuracy_pct !== null ? ` · ${lastRun.match_accuracy_pct.toFixed(1)}%` : ""}
                              </span>
                            ) : (
                              <span className="text-xs text-slate-400">Never run</span>
                            )}
                          </td>
                          <td className="px-5 py-4 align-top text-right">
                            <div className="inline-flex items-center gap-1.5">
                              {canExecute && (
                                <button
                                  type="button"
                                  disabled={startingRunId === tc.id}
                                  onClick={() => handleRunNow(tc)}
                                  className="inline-flex items-center gap-1 rounded-lg bg-emerald-500/20 border border-emerald-400/35 px-2.5 py-1.5 text-xs font-medium text-emerald-200 hover:bg-emerald-500/30 disabled:opacity-50 transition"
                                >
                                  <Play className="h-3.5 w-3.5" />{" "}
                                  {startingRunId === tc.id ? "Starting..." : "Run Now"}
                                </button>
                              )}
                              {canCrud && (
                                <>
                                  <button
                                    type="button"
                                    onClick={() => hydrateFromTestCase(tc, false)}
                                    title="Edit"
                                    className="rounded-lg border border-white/15 bg-white/5 p-1.5 text-slate-200 hover:bg-white/15"
                                  >
                                    <Pencil className="h-3.5 w-3.5" />
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => hydrateFromTestCase(tc, true)}
                                    title="Duplicate"
                                    className="rounded-lg border border-white/15 bg-white/5 p-1.5 text-slate-200 hover:bg-white/15"
                                  >
                                    <Copy className="h-3.5 w-3.5" />
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => handleDelete(tc)}
                                    title="Delete"
                                    className="rounded-lg border border-rose-400/25 bg-rose-500/10 p-1.5 text-rose-200 hover:bg-rose-500/20"
                                  >
                                    <Trash2 className="h-3.5 w-3.5" />
                                  </button>
                                </>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      ) : (
        /* --- DQ RULE BUILDER --- */
        <div className="space-y-5">
          {builderErr && (
            <div className="rounded-2xl border border-rose-400/35 bg-rose-500/15 px-4 py-3 text-sm text-rose-100">
              {builderErr}
            </div>
          )}

          {/* Check Identity */}
          <div className="glass-surface p-5 grid grid-cols-1 gap-4 md:grid-cols-2">
            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-200">
                DQ Check Suite Name *
              </label>
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Customers Table Completeness & Format"
                className="w-full rounded-xl border border-white/15 bg-slate-950/80 px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 outline-none focus:border-blue-400"
              />
            </div>
            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-200">
                Description
              </label>
              <input
                type="text"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Business rules enforced before downstream ingestion"
                className="w-full rounded-xl border border-white/15 bg-slate-950/80 px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 outline-none focus:border-blue-400"
              />
            </div>
          </div>

          {/* 3-Box Source Selector */}
          <DatasetSelectorPanel
            title="Target Dataset Under Quality Inspection"
            accent="blue"
            projectId={activeProjectId || ""}
            connections={datasetConnections}
            connectionId={sourceConnId}
            datasetConfig={sourceCfg}
            onConnectionChange={setSourceConnId}
            onConfigChange={setSourceCfg}
            onColumnsLoaded={handleColumnsLoaded}
          />

          {/* Dynamic 7-Rule Builder */}
          <div className="glass-dense p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2.5">
                <ShieldCheck className="h-5 w-5 text-violet-300" />
                <div>
                  <h3 className="text-base font-semibold text-white">Vectorized Quality Rules</h3>
                  <p className="text-xs text-slate-300">
                    Each failing row is captured in an isolated Parquet evidence file per rule.
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={addRule}
                className="inline-flex items-center gap-1.5 rounded-xl bg-violet-600/90 px-3.5 py-2 text-xs font-semibold text-white hover:bg-violet-500 transition"
              >
                <Plus className="h-3.5 w-3.5" /> Add DQ Rule
              </button>
            </div>

            <div className="space-y-3">
              {rules.map((rule, idx) => {
                const ruleMeta = RULE_CATALOG.find((m) => m.type === rule.rule_type);
                return (
                  <div
                    key={rule.id}
                    className="rounded-2xl border border-white/12 bg-slate-900/75 p-4 space-y-3"
                  >
                    <div className="flex flex-wrap items-center gap-3">
                      <span className="tabular-mono rounded-lg bg-white/10 px-2 py-1 text-[11px] font-semibold text-slate-200">
                        #{idx + 1}
                      </span>

                      <input
                        type="text"
                        value={rule.name}
                        onChange={(e) => updateRule(idx, { name: e.target.value })}
                        placeholder="Rule Name"
                        className="min-w-[180px] flex-1 rounded-xl border border-white/15 bg-slate-950/90 px-3 py-1.5 text-xs font-medium text-white outline-none focus:border-blue-400"
                      />

                      <select
                        value={rule.rule_type}
                        onChange={(e) => changeRuleType(idx, e.target.value as DqRuleType)}
                        className="rounded-xl border border-white/15 bg-slate-950/90 px-3 py-1.5 text-xs font-medium text-blue-100 outline-none focus:border-blue-400"
                      >
                        {RULE_CATALOG.map((rc) => (
                          <option key={rc.type} value={rc.type}>
                            {rc.label} ({rc.type})
                          </option>
                        ))}
                      </select>

                      {ruleMeta?.needsColumn && (
                        <select
                          value={rule.column || ""}
                          onChange={(e) => updateRule(idx, { column: e.target.value })}
                          className="tabular-mono rounded-xl border border-white/15 bg-slate-950/90 px-3 py-1.5 text-xs text-slate-100 outline-none focus:border-blue-400"
                        >
                          <option value="">-- Column --</option>
                          {columns.map((c) => (
                            <option key={c.name} value={c.name}>
                              {c.name} ({c.type})
                            </option>
                          ))}
                        </select>
                      )}

                      <button
                        type="button"
                        disabled={rules.length === 1}
                        onClick={() => removeRule(idx)}
                        className="rounded-lg border border-rose-400/25 bg-rose-500/10 p-1.5 text-rose-200 hover:bg-rose-500/20 disabled:opacity-35"
                        aria-label="Remove rule"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>

                    {/* Type-Specific Parameter Controls */}
                    <div className="flex flex-wrap items-center gap-3 pl-9 text-xs">
                      {rule.rule_type === "NOT_NULL" && (
                        <label className="inline-flex items-center gap-2 text-slate-200">
                          <input
                            type="checkbox"
                            checked={Boolean(rule.params?.treat_empty_as_null ?? true)}
                            onChange={(e) =>
                              updateRule(idx, {
                                params: { ...rule.params, treat_empty_as_null: e.target.checked },
                              })
                            }
                            className="h-3.5 w-3.5 accent-blue-500"
                          />
                          Treat blank / whitespace strings as NULL
                        </label>
                      )}

                      {rule.rule_type === "UNIQUE" && (
                        <span className="text-slate-300">
                          Flags any row whose value in <span className="tabular-mono text-white">{rule.column || "column"}</span> occurs more than once.
                        </span>
                      )}

                      {rule.rule_type === "REGEX" && (
                        <>
                          <input
                            type="text"
                            value={String(rule.params?.pattern || "")}
                            onChange={(e) =>
                              updateRule(idx, { params: { ...rule.params, pattern: e.target.value } })
                            }
                            placeholder="Regex e.g. ^[A-Z]{2}-[0-9]{4}$"
                            className="tabular-mono min-w-[240px] flex-1 rounded-xl border border-white/15 bg-slate-950/90 px-3 py-1.5 text-xs text-slate-100 outline-none focus:border-blue-400"
                          />
                          <label className="inline-flex items-center gap-1.5 text-slate-300">
                            <input
                              type="checkbox"
                              checked={Boolean(rule.params?.allow_null)}
                              onChange={(e) =>
                                updateRule(idx, { params: { ...rule.params, allow_null: e.target.checked } })
                              }
                              className="h-3.5 w-3.5 accent-blue-500"
                            />
                            Allow NULL
                          </label>
                        </>
                      )}

                      {rule.rule_type === "MIN_MAX_RANGE" && (
                        <>
                          <div className="flex items-center gap-1.5">
                            <span className="text-slate-300">Min</span>
                            <input
                              type="number"
                              step="any"
                              value={(rule.params?.min as number | undefined) ?? ""}
                              onChange={(e) =>
                                updateRule(idx, {
                                  params: {
                                    ...rule.params,
                                    min: e.target.value === "" ? null : Number(e.target.value),
                                  },
                                })
                              }
                              className="tabular-mono w-28 rounded-xl border border-white/15 bg-slate-950/90 px-2.5 py-1.5 text-xs text-slate-100 outline-none focus:border-blue-400"
                            />
                          </div>
                          <div className="flex items-center gap-1.5">
                            <span className="text-slate-300">Max</span>
                            <input
                              type="number"
                              step="any"
                              value={(rule.params?.max as number | undefined) ?? ""}
                              onChange={(e) =>
                                updateRule(idx, {
                                  params: {
                                    ...rule.params,
                                    max: e.target.value === "" ? null : Number(e.target.value),
                                  },
                                })
                              }
                              className="tabular-mono w-28 rounded-xl border border-white/15 bg-slate-950/90 px-2.5 py-1.5 text-xs text-slate-100 outline-none focus:border-blue-400"
                            />
                          </div>
                          <label className="inline-flex items-center gap-1.5 text-slate-300">
                            <input
                              type="checkbox"
                              checked={Boolean(rule.params?.allow_null)}
                              onChange={(e) =>
                                updateRule(idx, { params: { ...rule.params, allow_null: e.target.checked } })
                              }
                              className="h-3.5 w-3.5 accent-blue-500"
                            />
                            Allow NULL
                          </label>
                        </>
                      )}

                      {rule.rule_type === "ACCEPTED_VALUES" && (
                        <>
                          <input
                            type="text"
                            value={Array.isArray(rule.params?.values) ? (rule.params.values as string[]).join(", ") : ""}
                            onChange={(e) =>
                              updateRule(idx, {
                                params: {
                                  ...rule.params,
                                  values: e.target.value
                                    .split(",")
                                    .map((v) => v.trim())
                                    .filter(Boolean),
                                },
                              })
                            }
                            placeholder="Comma-separated values e.g. ACTIVE, PENDING, CLOSED"
                            className="tabular-mono min-w-[260px] flex-1 rounded-xl border border-white/15 bg-slate-950/90 px-3 py-1.5 text-xs text-slate-100 outline-none focus:border-blue-400"
                          />
                          <label className="inline-flex items-center gap-1.5 text-slate-300">
                            <input
                              type="checkbox"
                              checked={Boolean(rule.params?.allow_null)}
                              onChange={(e) =>
                                updateRule(idx, { params: { ...rule.params, allow_null: e.target.checked } })
                              }
                              className="h-3.5 w-3.5 accent-blue-500"
                            />
                            Allow NULL
                          </label>
                        </>
                      )}

                      {rule.rule_type === "ROW_COUNT_THRESHOLD" && (
                        <>
                          <div className="flex items-center gap-1.5">
                            <span className="text-slate-300">Min Rows</span>
                            <input
                              type="number"
                              min={0}
                              value={(rule.params?.min_rows as number | undefined) ?? ""}
                              onChange={(e) =>
                                updateRule(idx, {
                                  params: {
                                    ...rule.params,
                                    min_rows: e.target.value === "" ? null : Number(e.target.value),
                                  },
                                })
                              }
                              className="tabular-mono w-28 rounded-xl border border-white/15 bg-slate-950/90 px-2.5 py-1.5 text-xs text-slate-100 outline-none focus:border-blue-400"
                            />
                          </div>
                          <div className="flex items-center gap-1.5">
                            <span className="text-slate-300">Max Rows</span>
                            <input
                              type="number"
                              min={0}
                              value={(rule.params?.max_rows as number | undefined) ?? ""}
                              onChange={(e) =>
                                updateRule(idx, {
                                  params: {
                                    ...rule.params,
                                    max_rows: e.target.value === "" ? null : Number(e.target.value),
                                  },
                                })
                              }
                              className="tabular-mono w-28 rounded-xl border border-white/15 bg-slate-950/90 px-2.5 py-1.5 text-xs text-slate-100 outline-none focus:border-blue-400"
                            />
                          </div>
                        </>
                      )}

                      {rule.rule_type === "CUSTOM_SQL_ASSERTION" && (
                        <textarea
                          rows={2}
                          value={String(rule.params?.expression || "")}
                          onChange={(e) =>
                            updateRule(idx, { params: { ...rule.params, expression: e.target.value } })
                          }
                          placeholder={
                            'Sandboxed row assertion e.g. "amount" >= 0 AND "currency" IN (\'USD\', \'EUR\')'
                          }
                          className="tabular-mono w-full rounded-xl border border-white/15 bg-slate-950/90 px-3 py-2 text-xs text-slate-100 outline-none focus:border-blue-400"
                        />
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          <AlmAndScheduleCard
            projectId={activeProjectId || ""}
            connections={connections}
            almConfig={almConfig}
            emails={emails}
            scheduleConfig={scheduleConfig}
            projectDefaultEmails={activeProject?.default_alert_emails || []}
            onAlmChange={setAlmConfig}
            onEmailsChange={setEmails}
            onScheduleChange={setScheduleConfig}
          />

          <div className="glass-surface p-4 flex flex-wrap items-center justify-between gap-3">
            <button
              type="button"
              onClick={() => setMode("list")}
              className="rounded-xl border border-white/15 bg-white/5 px-4 py-2 text-xs font-medium text-slate-200 hover:bg-white/10"
            >
              Cancel
            </button>
            <div className="flex items-center gap-2.5">
              {canCrud && (
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => saveCheck(false)}
                  className="rounded-xl border border-white/20 bg-white/10 px-4 py-2 text-xs font-semibold text-white hover:bg-white/15 disabled:opacity-50"
                >
                  {saving ? "Saving..." : "Save"}
                </button>
              )}
              {canCrud && canExecute && (
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => saveCheck(true)}
                  className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-5 py-2.5 text-xs font-semibold text-white shadow-lg shadow-blue-900/35 hover:opacity-95 disabled:opacity-50"
                >
                  <Play className="h-3.5 w-3.5" />
                  {saving ? "Launching..." : "Save & Run"}
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      <LiveExecutionModal
        runId={activeRunId}
        testCaseName={activeRunName}
        testType="DATA_QUALITY"
        onClose={() => {
          setActiveRunId(null);
          void loadWorkspaceData();
        }}
      />
    </AppShell>
  );
}
