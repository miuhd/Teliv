"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  CheckCircle2,
  Cloud,
  Database,
  Eye,
  FileSpreadsheet,
  KeyRound,
  Pencil,
  PlugZap,
  Plus,
  Trash2,
  Upload,
  Wrench,
  X,
  XCircle,
} from "lucide-react";
import { AppShell } from "@/components/layout/AppShell";
import { useAuth } from "@/contexts/AuthContext";
import {
  apiRequest,
  ChunkUploadCompleteResult,
  ChunkUploadInitResult,
  ConnectionItem,
  ConnectionTestResult,
  ConnectorCatalogItem,
  LocalFileEntry,
} from "@/lib/api";

const CATEGORIES: {
  key: "files" | "databases" | "cloud" | "external_tools";
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}[] = [
  { key: "files", label: "Files", icon: FileSpreadsheet },
  { key: "databases", label: "Databases", icon: Database },
  { key: "cloud", label: "Cloud Connectors", icon: Cloud },
  { key: "external_tools", label: "External Tools", icon: Wrench },
];

export default function ConnectionsHubPage() {
  const { user, projects, activeProjectId, activeProject, hasPermission } = useAuth();
  const [category, setCategory] = useState<"files" | "databases" | "cloud" | "external_tools">("files");
  const [catalog, setCatalog] = useState<ConnectorCatalogItem[]>([]);
  const [connections, setConnections] = useState<ConnectionItem[]>([]);
  const [error, setError] = useState("");

  // Modal state
  const [modalOpen, setModalOpen] = useState(false);
  const [editingConn, setEditingConn] = useState<ConnectionItem | null>(null);
  const [connName, setConnName] = useState("");
  const [selectedType, setSelectedType] = useState("csv_txt");
  const [formConfig, setFormConfig] = useState<Record<string, string | number | boolean>>({});
  const [formSecrets, setFormSecrets] = useState<Record<string, string>>({});
  const [mappedProjects, setMappedProjects] = useState<string[]>([]);
  const [uploading, setUploading] = useState(false);
  const [fileSourceTab, setFileSourceTab] = useState<"upload" | "local">("upload");
  const [localFiles, setLocalFiles] = useState<LocalFileEntry[]>([]);
  const [loadingLocalFiles, setLoadingLocalFiles] = useState(false);
  const [uploadProgress, setUploadProgress] = useState<{
    uploadId: string | null;
    filename: string;
    loadedBytes: number;
    totalBytes: number;
    speedMbps: number;
  } | null>(null);
  const uploadAbortRef = React.useRef<AbortController | null>(null);
  const [testing, setTesting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testResult, setTestResult] = useState<ConnectionTestResult | null>(null);

  // Inspect drawer state
  const [inspectConn, setInspectConn] = useState<ConnectionItem | null>(null);
  const [inspectData, setInspectData] = useState<ConnectionTestResult | null>(null);

  const canManage = Boolean(user?.is_superadmin) || hasPermission("connections.manage");

  const loadHub = useCallback(async () => {
    if (!user || !activeProjectId) return;
    setError("");
    try {
      const [catList, connList] = await Promise.all([
        apiRequest<ConnectorCatalogItem[]>("/api/v1/connections/catalog"),
        apiRequest<ConnectionItem[]>(`/api/v1/connections?project_id=${activeProjectId}`),
      ]);
      setCatalog(catList);
      setConnections(connList);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load Connections Hub");
    }
  }, [user, activeProjectId]);

  useEffect(() => {
    let cancelled = false;
    async function init() {
      await Promise.resolve();
      if (!cancelled) {
        await loadHub();
      }
    }
    void init();
    return () => {
      cancelled = true;
    };
  }, [loadHub]);

  const categoryCatalog = useMemo(
    () => catalog.filter((c) => c.category === category),
    [catalog, category]
  );

  const visibleConnections = useMemo(
    () => connections.filter((c) => c.category === category),
    [connections, category]
  );

  const activeCatalogDef = useMemo(
    () => catalog.find((c) => c.connector_type === selectedType) || categoryCatalog[0] || null,
    [catalog, selectedType, categoryCatalog]
  );

  function applyDefaultsForType(type: string) {
    const def = catalog.find((c) => c.connector_type === type);
    const nextConfig: Record<string, string | number | boolean> = {};
    if (def) {
      for (const f of def.fields) {
        if (!f.secret) {
          nextConfig[f.key] = f.default ?? "";
        }
      }
    }
    setSelectedType(type);
    setFormConfig(nextConfig);
    setFormSecrets({});
    setTestResult(null);
  }

  function openNewModal(presetType?: string) {
    setEditingConn(null);
    setConnName("");
    const targetType = presetType || categoryCatalog[0]?.connector_type || "csv_txt";
    applyDefaultsForType(targetType);
    setMappedProjects(activeProjectId ? [activeProjectId] : []);
    setFileSourceTab("upload");
    setUploadProgress(null);
    setModalOpen(true);
    if (category === "files") {
      void fetchLocalFiles();
    }
  }

  function openEditModal(conn: ConnectionItem) {
    setEditingConn(conn);
    setConnName(conn.name);
    setCategory(conn.category as typeof category);
    setSelectedType(conn.connector_type);
    const def = catalog.find((c) => c.connector_type === conn.connector_type);
    const cfg: Record<string, string | number | boolean> = {};
    if (def) {
      for (const f of def.fields) {
        if (!f.secret) {
          cfg[f.key] = f.default ?? "";
        }
      }
    }
    for (const [k, v] of Object.entries(conn.config || {})) {
      cfg[k] = v as string | number | boolean;
    }
    setFormConfig(cfg);
    setFormSecrets({});
    setMappedProjects(conn.project_ids);
    setTestResult(null);
    const existingFp = String(conn.config?.file_path || "");
    setFileSourceTab(existingFp.includes("/") || existingFp.includes("\\") ? "local" : "upload");
    setUploadProgress(null);
    setModalOpen(true);
    if (conn.category === "files") {
      void fetchLocalFiles();
    }
  }

  function formatBytesHuman(bytes: number): string {
    if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
    if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
    if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${bytes} B`;
  }

  async function fetchLocalFiles() {
    if (!activeProjectId) return;
    setLoadingLocalFiles(true);
    try {
      const list = await apiRequest<LocalFileEntry[]>(
        `/api/v1/connections/local-files?project_id=${activeProjectId}`
      );
      setLocalFiles(list);
    } catch {
      setLocalFiles([]);
    } finally {
      setLoadingLocalFiles(false);
    }
  }

  async function handleCancelChunkUpload() {
    uploadAbortRef.current?.abort();
    const uid = uploadProgress?.uploadId;
    setUploading(false);
    setUploadProgress(null);
    if (uid) {
      try {
        await apiRequest(`/api/v1/connections/upload/${uid}`, { method: "DELETE" });
      } catch {
        // best-effort cleanup
      }
    }
  }

  async function handleFileUpload(fieldKey: string, file: File) {
    if (!activeProjectId) return;
    setUploading(true);
    setError("");
    const controller = new AbortController();
    uploadAbortRef.current = controller;
    let activeUploadId: string | null = null;
    const defaultChunkBytes = 10 * 1024 * 1024; // 10MB chunks

    try {
      const initChunks = Math.max(1, Math.ceil(file.size / defaultChunkBytes));
      const initRes = await apiRequest<ChunkUploadInitResult>("/api/v1/connections/upload/init", {
        method: "POST",
        signal: controller.signal,
        body: JSON.stringify({
          project_id: activeProjectId,
          filename: file.name,
          total_size_bytes: file.size,
          total_chunks: initChunks,
        }),
      });
      activeUploadId = initRes.upload_id;
      const chunkSize = initRes.chunk_size_bytes || defaultChunkBytes;
      const totalChunks = Math.max(1, Math.ceil(file.size / chunkSize));
      const startedAt = performance.now();

      setUploadProgress({
        uploadId: activeUploadId,
        filename: file.name,
        loadedBytes: 0,
        totalBytes: file.size,
        speedMbps: 0,
      });

      let uploadedBytes = 0;
      for (let idx = 0; idx < totalChunks; idx++) {
        if (controller.signal.aborted) {
          throw new DOMException("Upload cancelled", "AbortError");
        }
        const start = idx * chunkSize;
        const end = Math.min(file.size, start + chunkSize);
        const slice = file.slice(start, end);
        const fd = new FormData();
        fd.append("upload_id", activeUploadId);
        fd.append("chunk_index", String(idx));
        fd.append("file", slice, `chunk_${idx}.part`);

        await apiRequest("/api/v1/connections/upload/chunk", {
          method: "POST",
          body: fd,
          signal: controller.signal,
        });

        uploadedBytes = end;
        const elapsedSec = Math.max((performance.now() - startedAt) / 1000, 0.05);
        const speedMbps = uploadedBytes / (1024 * 1024) / elapsedSec;
        setUploadProgress({
          uploadId: activeUploadId,
          filename: file.name,
          loadedBytes: uploadedBytes,
          totalBytes: file.size,
          speedMbps,
        });
      }

      const doneRes = await apiRequest<ChunkUploadCompleteResult>("/api/v1/connections/upload/complete", {
        method: "POST",
        signal: controller.signal,
        body: JSON.stringify({ upload_id: activeUploadId }),
      });

      setFormConfig((prev) => ({ ...prev, [fieldKey]: doneRes.file_path }));
      setUploadProgress({
        uploadId: null,
        filename: doneRes.filename,
        loadedBytes: doneRes.size_bytes,
        totalBytes: doneRes.size_bytes,
        speedMbps: 0,
      });
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        setError("Upload cancelled.");
      } else {
        setError(err instanceof Error ? err.message : "File upload failed");
      }
      if (activeUploadId) {
        try {
          await apiRequest(`/api/v1/connections/upload/${activeUploadId}`, { method: "DELETE" });
        } catch {
          // ignore cleanup failure
        }
      }
      setUploadProgress(null);
    } finally {
      uploadAbortRef.current = null;
      setUploading(false);
    }
  }

  async function handleTestModalConnection() {
    if (!activeCatalogDef) return;
    setTesting(true);
    setTestResult(null);
    try {
      const res = await apiRequest<ConnectionTestResult>("/api/v1/connections/test", {
        method: "POST",
        body: JSON.stringify({
          category: activeCatalogDef.category,
          connector_type: activeCatalogDef.connector_type,
          config: formConfig,
          secrets: formSecrets,
        }),
      });
      setTestResult(res);
    } catch (err) {
      setTestResult({
        success: false,
        is_stub: false,
        message: err instanceof Error ? err.message : "Test failed",
        row_count_preview: null,
        available_tables: [],
        columns: [],
        sample_rows: [],
      });
    } finally {
      setTesting(false);
    }
  }

  async function handleSaveConnection(e: React.FormEvent) {
    e.preventDefault();
    if (!activeCatalogDef) return;
    setSaving(true);
    setError("");
    try {
      if (editingConn) {
        const updatePayload: Record<string, unknown> = {
          config: formConfig,
          secrets: formSecrets,
          project_ids: mappedProjects,
        };
        if (activeCatalogDef.category !== "files" && connName.trim()) {
          updatePayload.name = connName.trim();
        }
        await apiRequest(`/api/v1/connections/${editingConn.id}`, {
          method: "PATCH",
          body: JSON.stringify(updatePayload),
        });
      } else {
        const createPayload: Record<string, unknown> = {
          category: activeCatalogDef.category,
          connector_type: activeCatalogDef.connector_type,
          config: formConfig,
          secrets: formSecrets,
          project_ids: mappedProjects,
        };
        if (activeCatalogDef.category !== "files") {
          createPayload.name = connName.trim();
        }
        await apiRequest("/api/v1/connections", {
          method: "POST",
          body: JSON.stringify(createPayload),
        });
      }
      setModalOpen(false);
      await loadHub();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save connection");
    } finally {
      setSaving(false);
    }
  }

  async function handleTestSaved(connId: string) {
    setError("");
    try {
      await apiRequest(`/api/v1/connections/${connId}/test`, { method: "POST" });
      await loadHub();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to test connection");
    }
  }

  async function handleInspect(conn: ConnectionItem) {
    if (!activeProjectId) return;
    setInspectConn(conn);
    setInspectData(null);
    try {
      const res = await apiRequest<ConnectionTestResult>(
        `/api/v1/connections/${conn.id}/inspect?project_id=${activeProjectId}`
      );
      setInspectData(res);
    } catch (err) {
      setInspectData({
        success: false,
        is_stub: conn.is_stub,
        message: err instanceof Error ? err.message : "Schema inspection failed",
        row_count_preview: null,
        available_tables: [],
        columns: [],
        sample_rows: [],
      });
    }
  }

  async function handleDelete(connId: string) {
    setError("");
    try {
      await apiRequest(`/api/v1/connections/${connId}`, { method: "DELETE" });
      await loadHub();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete connection");
    }
  }

  return (
    <AppShell
      title="Connections Hub"
      subtitle={`Encrypted DuckDB, ADBC, Cloud & ALM connectors mapped to ${activeProject?.name || "Active Project"}`}
      actions={
        canManage && (
          <button
            type="button"
            onClick={() => openNewModal()}
            className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-4 py-2 text-sm font-semibold text-white hover:brightness-110"
          >
            <Plus className="h-4 w-4" /> New Connection
          </button>
        )
      }
    >
      {/* 4 Category Tabs */}
      <div className="glass-surface inline-flex flex-wrap gap-1 p-1.5">
        {CATEGORIES.map((cat) => {
          const Icon = cat.icon;
          const active = category === cat.key;
          return (
            <button
              key={cat.key}
              type="button"
              onClick={() => setCategory(cat.key)}
              className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold transition ${
                active
                  ? "bg-gradient-to-r from-blue-600 to-violet-600 text-white shadow"
                  : "text-slate-300 hover:bg-white/10 hover:text-white"
              }`}
            >
              <Icon className="h-4 w-4" /> {cat.label}
            </button>
          );
        })}
      </div>

      {error && (
        <div className="rounded-2xl border border-rose-500/40 bg-rose-500/15 px-4 py-3 text-sm text-rose-200">
          {error}
        </div>
      )}

      {/* Supported Connectors Quick Launch Strip */}
      <section className="glass-surface p-5">
        <h2 className="font-[family-name:var(--font-space)] text-sm font-semibold text-white">
          Available Connectors in {CATEGORIES.find((c) => c.key === category)?.label}
        </h2>
        <div className="mt-3 flex flex-wrap gap-2">
          {categoryCatalog.map((item) => (
            <button
              key={item.connector_type}
              type="button"
              disabled={!canManage}
              onClick={() => openNewModal(item.connector_type)}
              className="inline-flex items-center gap-2 rounded-xl border border-white/15 bg-slate-950/75 px-3 py-2 text-xs text-slate-200 transition hover:border-blue-400/50 hover:text-white disabled:opacity-60"
            >
              <span className="font-semibold text-white">{item.label}</span>
              <span
                className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                  item.is_stub
                    ? "border border-amber-400/35 bg-amber-500/15 text-amber-200"
                    : "border border-emerald-400/35 bg-emerald-500/15 text-emerald-200"
                }`}
              >
                {item.is_stub ? "STUB" : "LIVE"}
              </span>
              <span className="text-[10px] text-slate-400">{item.engine}</span>
            </button>
          ))}
        </div>
      </section>

      {/* Project-Scoped Connections Table */}
      <section className="glass-dense overflow-hidden">
        <div className="flex items-center justify-between border-b border-white/10 px-6 py-4">
          <div>
            <h2 className="font-[family-name:var(--font-space)] text-base font-semibold text-white">
              Mapped Connections ({visibleConnections.length})
            </h2>
            <p className="text-xs text-slate-300">
              AES-256-GCM vaulted credentials · Zero plain-text exposure
            </p>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-white/10 bg-white/[0.03] text-xs uppercase tracking-wider text-slate-300">
              <tr>
                <th className="px-6 py-3.5 font-semibold">Connection</th>
                <th className="px-6 py-3.5 font-semibold">Type</th>
                <th className="px-6 py-3.5 font-semibold">Vaulted Keys</th>
                <th className="px-6 py-3.5 font-semibold">Last Test</th>
                <th className="px-6 py-3.5 text-right font-semibold">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/10">
              {visibleConnections.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-6 py-10 text-center text-sm text-slate-400">
                    No {CATEGORIES.find((c) => c.key === category)?.label.toLowerCase()} mapped to{" "}
                    {activeProject?.name || "this project"} yet.
                  </td>
                </tr>
              ) : (
                visibleConnections.map((conn) => (
                  <tr key={conn.id} className="hover:bg-white/[0.04] transition">
                    <td className="px-6 py-4">
                      <p className="font-semibold text-white">{conn.name}</p>
                      <p className="tabular-mono text-xs text-slate-400">
                        {conn.last_test_message || "Not tested yet"}
                      </p>
                    </td>
                    <td className="px-6 py-4">
                      <span className="rounded-lg border border-white/15 bg-slate-900 px-2.5 py-1 text-xs font-medium text-slate-200">
                        {conn.connector_type}
                      </span>
                      {conn.is_stub && (
                        <span className="ml-1.5 rounded-full border border-amber-400/35 bg-amber-500/15 px-2 py-0.5 text-[10px] font-semibold text-amber-200">
                          Stub
                        </span>
                      )}
                    </td>
                    <td className="px-6 py-4">
                      {conn.secret_fields_set.length === 0 ? (
                        <span className="text-xs text-slate-400">None</span>
                      ) : (
                        <div className="flex flex-wrap gap-1">
                          {conn.secret_fields_set.map((k) => (
                            <span
                              key={k}
                              className="inline-flex items-center gap-1 rounded-md border border-blue-400/30 bg-blue-500/10 px-2 py-0.5 tabular-mono text-[11px] text-blue-200"
                            >
                              <KeyRound className="h-3 w-3" /> {k}
                            </span>
                          ))}
                        </div>
                      )}
                    </td>
                    <td className="px-6 py-4">
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                          conn.last_test_status === "passed"
                            ? "border border-emerald-400/35 bg-emerald-500/15 text-emerald-200"
                            : conn.last_test_status === "stub"
                            ? "border border-amber-400/35 bg-amber-500/15 text-amber-200"
                            : conn.last_test_status === "failed"
                            ? "border border-rose-400/35 bg-rose-500/15 text-rose-200"
                            : "border border-white/15 bg-white/5 text-slate-300"
                        }`}
                      >
                        {conn.last_test_status}
                      </span>
                    </td>
                    <td className="px-6 py-4 text-right">
                      <div className="inline-flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => handleTestSaved(conn.id)}
                          title="Test Connection"
                          className="inline-flex items-center gap-1 rounded-lg border border-white/15 px-2.5 py-1.5 text-xs font-medium text-slate-200 hover:bg-white/10"
                        >
                          <PlugZap className="h-3.5 w-3.5" /> Test
                        </button>
                        <button
                          type="button"
                          onClick={() => handleInspect(conn)}
                          title="Inspect Schema"
                          className="inline-flex items-center gap-1 rounded-lg border border-white/15 px-2.5 py-1.5 text-xs font-medium text-slate-200 hover:bg-white/10"
                        >
                          <Eye className="h-3.5 w-3.5" /> Schema
                        </button>
                        {canManage && (
                          <>
                            <button
                              type="button"
                              onClick={() => openEditModal(conn)}
                              aria-label={`Edit ${conn.name}`}
                              className="rounded-lg border border-white/15 p-1.5 text-slate-200 hover:bg-white/10"
                            >
                              <Pencil className="h-3.5 w-3.5" />
                            </button>
                            <button
                              type="button"
                              onClick={() => handleDelete(conn.id)}
                              aria-label={`Delete ${conn.name}`}
                              className="rounded-lg border border-rose-500/30 p-1.5 text-rose-300 hover:bg-rose-500/20"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      {/* Create / Edit Connection Modal */}
      {modalOpen && activeCatalogDef && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/75 p-4 backdrop-blur-sm">
          <div className="glass-dense max-h-[90vh] w-full max-w-2xl overflow-y-auto p-6">
            <div className="mb-4 flex items-center justify-between">
              <div>
                <h2 className="font-[family-name:var(--font-space)] text-lg font-semibold text-white">
                  {editingConn ? `Edit ${editingConn.name}` : `New ${activeCatalogDef.label} Connection`}
                </h2>
                <p className="text-xs text-slate-300">
                  Engine: {activeCatalogDef.engine} · Secrets encrypted via AES-256-GCM
                </p>
              </div>
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="rounded-lg p-1 text-slate-400 hover:text-white"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <form onSubmit={handleSaveConnection} className="space-y-4">
              <div className={`grid gap-3 ${activeCatalogDef.category === "files" ? "" : "sm:grid-cols-2"}`}>
                {activeCatalogDef.category !== "files" && (
                  <div>
                    <label className="mb-1 block text-xs font-medium text-slate-200">
                      Connection Name
                    </label>
                    <input
                      required
                      value={connName}
                      onChange={(e) => setConnName(e.target.value)}
                      placeholder={
                        activeCatalogDef.connector_type === "email_smtp"
                          ? "e.g., Corporate SMTP Relay"
                          : "e.g., Prod Snowflake DWH"
                      }
                      className="w-full rounded-xl border border-white/15 bg-slate-900 px-3.5 py-2 text-sm text-white focus:border-blue-400 focus:outline-none"
                    />
                  </div>
                )}
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-200">
                    Connector Type
                  </label>
                  <select
                    disabled={Boolean(editingConn)}
                    value={selectedType}
                    onChange={(e) => applyDefaultsForType(e.target.value)}
                    className="w-full rounded-xl border border-white/15 bg-slate-900 px-3.5 py-2 text-sm text-white disabled:opacity-60 focus:border-blue-400 focus:outline-none"
                  >
                    {categoryCatalog.map((item) => (
                      <option key={item.connector_type} value={item.connector_type}>
                        {item.label} ({item.engine})
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {/* Dynamic Connector Fields */}
              <div className="grid gap-3 sm:grid-cols-2">
                {activeCatalogDef.fields.map((field) => {
                  if (field.type === "boolean") {
                    return (
                      <label
                        key={field.key}
                        className="sm:col-span-2 flex cursor-pointer items-center justify-between rounded-xl border border-white/10 bg-slate-900/75 px-3.5 py-2.5 text-xs text-slate-200"
                      >
                        <span>{field.label}</span>
                        <input
                          type="checkbox"
                          checked={Boolean(formConfig[field.key])}
                          onChange={(e) =>
                            setFormConfig((prev) => ({ ...prev, [field.key]: e.target.checked }))
                          }
                          className="h-4 w-4 rounded border-white/25 bg-slate-950"
                        />
                      </label>
                    );
                  }

                  if (field.type === "file") {
                    const pct =
                      uploadProgress && uploadProgress.totalBytes > 0
                        ? Math.min(100, Math.round((uploadProgress.loadedBytes / uploadProgress.totalBytes) * 100))
                        : uploadProgress
                        ? 100
                        : 0;
                    return (
                      <div key={field.key} className="sm:col-span-2 space-y-3">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <label className="block text-xs font-medium text-slate-200">
                            {field.label}
                          </label>
                          <div className="inline-flex rounded-xl border border-white/15 bg-slate-950/75 p-0.5 text-[11px] font-semibold">
                            <button
                              type="button"
                              onClick={() => setFileSourceTab("upload")}
                              className={`rounded-lg px-3 py-1 transition ${
                                fileSourceTab === "upload"
                                  ? "bg-gradient-to-r from-blue-600 to-violet-600 text-white"
                                  : "text-slate-300 hover:text-white"
                              }`}
                            >
                              Upload File (up to 50GB)
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                setFileSourceTab("local");
                                void fetchLocalFiles();
                              }}
                              className={`rounded-lg px-3 py-1 transition ${
                                fileSourceTab === "local"
                                  ? "bg-gradient-to-r from-blue-600 to-violet-600 text-white"
                                  : "text-slate-300 hover:text-white"
                              }`}
                            >
                              Local / Server Path (Instant — 1GB–50GB)
                            </button>
                          </div>
                        </div>

                        {fileSourceTab === "upload" ? (
                          <div className="space-y-2.5 rounded-2xl border border-white/10 bg-slate-950/65 p-3.5">
                            <div className="flex gap-2">
                              <input
                                required={field.required}
                                value={String(formConfig[field.key] ?? "")}
                                onChange={(e) =>
                                  setFormConfig((prev) => ({ ...prev, [field.key]: e.target.value }))
                                }
                                placeholder="Uploaded file path (10MB chunked stream)"
                                className="flex-1 rounded-xl border border-white/15 bg-slate-900 px-3.5 py-2 tabular-mono text-xs text-white focus:border-blue-400 focus:outline-none"
                              />
                              {uploading ? (
                                <button
                                  type="button"
                                  onClick={() => void handleCancelChunkUpload()}
                                  className="inline-flex items-center gap-1.5 rounded-xl border border-rose-400/40 bg-rose-500/20 px-3.5 py-2 text-xs font-semibold text-rose-100 hover:bg-rose-500/30"
                                >
                                  <X className="h-3.5 w-3.5" /> Cancel Upload
                                </button>
                              ) : (
                                <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-blue-400/40 bg-blue-500/15 px-3.5 py-2 text-xs font-semibold text-blue-200 hover:bg-blue-500/25">
                                  <Upload className="h-3.5 w-3.5" /> Choose File
                                  <input
                                    type="file"
                                    className="hidden"
                                    onChange={(e) => {
                                      const f = e.target.files?.[0];
                                      if (f) void handleFileUpload(field.key, f);
                                    }}
                                  />
                                </label>
                              )}
                            </div>

                            {uploadProgress && (
                              <div className="space-y-1.5 rounded-xl border border-blue-400/25 bg-slate-900/80 p-3">
                                <div className="flex items-center justify-between text-[11px] text-slate-200">
                                  <span className="truncate font-medium">{uploadProgress.filename}</span>
                                  <span className="tabular-mono text-blue-200">
                                    {pct}% — {formatBytesHuman(uploadProgress.loadedBytes)} /{" "}
                                    {formatBytesHuman(uploadProgress.totalBytes)}
                                    {uploadProgress.speedMbps > 0
                                      ? ` (${uploadProgress.speedMbps.toFixed(1)} MB/s)`
                                      : ""}
                                  </span>
                                </div>
                                <div className="h-2 w-full overflow-hidden rounded-full bg-white/10">
                                  <div
                                    className="h-full rounded-full bg-gradient-to-r from-blue-500 to-violet-500 transition-all duration-150"
                                    style={{ width: `${pct}%` }}
                                  />
                                </div>
                              </div>
                            )}
                          </div>
                        ) : (
                          <div className="space-y-2.5 rounded-2xl border border-white/10 bg-slate-950/65 p-3.5">
                            <div>
                              <label className="mb-1 block text-[11px] text-slate-300">
                                Select from Allowed Server Data Directories
                              </label>
                              <select
                                value={
                                  localFiles.some((f) => f.file_path === String(formConfig[field.key] ?? ""))
                                    ? String(formConfig[field.key] ?? "")
                                    : ""
                                }
                                onChange={(e) => {
                                  if (e.target.value) {
                                    setFormConfig((prev) => ({ ...prev, [field.key]: e.target.value }));
                                  }
                                }}
                                className="w-full rounded-xl border border-white/15 bg-slate-900 px-3 py-2 tabular-mono text-xs text-white focus:border-blue-400 focus:outline-none"
                              >
                                <option value="">
                                  {loadingLocalFiles
                                    ? "Scanning allowed server directories..."
                                    : localFiles.length === 0
                                    ? "No server files discovered in TELIV_ALLOWED_DATA_DIRS"
                                    : "-- Pick a server dataset (Zero-Copy) --"}
                                </option>
                                {localFiles.map((lf) => (
                                  <option key={lf.file_path} value={lf.file_path}>
                                    {lf.name} ({lf.size_human}) — {lf.directory}
                                  </option>
                                ))}
                              </select>
                            </div>
                            <div>
                              <label className="mb-1 block text-[11px] text-slate-300">
                                Or Enter Server File Path Directly
                              </label>
                              <input
                                required={field.required}
                                value={String(formConfig[field.key] ?? "")}
                                onChange={(e) =>
                                  setFormConfig((prev) => ({ ...prev, [field.key]: e.target.value }))
                                }
                                placeholder="/data/warehouse/orders_50gb.parquet"
                                className="w-full rounded-xl border border-white/15 bg-slate-900 px-3.5 py-2 tabular-mono text-xs text-white focus:border-blue-400 focus:outline-none"
                              />
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  }

                  if (field.type === "textarea") {
                    return (
                      <div key={field.key} className="sm:col-span-2">
                        <label className="mb-1 block text-xs font-medium text-slate-200">
                          {field.label}
                        </label>
                        <textarea
                          rows={3}
                          value={
                            field.secret
                              ? formSecrets[field.key] || ""
                              : String(formConfig[field.key] ?? "")
                          }
                          onChange={(e) =>
                            field.secret
                              ? setFormSecrets((prev) => ({ ...prev, [field.key]: e.target.value }))
                              : setFormConfig((prev) => ({ ...prev, [field.key]: e.target.value }))
                          }
                          placeholder={
                            field.secret && editingConn?.secret_fields_set.includes(field.key)
                              ? "•••••••• (stored encrypted; leave blank to keep)"
                              : field.placeholder
                          }
                          className="w-full rounded-xl border border-white/15 bg-slate-900 px-3.5 py-2 tabular-mono text-xs text-white focus:border-blue-400 focus:outline-none"
                        />
                      </div>
                    );
                  }

                  if (field.type === "select") {
                    return (
                      <div key={field.key}>
                        <label className="mb-1 block text-xs font-medium text-slate-200">
                          {field.label}
                        </label>
                        <select
                          value={String(formConfig[field.key] ?? field.default ?? "")}
                          onChange={(e) =>
                            setFormConfig((prev) => ({ ...prev, [field.key]: e.target.value }))
                          }
                          className="w-full rounded-xl border border-white/15 bg-slate-900 px-3.5 py-2 text-sm text-white focus:border-blue-400 focus:outline-none"
                        >
                          {field.options.map((opt) => (
                            <option key={opt} value={opt}>
                              {opt}
                            </option>
                          ))}
                        </select>
                      </div>
                    );
                  }

                  // XLSX dynamic sheet selector when available_tables came back from test
                  const isSheetSelector =
                    field.key === "sheet_name" &&
                    testResult?.available_tables &&
                    testResult.available_tables.length > 0;

                  if (isSheetSelector) {
                    return (
                      <div key={field.key}>
                        <label className="mb-1 block text-xs font-medium text-slate-200">
                          {field.label} (Discovered)
                        </label>
                        <select
                          value={String(formConfig[field.key] ?? "")}
                          onChange={(e) =>
                            setFormConfig((prev) => ({ ...prev, [field.key]: e.target.value }))
                          }
                          className="w-full rounded-xl border border-white/15 bg-slate-900 px-3.5 py-2 text-sm text-white focus:border-blue-400 focus:outline-none"
                        >
                          {testResult.available_tables.map((sheet) => (
                            <option key={sheet} value={sheet}>
                              {sheet}
                            </option>
                          ))}
                        </select>
                      </div>
                    );
                  }

                  return (
                    <div key={field.key}>
                      <label className="mb-1 block text-xs font-medium text-slate-200">
                        {field.label}
                      </label>
                      <input
                        type={field.type === "password" ? "password" : field.type === "number" ? "number" : "text"}
                        required={
                          field.required &&
                          !(field.secret && editingConn?.secret_fields_set.includes(field.key))
                        }
                        value={
                          field.secret
                            ? formSecrets[field.key] || ""
                            : String(formConfig[field.key] ?? "")
                        }
                        onChange={(e) =>
                          field.secret
                            ? setFormSecrets((prev) => ({ ...prev, [field.key]: e.target.value }))
                            : setFormConfig((prev) => ({
                                ...prev,
                                [field.key]:
                                  field.type === "number" ? Number(e.target.value) : e.target.value,
                              }))
                        }
                        placeholder={
                          field.secret && editingConn?.secret_fields_set.includes(field.key)
                            ? "•••••••• (keep existing)"
                            : field.placeholder
                        }
                        className="w-full rounded-xl border border-white/15 bg-slate-900 px-3.5 py-2 text-sm text-white focus:border-blue-400 focus:outline-none"
                      />
                    </div>
                  );
                })}
              </div>

              {/* Project Scope Mapping */}
              <div>
                <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
                  Map to Projects
                </p>
                <div className="flex flex-wrap gap-2">
                  {projects.map((p) => {
                    const checked = mappedProjects.includes(p.id);
                    return (
                      <label
                        key={p.id}
                        className={`inline-flex cursor-pointer items-center gap-2 rounded-xl border px-3 py-1.5 text-xs font-medium ${
                          checked
                            ? "border-blue-400/50 bg-blue-500/20 text-white"
                            : "border-white/15 bg-slate-900 text-slate-300"
                        }`}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={(e) =>
                            setMappedProjects((prev) =>
                              e.target.checked
                                ? [...prev, p.id]
                                : prev.filter((id) => id !== p.id)
                            )
                          }
                          className="h-3.5 w-3.5"
                        />
                        {p.name}
                      </label>
                    );
                  })}
                </div>
              </div>

              {/* Live Test Output */}
              {testResult && (
                <div
                  className={`rounded-2xl border p-3.5 text-xs ${
                    testResult.success
                      ? "border-emerald-400/40 bg-emerald-500/10 text-emerald-100"
                      : "border-rose-400/40 bg-rose-500/10 text-rose-100"
                  }`}
                >
                  <div className="flex items-center gap-2 font-semibold">
                    {testResult.success ? (
                      <CheckCircle2 className="h-4 w-4 text-emerald-300" />
                    ) : (
                      <XCircle className="h-4 w-4 text-rose-300" />
                    )}
                    <span>{testResult.message}</span>
                  </div>
                  {testResult.columns.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {testResult.columns.map((c) => (
                        <span
                          key={c.name}
                          className="rounded-md border border-white/15 bg-slate-950/70 px-2 py-0.5 tabular-mono text-[11px]"
                        >
                          {c.name}: {c.type}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              )}

              <div
                className={`flex flex-wrap items-center gap-2 border-t border-white/10 pt-4 ${
                  activeCatalogDef.category === "files" ? "justify-end" : "justify-between"
                }`}
              >
                {activeCatalogDef.category !== "files" && (
                  <button
                    type="button"
                    disabled={testing}
                    onClick={handleTestModalConnection}
                    className="inline-flex items-center gap-2 rounded-xl border border-blue-400/40 bg-blue-500/15 px-4 py-2 text-sm font-semibold text-blue-100 hover:bg-blue-500/25 disabled:opacity-60"
                  >
                    <PlugZap className="h-4 w-4" />
                    {testing ? "Testing..." : "Test Connection"}
                  </button>
                )}
                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={() => setModalOpen(false)}
                    className="rounded-xl border border-white/15 px-4 py-2 text-sm text-slate-200 hover:bg-white/10"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={saving || uploading}
                    className="rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-4 py-2 text-sm font-semibold text-white hover:brightness-110 disabled:opacity-60"
                  >
                    {saving
                      ? "Saving..."
                      : activeCatalogDef.category === "files"
                      ? "Save File"
                      : "Save Connection"}
                  </button>
                </div>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Schema Inspection Modal */}
      {inspectConn && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/75 p-4 backdrop-blur-sm">
          <div className="glass-dense max-h-[85vh] w-full max-w-2xl overflow-y-auto p-6">
            <div className="mb-4 flex items-center justify-between">
              <div>
                <h2 className="font-[family-name:var(--font-space)] text-lg font-semibold text-white">
                  Schema Preview: {inspectConn.name}
                </h2>
                <p className="text-xs text-slate-300">{inspectConn.connector_type}</p>
              </div>
              <button
                type="button"
                onClick={() => setInspectConn(null)}
                className="rounded-lg p-1 text-slate-400 hover:text-white"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            {!inspectData ? (
              <p className="py-8 text-center text-sm text-slate-300">
                Introspecting schema via DuckDB / ADBC...
              </p>
            ) : (
              <div className="space-y-4">
                <p className="text-xs text-slate-200">{inspectData.message}</p>
                {inspectData.columns.length > 0 && (
                  <div className="overflow-hidden rounded-xl border border-white/10">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-white/[0.04] uppercase text-slate-300">
                        <tr>
                          <th className="px-4 py-2.5">Column</th>
                          <th className="px-4 py-2.5">DuckDB / Arrow Type</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-white/10">
                        {inspectData.columns.map((c) => (
                          <tr key={c.name}>
                            <td className="px-4 py-2 font-mono text-white">{c.name}</td>
                            <td className="px-4 py-2 font-mono text-blue-300">{c.type}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </AppShell>
  );
}
