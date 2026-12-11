"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Check,
  CheckCircle2,
  Copy,
  Download,
  FileSpreadsheet,
  GitCompareArrows,
  KeyRound,
  Pencil,
  Play,
  Plus,
  Sparkles,
  Trash2,
  Upload,
} from "lucide-react";
import { AppShell } from "@/components/layout/AppShell";
import { AlmAndScheduleCard } from "@/components/wizard/AlmAndScheduleCard";
import { DatasetSelectorPanel } from "@/components/wizard/DatasetSelectorPanel";
import { LiveExecutionModal } from "@/components/wizard/LiveExecutionModal";
import { useAuth } from "@/contexts/AuthContext";
import {
  AlmConfigJson,
  API_BASE_URL,
  apiRequest,
  ColumnMappingRow,
  ColumnMeta,
  ConnectionItem,
  DatasetConfigJson,
  MappingParseResult,
  ScheduleConfigJson,
  TestCaseItem,
  TestRunItem,
  ValidationsConfig,
} from "@/lib/api";

interface WizardMappingRow extends ColumnMappingRow {
  included: boolean;
  isPk: boolean;
  sourceType: string;
}

const DEFAULT_VALIDATIONS: ValidationsConfig = {
  count: true,
  unique: true,
  duplicates: true,
  orphans: true,
  mismatch: true,
  null: true,
};

const DEFAULT_SCHEDULE: ScheduleConfigJson = {
  frequency: "NONE",
  time: "",
  day_of_week: "",
  timezone: "UTC",
};

const VALIDATION_META: { key: keyof ValidationsConfig; label: string; hint: string }[] = [
  { key: "count", label: "Count", hint: "Source vs. target row totals" },
  { key: "unique", label: "Unique", hint: "Distinct key counts match" },
  { key: "duplicates", label: "Duplicates", hint: "Isolate duplicate primary keys" },
  { key: "orphans", label: "Orphans", hint: "Source-only & target-only keys" },
  { key: "mismatch", label: "Mismatch", hint: "Two-Pass Hash cell diffs" },
  { key: "null", label: "Null", hint: "Null counts per mapped column" },
];

function isNumericType(dtype: string): boolean {
  const u = dtype.toUpperCase();
  return ["INT", "BIGINT", "SMALLINT", "DECIMAL", "NUMERIC", "DOUBLE", "FLOAT", "REAL", "NUMBER"].some((k) =>
    u.includes(k)
  );
}

function getTransformPresets(dtype: string): { value: string; label: string }[] {
  const base = [{ value: "", label: "None" }];
  if (isNumericType(dtype)) {
    return [
      ...base,
      { value: "ROUND:2", label: "ROUND(2)" },
      { value: "ROUND:4", label: "ROUND(4)" },
      { value: "CAST:DECIMAL", label: "CAST AS DECIMAL" },
      { value: "CAST:VARCHAR", label: "CAST AS VARCHAR" },
      { value: "CASE ", label: "CASE WHEN..." },
    ];
  }
  return [
    ...base,
    { value: "TRIM", label: "TRIM" },
    { value: "UPPER", label: "UPPER" },
    { value: "LOWER", label: "LOWER" },
    { value: "PREFIX:", label: "PREFIX:" },
    { value: "SUFFIX:", label: "SUFFIX:" },
    { value: "CAST:VARCHAR", label: "CAST AS VARCHAR" },
    { value: "CAST:DECIMAL", label: "CAST AS DECIMAL" },
    { value: "CAST:DATE", label: "CAST AS DATE" },
    { value: "CASE ", label: "CASE WHEN..." },
  ];
}

function parseRuleMode(rule: string | null | undefined): { mode: string; arg: string } {
  const raw = (rule || "").trim();
  if (!raw || raw.toUpperCase() === "NONE") return { mode: "", arg: "" };
  const up = raw.toUpperCase();
  if (up.startsWith("PREFIX:")) return { mode: "PREFIX:", arg: raw.slice(7) };
  if (up.startsWith("SUFFIX:")) return { mode: "SUFFIX:", arg: raw.slice(7) };
  if (up.startsWith("ROUND:") && raw !== "ROUND:2" && raw !== "ROUND:4") return { mode: "ROUND:", arg: raw.slice(6) };
  if (up.startsWith("CASE ")) return { mode: "CASE ", arg: raw };
  return { mode: raw, arg: "" };
}

export default function ReconciliationPage() {
  const { user, activeProjectId, activeProject, hasPermission } = useAuth();
  const canCrud = Boolean(user?.is_superadmin) || hasPermission("tests.crud");
  const canExecute = Boolean(user?.is_superadmin) || hasPermission("tests.execute");

  const [mode, setMode] = useState<"list" | "wizard">("list");
  const [step, setStep] = useState<1 | 2>(1);
  const [testCases, setTestCases] = useState<TestCaseItem[]>([]);
  const [runs, setRuns] = useState<TestRunItem[]>([]);
  const [connections, setConnections] = useState<ConnectionItem[]>([]);
  const [pageError, setPageError] = useState("");
  const [loadingList, setLoadingList] = useState(false);

  // Wizard state
  const [editingId, setEditingId] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [sourceConnId, setSourceConnId] = useState("");
  const [targetConnId, setTargetConnId] = useState("");
  const [sourceCfg, setSourceCfg] = useState<DatasetConfigJson>({ filters: {} });
  const [targetCfg, setTargetCfg] = useState<DatasetConfigJson>({ filters: {} });
  const [srcCols, setSrcCols] = useState<ColumnMeta[]>([]);
  const [tgtCols, setTgtCols] = useState<ColumnMeta[]>([]);
  const [mappingRows, setMappingRows] = useState<WizardMappingRow[]>([]);
  const [validations, setValidations] = useState<ValidationsConfig>(DEFAULT_VALIDATIONS);
  const [almConfig, setAlmConfig] = useState<AlmConfigJson>({});
  const [emails, setEmails] = useState<string[]>([]);
  const [scheduleConfig, setScheduleConfig] = useState<ScheduleConfigJson>(DEFAULT_SCHEDULE);

  const [stmWarnings, setStmWarnings] = useState<string[]>([]);
  const [stmStatus, setStmStatus] = useState("");
  const [uploadingStm, setUploadingStm] = useState(false);
  const [wizardErr, setWizardErr] = useState("");
  const [saving, setSaving] = useState(false);
  const [startingRunId, setStartingRunId] = useState<string | null>(null);

  // Live progress modal state
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [activeRunName, setActiveRunName] = useState("");

  const stmFileInputRef = useRef<HTMLInputElement | null>(null);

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
      setTestCases(tcList.filter((tc) => tc.test_type === "RECONCILIATION"));
      setConnections(connList);
      setRuns(runList);
    } catch (err) {
      setPageError(err instanceof Error ? err.message : "Failed to load Reconciliation Hub");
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
      if (!map[r.test_case_id]) {
        map[r.test_case_id] = r;
      }
    }
    return map;
  }, [runs]);

  function openNewWizard() {
    setEditingId(null);
    setStep(1);
    setName("");
    setDescription("");
    setSourceConnId("");
    setTargetConnId("");
    setSourceCfg({ filters: {} });
    setTargetCfg({ filters: {} });
    setSrcCols([]);
    setTgtCols([]);
    setMappingRows([]);
    setValidations({ ...DEFAULT_VALIDATIONS });
    setAlmConfig({});
    setEmails(activeProject?.default_alert_emails || []);
    setScheduleConfig({ ...DEFAULT_SCHEDULE });
    setStmWarnings([]);
    setStmStatus("");
    setWizardErr("");
    setMode("wizard");
  }

  function hydrateFromTestCase(tc: TestCaseItem, duplicate = false) {
    setEditingId(duplicate ? null : tc.id);
    setStep(1);
    setName(duplicate ? `${tc.name} (Copy)` : tc.name);
    setDescription(tc.description);
    setSourceConnId(tc.source_connection_id);
    setTargetConnId(tc.target_connection_id || "");
    setSourceCfg(tc.source_config_json || { filters: {} });
    setTargetCfg(tc.target_config_json || { filters: {} });

    const pkSet = new Set<string>(
      (tc.primary_keys_json || []).map((pk) => (typeof pk === "string" ? pk : pk.source_col))
    );
    const hydratedRows: WizardMappingRow[] = (tc.column_mappings_json || []).map((m) => ({
      ...m,
      included: true,
      isPk: pkSet.has(m.source_col),
      sourceType: "VARCHAR",
    }));
    setMappingRows(hydratedRows);
    setValidations({ ...DEFAULT_VALIDATIONS, ...(tc.validations_json || {}) });
    setAlmConfig(tc.alm_config_json || {});
    setEmails(tc.notification_emails_json || []);
    setScheduleConfig(tc.schedule_config_json || { ...DEFAULT_SCHEDULE });
    setStmWarnings([]);
    setStmStatus("");
    setWizardErr("");
    setMode("wizard");
  }

  // Merge newly inspected Source columns while preserving any edited or STM mappings
  const handleSrcColumnsLoaded = useCallback((cols: ColumnMeta[], autoPks: string[]) => {
    setSrcCols(cols);
    if (cols.length === 0) return;

    setMappingRows((prev) => {
      const prevBySrc = new Map(prev.map((r) => [r.source_col, r]));
      const hasExistingPk = prev.some((r) => r.isPk);
      const autoPkSet = new Set(autoPks);

      const merged: WizardMappingRow[] = cols.map((col) => {
        const existing = prevBySrc.get(col.name);
        if (existing) {
          return {
            ...existing,
            sourceType: col.type,
            isPk: hasExistingPk ? existing.isPk : existing.isPk || col.is_primary_key || autoPkSet.has(col.name),
          };
        }
        return {
          source_col: col.name,
          target_col: "",
          transform_rule: null,
          tolerance: null,
          trim_whitespace: false,
          case_insensitive: false,
          empty_as_null: false,
          included: true,
          isPk: !hasExistingPk && (col.is_primary_key || autoPkSet.has(col.name)),
          sourceType: col.type,
        };
      });
      return merged;
    });
  }, []);

  const handleTgtColumnsLoaded = useCallback((cols: ColumnMeta[]) => {
    setTgtCols(cols);
  }, []);

  function autoMapByName() {
    if (tgtCols.length === 0) return;
    const tgtLookup = new Map<string, string>();
    for (const c of tgtCols) {
      tgtLookup.set(c.name.toLowerCase(), c.name);
      tgtLookup.set(c.name.toLowerCase().replace(/[^a-z0-9]/g, ""), c.name);
    }

    let matchedCount = 0;
    setMappingRows((prev) =>
      prev.map((row) => {
        const exact = tgtLookup.get(row.source_col.toLowerCase());
        const normalized = tgtLookup.get(row.source_col.toLowerCase().replace(/[^a-z0-9]/g, ""));
        const match = exact || normalized;
        if (match) matchedCount++;
        return match ? { ...row, target_col: match, included: true } : row;
      })
    );
    setStmStatus(`Auto-mapped ${matchedCount} of ${mappingRows.length} columns by name.`);
    setStmWarnings([]);
  }

  async function handleStmUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || !activeProjectId) return;

    setUploadingStm(true);
    setWizardErr("");
    setStmWarnings([]);
    setStmStatus("");
    try {
      const formData = new FormData();
      formData.append("file", file);
      const parsed = await apiRequest<MappingParseResult>(
        `/api/v1/test-cases/parse-mapping?project_id=${activeProjectId}`,
        { method: "POST", body: formData }
      );
      const pkSet = new Set(parsed.primary_keys);
      const parsedMap = new Map(parsed.column_mappings.map((m) => [m.source_col.toLowerCase(), m]));
      const typeLookup = new Map(srcCols.map((c) => [c.name.toLowerCase(), c.type]));

      const updated: WizardMappingRow[] = parsed.column_mappings.map((m) => ({
        ...m,
        included: true,
        isPk: pkSet.has(m.source_col),
        sourceType: typeLookup.get(m.source_col.toLowerCase()) || "VARCHAR",
      }));

      // Keep any unmapped discovered source columns toggled off if desired
      for (const c of srcCols) {
        if (!parsedMap.has(c.name.toLowerCase())) {
          updated.push({
            source_col: c.name,
            target_col: "",
            transform_rule: null,
            tolerance: null,
            trim_whitespace: false,
            case_insensitive: false,
            empty_as_null: false,
            included: false,
            isPk: false,
            sourceType: c.type,
          });
        }
      }

      setMappingRows(updated);
      setStmWarnings(parsed.warnings || []);
      setStmStatus(
        `Loaded ${parsed.column_mappings.length} mappings and ${parsed.primary_keys.length} primary key(s) from ${file.name}.`
      );
    } catch (err) {
      setWizardErr(err instanceof Error ? err.message : "Failed to parse mapping document");
    } finally {
      setUploadingStm(false);
    }
  }

  async function downloadTemplate(fmt: "csv" | "xlsx") {
    const token = typeof window !== "undefined" ? localStorage.getItem("teliv_token") : null;
    try {
      const resp = await fetch(`${API_BASE_URL}/api/v1/test-cases/mapping-template?format=${fmt}`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!resp.ok) throw new Error("Template download failed");
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `teliv_mapping_template.${fmt}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setWizardErr(err instanceof Error ? err.message : "Failed to download template");
    }
  }

  function updateRow(idx: number, patch: Partial<WizardMappingRow>) {
    setMappingRows((prev) => prev.map((r, i) => (i === idx ? { ...r, ...patch } : r)));
  }

  const activeMappings = useMemo(
    () => mappingRows.filter((r) => r.included && r.source_col.trim() && r.target_col.trim()),
    [mappingRows]
  );

  const selectedPks = useMemo(
    () => mappingRows.filter((r) => r.included && r.isPk && r.target_col.trim()),
    [mappingRows]
  );

  function goToStep2() {
    setWizardErr("");
    if (!name.trim() || name.trim().length < 2) {
      setWizardErr("Enter a test case name (at least 2 characters).");
      return;
    }
    if (!sourceConnId || !targetConnId) {
      setWizardErr("Select both a Source and Target Data Source.");
      return;
    }
    if (activeMappings.length === 0) {
      setWizardErr("Map at least one Source column to a Target column.");
      return;
    }
    if (selectedPks.length === 0) {
      setWizardErr("Select at least one Primary Key column (PK) for reconciliation.");
      return;
    }
    setStep(2);
  }

  async function saveWizard(runAfterSave: boolean) {
    if (!activeProjectId) return;
    setWizardErr("");
    setSaving(true);
    try {
      const payload = {
        project_id: activeProjectId,
        name: name.trim(),
        description: description.trim(),
        test_type: "RECONCILIATION",
        source_connection_id: sourceConnId,
        source_config_json: sourceCfg,
        target_connection_id: targetConnId,
        target_config_json: targetCfg,
        column_mappings_json: activeMappings.map((m) => ({
          source_col: m.source_col,
          target_col: m.target_col,
          transform_rule: m.transform_rule || null,
          tolerance: m.tolerance ?? null,
          trim_whitespace: Boolean(m.trim_whitespace),
          case_insensitive: Boolean(m.case_insensitive),
          empty_as_null: Boolean(m.empty_as_null),
        })),
        primary_keys_json: selectedPks.map((pk) => ({
          source_col: pk.source_col,
          target_col: pk.target_col,
        })),
        validations_json: validations,
        dq_rules_json: [],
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
      setWizardErr(err instanceof Error ? err.message : "Failed to save reconciliation test case");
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
      setPageError(err instanceof Error ? err.message : "Failed to trigger execution");
    } finally {
      setStartingRunId(null);
    }
  }

  async function handleDelete(tc: TestCaseItem) {
    if (!confirm(`Delete reconciliation test case "${tc.name}"?`)) return;
    try {
      await apiRequest(`/api/v1/test-cases/${tc.id}`, { method: "DELETE" });
      await loadWorkspaceData();
    } catch (err) {
      setPageError(err instanceof Error ? err.message : "Failed to delete test case");
    }
  }

  const targetColOptions = useMemo(() => {
    const names = new Set(tgtCols.map((c) => c.name));
    for (const r of mappingRows) {
      if (r.target_col) names.add(r.target_col);
    }
    return Array.from(names);
  }, [tgtCols, mappingRows]);

  return (
    <AppShell
      title="Reconciliation"
      subtitle={`Two-Pass Hash DuckDB + ADBC cell-level comparison workspace${activeProject ? ` · ${activeProject.name}` : ""}`}
      actions={
        mode === "list" && canCrud ? (
          <button
            type="button"
            onClick={openNewWizard}
            className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-4 py-2.5 text-sm font-semibold text-white shadow-lg shadow-blue-900/35 hover:opacity-95 transition"
          >
            <Plus className="h-4 w-4" />
            New Test Case
          </button>
        ) : mode === "wizard" ? (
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
            <div className="glass-surface p-8 text-sm text-slate-300">Loading test cases...</div>
          ) : testCases.length === 0 ? (
            <div className="glass-surface p-10 text-center space-y-3">
              <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-blue-500/15 border border-blue-400/30">
                <GitCompareArrows className="h-6 w-6 text-blue-300" />
              </div>
              <h2 className="font-[family-name:var(--font-space)] text-lg font-bold text-white">
                No reconciliation tests yet
              </h2>
              <p className="mx-auto max-w-md text-sm text-slate-300">
                Pair any two project-mapped datasets, select composite primary keys, upload STM sheets or auto-map columns, and execute out-of-core DuckDB diffs.
              </p>
              {canCrud && (
                <button
                  type="button"
                  onClick={openNewWizard}
                  className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-5 py-2.5 text-sm font-semibold text-white"
                >
                  <Plus className="h-4 w-4" />
                  Create First Reconciliation
                </button>
              )}
            </div>
          ) : (
            <div className="glass-dense overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead>
                    <tr className="border-b border-white/10 text-xs uppercase tracking-wider text-slate-400">
                      <th className="px-5 py-3.5 font-medium">Test Case</th>
                      <th className="px-5 py-3.5 font-medium">Source → Target</th>
                      <th className="px-5 py-3.5 font-medium">Primary Keys</th>
                      <th className="px-5 py-3.5 font-medium">Last Run</th>
                      <th className="px-5 py-3.5 font-medium text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/10">
                    {testCases.map((tc) => {
                      const lastRun = latestRunByCase[tc.id];
                      const pkLabels = (tc.primary_keys_json || []).map((pk) =>
                        typeof pk === "string" ? pk : pk.source_col
                      );
                      return (
                        <tr key={tc.id} className="hover:bg-white/[0.03] transition">
                          <td className="px-5 py-4 align-top">
                            <div className="font-semibold text-white">{tc.name}</div>
                            {tc.description && (
                              <div className="mt-0.5 text-xs text-slate-400 line-clamp-1">{tc.description}</div>
                            )}
                            <div className="mt-1.5 flex items-center gap-2 text-[11px] text-slate-400">
                              <span className="tabular-mono">{tc.column_mappings_json.length} mapped cols</span>
                              {tc.schedule_config_json?.frequency && tc.schedule_config_json.frequency !== "NONE" && (
                                <span className="rounded-full border border-blue-400/30 bg-blue-500/15 px-2 py-0.5 text-blue-200">
                                  {tc.schedule_config_json.frequency}
                                </span>
                              )}
                            </div>
                          </td>
                          <td className="px-5 py-4 align-top">
                            <div className="flex flex-wrap items-center gap-1.5 text-xs">
                              <span className="rounded-lg border border-blue-400/30 bg-blue-500/15 px-2 py-1 text-blue-100">
                                {connNameMap[tc.source_connection_id] || "Source"}
                                {tc.source_config_json?.table ? ` · ${tc.source_config_json.table}` : ""}
                              </span>
                              <ArrowRight className="h-3.5 w-3.5 text-slate-400" />
                              <span className="rounded-lg border border-violet-400/30 bg-violet-500/15 px-2 py-1 text-violet-100">
                                {(tc.target_connection_id && connNameMap[tc.target_connection_id]) || "Target"}
                                {tc.target_config_json?.table ? ` · ${tc.target_config_json.table}` : ""}
                              </span>
                            </div>
                          </td>
                          <td className="px-5 py-4 align-top">
                            <div className="flex flex-wrap gap-1">
                              {pkLabels.map((pk) => (
                                <span
                                  key={pk}
                                  className="tabular-mono inline-flex items-center gap-1 rounded-md border border-amber-400/30 bg-amber-500/15 px-2 py-0.5 text-[11px] text-amber-200"
                                >
                                  <KeyRound className="h-3 w-3" />
                                  {pk}
                                </span>
                              ))}
                            </div>
                          </td>
                          <td className="px-5 py-4 align-top">
                            {lastRun ? (
                              <div className="space-y-1">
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
                              </div>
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
        /* --- 2-STEP WIZARD VIEW --- */
        <div className="space-y-5">
          {/* Wizard Stepper Header */}
          <div className="glass-surface p-4 flex flex-wrap items-center justify-between gap-4">
            <div className="flex items-center gap-3">
              {[
                { num: 1, title: "Sources & Mapping" },
                { num: 2, title: "Validations, ALM & Schedule" },
              ].map((s, i) => {
                const active = step === s.num;
                const done = step > s.num;
                return (
                  <React.Fragment key={s.num}>
                    {i > 0 && <div className="h-px w-8 bg-white/15" />}
                    <button
                      type="button"
                      onClick={() => (s.num === 1 ? setStep(1) : goToStep2())}
                      className={`inline-flex items-center gap-2 rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
                        active
                          ? "bg-gradient-to-r from-blue-600/80 to-violet-600/80 text-white border border-white/20"
                          : done
                          ? "bg-emerald-500/15 text-emerald-200 border border-emerald-400/30"
                          : "bg-slate-950/60 text-slate-300 border border-white/10"
                      }`}
                    >
                      <span className="tabular-mono flex h-5 w-5 items-center justify-center rounded-full bg-black/30 text-[11px]">
                        {done ? <Check className="h-3 w-3" /> : s.num}
                      </span>
                      {s.title}
                    </button>
                  </React.Fragment>
                );
              })}
            </div>

            <div className="text-xs text-slate-300 tabular-mono">
              {activeMappings.length} mapped · {selectedPks.length} PK(s)
            </div>
          </div>

          {wizardErr && (
            <div className="rounded-2xl border border-rose-400/35 bg-rose-500/15 px-4 py-3 text-sm text-rose-100">
              {wizardErr}
            </div>
          )}

          {step === 1 ? (
            <div className="space-y-5">
              {/* Name & Description */}
              <div className="glass-surface p-5 grid grid-cols-1 gap-4 md:grid-cols-2">
                <div>
                  <label className="mb-1.5 block text-xs font-medium text-slate-200">
                    Test Case Name *
                  </label>
                  <input
                    type="text"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="e.g. Daily Orders Ledger vs Snowflake"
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
                    placeholder="Scope, business owner, or reconciliation notes"
                    className="w-full rounded-xl border border-white/15 bg-slate-950/80 px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 outline-none focus:border-blue-400"
                  />
                </div>
              </div>

              {/* Side-by-Side 3-Box Selectors */}
              <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
                <DatasetSelectorPanel
                  title="Source Dataset"
                  accent="blue"
                  projectId={activeProjectId || ""}
                  connections={datasetConnections}
                  connectionId={sourceConnId}
                  datasetConfig={sourceCfg}
                  onConnectionChange={setSourceConnId}
                  onConfigChange={setSourceCfg}
                  onColumnsLoaded={handleSrcColumnsLoaded}
                />
                <DatasetSelectorPanel
                  title="Target Dataset"
                  accent="violet"
                  projectId={activeProjectId || ""}
                  connections={datasetConnections}
                  connectionId={targetConnId}
                  datasetConfig={targetCfg}
                  onConnectionChange={setTargetConnId}
                  onConfigChange={setTargetCfg}
                  onColumnsLoaded={handleTgtColumnsLoaded}
                />
              </div>

              {/* Column Mapping Grid (glass-dense for 60fps contrast) */}
              <div className="glass-dense p-5 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h3 className="text-base font-semibold text-white">Column Mapping & Transformation Rules</h3>
                    <p className="text-xs text-slate-300">
                      Select primary/composite keys, map target columns, and apply datatype-aware SQL transformations.
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      disabled={tgtCols.length === 0 || mappingRows.length === 0}
                      onClick={autoMapByName}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600/90 px-3.5 py-2 text-xs font-semibold text-white hover:bg-blue-500 disabled:opacity-45 transition"
                    >
                      <Sparkles className="h-3.5 w-3.5" />
                      Auto-Map by Name
                    </button>

                    <input
                      ref={stmFileInputRef}
                      type="file"
                      accept=".csv,.xlsx"
                      onChange={handleStmUpload}
                      className="hidden"
                    />
                    <button
                      type="button"
                      disabled={uploadingStm}
                      onClick={() => stmFileInputRef.current?.click()}
                      className="inline-flex items-center gap-1.5 rounded-xl border border-violet-400/35 bg-violet-500/20 px-3.5 py-2 text-xs font-semibold text-violet-100 hover:bg-violet-500/30 transition"
                    >
                      <Upload className="h-3.5 w-3.5" />
                      {uploadingStm ? "Parsing STM..." : "Upload Mapping Doc"}
                    </button>

                    <button
                      type="button"
                      onClick={() => downloadTemplate("csv")}
                      className="inline-flex items-center gap-1 rounded-xl border border-white/15 bg-white/5 px-3 py-2 text-xs text-slate-200 hover:bg-white/10"
                    >
                      <Download className="h-3.5 w-3.5" /> CSV Template
                    </button>
                    <button
                      type="button"
                      onClick={() => downloadTemplate("xlsx")}
                      className="inline-flex items-center gap-1 rounded-xl border border-white/15 bg-white/5 px-3 py-2 text-xs text-slate-200 hover:bg-white/10"
                    >
                      <FileSpreadsheet className="h-3.5 w-3.5" /> XLSX Template
                    </button>
                  </div>
                </div>

                {stmStatus && (
                  <div className="rounded-xl border border-emerald-400/30 bg-emerald-500/15 px-3.5 py-2 text-xs text-emerald-100">
                    {stmStatus}
                  </div>
                )}

                {stmWarnings.length > 0 && (
                  <div className="rounded-xl border border-amber-400/35 bg-amber-500/15 px-3.5 py-2 text-xs text-amber-100 space-y-0.5">
                    <div className="font-semibold">Mapping Parser Warnings:</div>
                    {stmWarnings.map((w, idx) => (
                      <div key={idx}>• {w}</div>
                    ))}
                  </div>
                )}

                {mappingRows.length === 0 ? (
                  <div className="rounded-2xl border border-white/10 bg-slate-900/50 p-8 text-center text-xs text-slate-400">
                    Select a Source Dataset above or upload a Source-to-Target Mapping (.csv / .xlsx) document to populate rows.
                  </div>
                ) : (
                  <div className="overflow-x-auto rounded-2xl border border-white/10">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-white/10 bg-slate-900/80 text-[11px] uppercase tracking-wider text-slate-300">
                          <th className="px-3 py-2.5 text-center">Use</th>
                          <th className="px-3 py-2.5 text-center">PK</th>
                          <th className="px-3 py-2.5">Source Column</th>
                          <th className="px-3 py-2.5">Target Column</th>
                          <th className="px-3 py-2.5">Transform Rule</th>
                          <th className="px-3 py-2.5">Tolerance</th>
                          <th className="px-3 py-2.5">Normalize</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-white/10">
                        {mappingRows.map((row, idx) => {
                          const presets = getTransformPresets(row.sourceType);
                          const { mode: ruleMode, arg: ruleArg } = parseRuleMode(row.transform_rule);
                          const needsArg = ["PREFIX:", "SUFFIX:", "ROUND:", "CASE "].includes(ruleMode);
                          return (
                            <tr
                              key={`${row.source_col}-${idx}`}
                              className={row.included ? "hover:bg-white/[0.03]" : "opacity-45"}
                            >
                              <td className="px-3 py-2.5 text-center">
                                <input
                                  type="checkbox"
                                  checked={row.included}
                                  onChange={(e) => updateRow(idx, { included: e.target.checked })}
                                  className="h-4 w-4 accent-blue-500"
                                  aria-label={`Include ${row.source_col}`}
                                />
                              </td>
                              <td className="px-3 py-2.5 text-center">
                                <input
                                  type="checkbox"
                                  disabled={!row.included}
                                  checked={row.isPk}
                                  onChange={(e) => updateRow(idx, { isPk: e.target.checked })}
                                  className="h-4 w-4 accent-amber-400"
                                  aria-label={`Primary Key ${row.source_col}`}
                                />
                              </td>
                              <td className="px-3 py-2.5">
                                <div className="flex items-center gap-2">
                                  <span className="tabular-mono font-semibold text-white">{row.source_col}</span>
                                  <span className="tabular-mono rounded bg-white/10 px-1.5 py-0.5 text-[10px] text-blue-200">
                                    {row.sourceType}
                                  </span>
                                </div>
                              </td>
                              <td className="px-3 py-2.5">
                                <select
                                  disabled={!row.included}
                                  value={row.target_col}
                                  onChange={(e) => updateRow(idx, { target_col: e.target.value })}
                                  className="tabular-mono w-44 rounded-lg border border-white/15 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100 outline-none focus:border-blue-400"
                                >
                                  <option value="">-- Exclude / Select --</option>
                                  {targetColOptions.map((tcName) => (
                                    <option key={tcName} value={tcName}>
                                      {tcName}
                                    </option>
                                  ))}
                                </select>
                              </td>
                              <td className="px-3 py-2.5">
                                <div className="flex items-center gap-1.5">
                                  <select
                                    disabled={!row.included}
                                    value={presets.some((p) => p.value === ruleMode) ? ruleMode : "CASE "}
                                    onChange={(e) => {
                                      const val = e.target.value;
                                      if (!val) updateRow(idx, { transform_rule: null });
                                      else if (val === "CASE ") updateRow(idx, { transform_rule: `CASE WHEN "${row.source_col}" IS NULL THEN '' ELSE "${row.source_col}" END` });
                                      else updateRow(idx, { transform_rule: val });
                                    }}
                                    className="rounded-lg border border-white/15 bg-slate-900 px-2 py-1.5 text-xs text-slate-100 outline-none focus:border-blue-400"
                                  >
                                    {presets.map((p) => (
                                      <option key={p.value || "none"} value={p.value}>
                                        {p.label}
                                      </option>
                                    ))}
                                  </select>
                                  {needsArg && (
                                    <input
                                      type="text"
                                      disabled={!row.included}
                                      value={ruleMode === "CASE " ? row.transform_rule || "" : ruleArg}
                                      onChange={(e) =>
                                        updateRow(idx, {
                                          transform_rule:
                                            ruleMode === "CASE " ? e.target.value : `${ruleMode}${e.target.value}`,
                                        })
                                      }
                                      placeholder={ruleMode === "CASE " ? "CASE WHEN ..." : "value"}
                                      className="tabular-mono w-32 rounded-lg border border-white/15 bg-slate-900 px-2 py-1.5 text-xs text-slate-100 outline-none focus:border-blue-400"
                                    />
                                  )}
                                </div>
                              </td>
                              <td className="px-3 py-2.5">
                                <input
                                  type="number"
                                  step="0.0001"
                                  min="0"
                                  disabled={!row.included}
                                  value={row.tolerance ?? ""}
                                  onChange={(e) =>
                                    updateRow(idx, {
                                      tolerance: e.target.value === "" ? null : Number(e.target.value),
                                    })
                                  }
                                  placeholder="0.00"
                                  className="tabular-mono w-20 rounded-lg border border-white/15 bg-slate-900 px-2 py-1.5 text-xs text-slate-100 placeholder:text-slate-500 outline-none focus:border-blue-400"
                                />
                              </td>
                              <td className="px-3 py-2.5">
                                <div className="flex items-center gap-1">
                                  {[
                                    { key: "trim_whitespace" as const, label: "Trim" },
                                    { key: "case_insensitive" as const, label: "Case" },
                                    { key: "empty_as_null" as const, label: "Null" },
                                  ].map((opt) => {
                                    const active = Boolean(row[opt.key]);
                                    return (
                                      <button
                                        key={opt.key}
                                        type="button"
                                        disabled={!row.included}
                                        onClick={() => updateRow(idx, { [opt.key]: !active })}
                                        className={`rounded-md border px-2 py-1 text-[10px] font-medium transition ${
                                          active
                                            ? "border-blue-400 bg-blue-500/25 text-blue-100"
                                            : "border-white/10 bg-slate-900 text-slate-400 hover:text-white"
                                        }`}
                                      >
                                        {opt.label}
                                      </button>
                                    );
                                  })}
                                </div>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}

                {/* Step 1 Footer */}
                <div className="flex items-center justify-end gap-3 pt-2">
                  <button
                    type="button"
                    onClick={() => setMode("list")}
                    className="rounded-xl border border-white/15 bg-white/5 px-4 py-2 text-xs font-medium text-slate-200 hover:bg-white/10"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    onClick={goToStep2}
                    className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-5 py-2.5 text-xs font-semibold text-white hover:opacity-95 transition"
                  >
                    Continue to Validations & Schedule
                    <ArrowRight className="h-4 w-4" />
                  </button>
                </div>
              </div>
            </div>
          ) : (
            /* --- STEP 2: PREVIEW, VALIDATIONS, INTEGRATIONS & SCHEDULE --- */
            <div className="space-y-5">
              {/* Configuration Preview */}
              <div className="glass-surface p-5 space-y-3">
                <h3 className="text-sm font-semibold text-white">Reconciliation Summary Preview</h3>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4 text-xs">
                  <div className="rounded-xl border border-white/10 bg-slate-950/60 p-3">
                    <span className="text-slate-400">Source Dataset</span>
                    <div className="mt-1 font-semibold text-blue-200">
                      {connNameMap[sourceConnId]}
                    </div>
                    <div className="tabular-mono text-slate-300">
                      {sourceCfg.schema || "default"} · {sourceCfg.table || sourceCfg.sheet_name || "-"}
                    </div>
                  </div>

                  <div className="rounded-xl border border-white/10 bg-slate-950/60 p-3">
                    <span className="text-slate-400">Target Dataset</span>
                    <div className="mt-1 font-semibold text-violet-200">
                      {connNameMap[targetConnId]}
                    </div>
                    <div className="tabular-mono text-slate-300">
                      {targetCfg.schema || "default"} · {targetCfg.table || targetCfg.sheet_name || "-"}
                    </div>
                  </div>

                  <div className="rounded-xl border border-white/10 bg-slate-950/60 p-3">
                    <span className="text-slate-400">Primary Key(s)</span>
                    <div className="mt-1.5 flex flex-wrap gap-1">
                      {selectedPks.map((pk) => (
                        <span
                          key={pk.source_col}
                          className="tabular-mono rounded border border-amber-400/30 bg-amber-500/15 px-1.5 py-0.5 text-[11px] text-amber-200"
                        >
                          {pk.source_col} → {pk.target_col}
                        </span>
                      ))}
                    </div>
                  </div>

                  <div className="rounded-xl border border-white/10 bg-slate-950/60 p-3">
                    <span className="text-slate-400">Mapping & Filters</span>
                    <div className="tabular-mono mt-1 font-semibold text-white">
                      {activeMappings.length} mapped columns
                    </div>
                    <div className="text-slate-300">
                      {(sourceCfg.filters?.where || sourceCfg.filters?.limit) ? "Source filter active" : "Full source scan"} ·{" "}
                      {(targetCfg.filters?.where || targetCfg.filters?.limit) ? "Target filter active" : "Full target scan"}
                    </div>
                  </div>
                </div>
              </div>

              {/* 6 Validations Checkboxes */}
              <div className="glass-surface p-5 space-y-3">
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-semibold text-white">Validation Checks Enabled</h3>
                  <span className="text-xs text-slate-400">All 6 enabled by default</span>
                </div>
                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                  {VALIDATION_META.map((v) => {
                    const checked = Boolean(validations[v.key]);
                    return (
                      <label
                        key={v.key}
                        className={`flex cursor-pointer items-start gap-3 rounded-xl border p-3 transition ${
                          checked
                            ? "border-blue-400/40 bg-blue-500/10"
                            : "border-white/10 bg-slate-950/50 opacity-70"
                        }`}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={(e) =>
                            setValidations({ ...validations, [v.key]: e.target.checked })
                          }
                          className="mt-0.5 h-4 w-4 accent-blue-500"
                        />
                        <div>
                          <div className="flex items-center gap-1.5 text-xs font-semibold text-white">
                            <CheckCircle2 className="h-3.5 w-3.5 text-blue-300" />
                            {v.label}
                          </div>
                          <div className="text-[11px] text-slate-300">{v.hint}</div>
                        </div>
                      </label>
                    );
                  })}
                </div>
              </div>

              {/* Jira/ADO, Email Notifications & Schedule */}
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

              {/* Step 2 Footer */}
              <div className="glass-surface p-4 flex flex-wrap items-center justify-between gap-3">
                <button
                  type="button"
                  onClick={() => setStep(1)}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-white/15 bg-white/5 px-4 py-2 text-xs font-medium text-slate-200 hover:bg-white/10"
                >
                  <ArrowLeft className="h-4 w-4" />
                  Back
                </button>

                <div className="flex items-center gap-2.5">
                  {canCrud && (
                    <button
                      type="button"
                      disabled={saving}
                      onClick={() => saveWizard(false)}
                      className="rounded-xl border border-white/20 bg-white/10 px-4 py-2 text-xs font-semibold text-white hover:bg-white/15 disabled:opacity-50"
                    >
                      {saving ? "Saving..." : "Save"}
                    </button>
                  )}
                  {canCrud && canExecute && (
                    <button
                      type="button"
                      disabled={saving}
                      onClick={() => saveWizard(true)}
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
        </div>
      )}

      <LiveExecutionModal
        runId={activeRunId}
        testCaseName={activeRunName}
        testType="RECONCILIATION"
        onClose={() => {
          setActiveRunId(null);
          void loadWorkspaceData();
        }}
      />
    </AppShell>
  );
}
