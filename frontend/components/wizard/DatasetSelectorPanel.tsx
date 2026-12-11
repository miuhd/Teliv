"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import React, { useEffect, useMemo, useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  Database,
  Filter,
  KeyRound,
  RefreshCw,
} from "lucide-react";
import {
  apiRequest,
  ColumnMeta,
  ConnectionColumnsResult,
  ConnectionItem,
  DatasetConfigJson,
  DatasetFilters,
} from "@/lib/api";

interface DatasetSelectorPanelProps {
  title: string;
  accent?: "blue" | "violet";
  projectId: string;
  connections: ConnectionItem[];
  connectionId: string;
  datasetConfig: DatasetConfigJson;
  onConnectionChange: (connId: string) => void;
  onConfigChange: (nextCfg: DatasetConfigJson) => void;
  onColumnsLoaded?: (columns: ColumnMeta[], primaryKeys: string[]) => void;
}

export function DatasetSelectorPanel({
  title,
  accent = "blue",
  projectId,
  connections,
  connectionId,
  datasetConfig,
  onConnectionChange,
  onConfigChange,
  onColumnsLoaded,
}: DatasetSelectorPanelProps) {
  const [schemas, setSchemas] = useState<string[]>([]);
  const [tables, setTables] = useState<string[]>([]);
  const [columns, setColumns] = useState<ColumnMeta[]>([]);
  const [loadingStage, setLoadingStage] = useState<"" | "schemas" | "tables" | "columns">("");
  const [inspectError, setInspectError] = useState("");
  const [filtersOpen, setFiltersOpen] = useState(false);

  const selectedConn = useMemo(
    () => connections.find((c) => c.id === connectionId) || null,
    [connections, connectionId]
  );

  const groupedConnections = useMemo(() => {
    const groups: Record<string, ConnectionItem[]> = {
      Files: [],
      "On-Prem Databases": [],
      "Cloud Connectors": [],
    };
    for (const c of connections) {
      if (c.category === "files") groups.Files.push(c);
      else if (c.category === "databases") groups["On-Prem Databases"].push(c);
      else if (c.category === "cloud") groups["Cloud Connectors"].push(c);
    }
    return groups;
  }, [connections]);

  const activeSchema = datasetConfig.schema || "";
  const activeTable = datasetConfig.table || datasetConfig.sheet_name || "";
  const filters: DatasetFilters = datasetConfig.filters || {};

  // Box 2: Fetch schemas whenever connection changes
  useEffect(() => {
    let cancelled = false;
    async function loadSchemas() {
      if (!connectionId || !projectId) {
        setSchemas([]);
        setTables([]);
        setColumns([]);
        onColumnsLoaded?.([], []);
        return;
      }
      setInspectError("");
      setLoadingStage("schemas");
      try {
        const list = await apiRequest<string[]>(
          `/api/v1/connections/${connectionId}/schemas?project_id=${projectId}`
        );
        if (cancelled) return;
        setSchemas(list);
        if (list.length > 0 && (!datasetConfig.schema || !list.includes(datasetConfig.schema))) {
          onConfigChange({ ...datasetConfig, schema: list[0], table: "", sheet_name: "" });
        }
      } catch (err) {
        if (!cancelled) {
          setInspectError(err instanceof Error ? err.message : "Failed to load schemas");
          setSchemas([]);
        }
      } finally {
        if (!cancelled) setLoadingStage("");
      }
    }
    void loadSchemas();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [connectionId, projectId]);

  // Box 3: Fetch tables/files/sheets when schema changes
  useEffect(() => {
    let cancelled = false;
    async function loadTables() {
      if (!connectionId || !projectId || !activeSchema) {
        setTables([]);
        return;
      }
      setInspectError("");
      setLoadingStage("tables");
      try {
        const list = await apiRequest<string[]>(
          `/api/v1/connections/${connectionId}/tables?project_id=${projectId}&schema=${encodeURIComponent(activeSchema)}`
        );
        if (cancelled) return;
        setTables(list);
        if (list.length > 0 && (!activeTable || !list.includes(activeTable))) {
          const nextTable = list[0];
          const isXlsx = selectedConn?.connector_type === "xlsx";
          onConfigChange({
            ...datasetConfig,
            schema: activeSchema,
            table: nextTable,
            sheet_name: isXlsx ? nextTable : datasetConfig.sheet_name,
          });
        }
      } catch (err) {
        if (!cancelled) {
          setInspectError(err instanceof Error ? err.message : "Failed to load tables");
          setTables([]);
        }
      } finally {
        if (!cancelled) setLoadingStage("");
      }
    }
    void loadTables();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [connectionId, projectId, activeSchema]);

  // Live Column & Datatype Reflection when table changes
  useEffect(() => {
    let cancelled = false;
    async function loadColumns() {
      if (!connectionId || !projectId || !activeSchema || !activeTable) {
        setColumns([]);
        onColumnsLoaded?.([], []);
        return;
      }
      setInspectError("");
      setLoadingStage("columns");
      try {
        const res = await apiRequest<ConnectionColumnsResult>(
          `/api/v1/connections/${connectionId}/columns?project_id=${projectId}&schema=${encodeURIComponent(activeSchema)}&table=${encodeURIComponent(activeTable)}`
        );
        if (cancelled) return;
        setColumns(res.columns);
        onColumnsLoaded?.(res.columns, res.primary_keys);
      } catch (err) {
        if (!cancelled) {
          setInspectError(err instanceof Error ? err.message : "Failed to inspect columns");
          setColumns([]);
          onColumnsLoaded?.([], []);
        }
      } finally {
        if (!cancelled) setLoadingStage("");
      }
    }
    void loadColumns();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [connectionId, projectId, activeSchema, activeTable]);

  function updateFilters(patch: Partial<DatasetFilters>) {
    onConfigChange({
      ...datasetConfig,
      filters: { ...filters, ...patch },
    });
  }

  const activeFilterCount =
    (filters.where?.trim() ? 1 : 0) +
    (filters.starts_with?.column && filters.starts_with?.prefix ? 1 : 0) +
    (filters.order_by?.trim() ? 1 : 0) +
    (filters.limit ? 1 : 0);

  const badgeTone =
    accent === "blue"
      ? "bg-blue-500/15 text-blue-200 border-blue-400/30"
      : "bg-violet-500/15 text-violet-200 border-violet-400/30";

  const orderParts = (filters.order_by || "").trim().split(/\s+/);
  const orderCol = orderParts.length > 1 && ["ASC", "DESC"].includes(orderParts[orderParts.length - 1].toUpperCase())
    ? orderParts.slice(0, -1).join(" ")
    : (filters.order_by || "");
  const orderDir = orderParts.length > 1 && orderParts[orderParts.length - 1].toUpperCase() === "DESC" ? "DESC" : "ASC";

  return (
    <div className="glass-surface p-5 space-y-4">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <div className={`flex h-8 w-8 items-center justify-center rounded-xl border ${badgeTone}`}>
            <Database className="h-4 w-4" />
          </div>
          <div>
            <h3 className="text-sm font-semibold text-white">{title}</h3>
            <p className="text-xs text-slate-300">
              {selectedConn ? `${selectedConn.connector_type.toUpperCase()} · ${columns.length} cols` : "Select mapped dataset"}
            </p>
          </div>
        </div>
        {loadingStage && (
          <span className="inline-flex items-center gap-1.5 rounded-full border border-white/15 bg-slate-950/60 px-2.5 py-1 text-[11px] text-slate-200">
            <RefreshCw className="h-3 w-3 animate-spin text-blue-400" />
            Loading {loadingStage}
          </span>
        )}
      </div>

      {/* 3-Box Cascading Selector */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div>
          <label className="mb-1 block text-xs font-medium text-slate-300">
            1. Data Source
          </label>
          <select
            value={connectionId}
            onChange={(e) => {
              onConnectionChange(e.target.value);
              onConfigChange({ schema: "", table: "", sheet_name: "", filters });
            }}
            className="w-full rounded-xl border border-white/15 bg-slate-950/80 px-3 py-2 text-xs text-slate-100 outline-none focus:border-blue-400"
          >
            <option value="">-- Choose connection --</option>
            {Object.entries(groupedConnections).map(
              ([grp, list]) =>
                list.length > 0 && (
                  <optgroup key={grp} label={grp} className="bg-slate-950 text-slate-200">
                    {list.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name} ({c.connector_type})
                      </option>
                    ))}
                  </optgroup>
                )
            )}
          </select>
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-slate-300">
            2. Schema / File Type
          </label>
          <select
            value={activeSchema}
            disabled={!connectionId || schemas.length === 0}
            onChange={(e) =>
              onConfigChange({ ...datasetConfig, schema: e.target.value, table: "", sheet_name: "" })
            }
            className="w-full rounded-xl border border-white/15 bg-slate-950/80 px-3 py-2 text-xs text-slate-100 outline-none focus:border-blue-400 disabled:opacity-50"
          >
            <option value="">-- Schema --</option>
            {schemas.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-slate-300">
            3. Table / File / Sheet
          </label>
          <select
            value={activeTable}
            disabled={!activeSchema || tables.length === 0}
            onChange={(e) => {
              const val = e.target.value;
              onConfigChange({
                ...datasetConfig,
                table: val,
                sheet_name: selectedConn?.connector_type === "xlsx" ? val : datasetConfig.sheet_name,
              });
            }}
            className="w-full rounded-xl border border-white/15 bg-slate-950/80 px-3 py-2 text-xs text-slate-100 outline-none focus:border-blue-400 disabled:opacity-50"
          >
            <option value="">-- Table / Sheet --</option>
            {tables.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
        </div>
      </div>

      {inspectError && (
        <div className="rounded-xl border border-rose-400/35 bg-rose-500/15 px-3 py-2 text-xs text-rose-200">
          {inspectError}
        </div>
      )}

      {/* Live Column & Datatype Reflection */}
      <div className="glass-dense p-3">
        <div className="mb-2 flex items-center justify-between text-[11px] font-medium text-slate-300">
          <span>Reflected Columns & Datatypes</span>
          <span className="tabular-mono text-slate-400">{columns.length} columns</span>
        </div>
        {loadingStage === "columns" ? (
          <div className="flex flex-wrap gap-1.5">
            {[1, 2, 3, 4].map((i) => (
              <div key={i} className="h-6 w-28 animate-pulse rounded-lg bg-white/10" />
            ))}
          </div>
        ) : columns.length === 0 ? (
          <p className="text-xs text-slate-400">
            Select a Data Source, Schema, and Table/File above to inspect columns.
          </p>
        ) : (
          <div className="flex max-h-28 flex-wrap gap-1.5 overflow-y-auto pr-1">
            {columns.map((col) => (
              <span
                key={col.name}
                className="inline-flex items-center gap-1.5 rounded-lg border border-white/12 bg-slate-900/90 px-2 py-1 text-[11px]"
              >
                {col.is_primary_key && (
                  <KeyRound className="h-3 w-3 text-amber-300" aria-label="Primary key" />
                )}
                <span className="tabular-mono font-medium text-slate-100">{col.name}</span>
                <span className="tabular-mono rounded bg-white/10 px-1.5 py-0.5 text-[10px] text-blue-200">
                  {col.type}
                </span>
              </span>
            ))}
          </div>
        )}
      </div>

      {/* Collapsible Filter Add-Ons */}
      <div className="rounded-2xl border border-white/12 bg-slate-950/60">
        <button
          type="button"
          onClick={() => setFiltersOpen((prev) => !prev)}
          className="flex w-full items-center justify-between px-3.5 py-2.5 text-left text-xs font-medium text-slate-200 hover:bg-white/5 rounded-2xl transition"
        >
          <span className="flex items-center gap-2">
            <Filter className="h-3.5 w-3.5 text-violet-300" />
            Filter Add-Ons (WHERE, STARTS WITH, ORDER BY, LIMIT)
            {activeFilterCount > 0 && (
              <span className="rounded-full bg-violet-500/25 px-2 py-0.5 text-[10px] text-violet-200">
                {activeFilterCount} active
              </span>
            )}
          </span>
          {filtersOpen ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
        </button>

        {filtersOpen && (
          <div className="space-y-3 border-t border-white/10 p-3.5">
            <div>
              <label className="mb-1 block text-[11px] font-medium text-slate-300">
                WHERE Clause (Sandboxed DuckDB/ADBC predicate)
              </label>
              <textarea
                rows={2}
                value={filters.where || ""}
                onChange={(e) => updateFilters({ where: e.target.value })}
                placeholder="e.g. amount > 0 AND status = 'POSTED'"
                className="tabular-mono w-full rounded-xl border border-white/15 bg-slate-950/90 px-3 py-2 text-xs text-slate-100 placeholder:text-slate-500 outline-none focus:border-blue-400"
              />
            </div>

            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-[11px] font-medium text-slate-300">
                  STARTS WITH Column
                </label>
                <select
                  value={filters.starts_with?.column || ""}
                  onChange={(e) =>
                    updateFilters({
                      starts_with: {
                        column: e.target.value,
                        prefix: filters.starts_with?.prefix || "",
                      },
                    })
                  }
                  className="w-full rounded-xl border border-white/15 bg-slate-950/90 px-2.5 py-1.5 text-xs text-slate-100 outline-none focus:border-blue-400"
                >
                  <option value="">-- Column --</option>
                  {columns.map((c) => (
                    <option key={c.name} value={c.name}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="mb-1 block text-[11px] font-medium text-slate-300">
                  STARTS WITH Prefix
                </label>
                <input
                  type="text"
                  value={filters.starts_with?.prefix || ""}
                  onChange={(e) =>
                    updateFilters({
                      starts_with: {
                        column: filters.starts_with?.column || "",
                        prefix: e.target.value,
                      },
                    })
                  }
                  placeholder="Prefix e.g. ORD-"
                  className="tabular-mono w-full rounded-xl border border-white/15 bg-slate-950/90 px-2.5 py-1.5 text-xs text-slate-100 placeholder:text-slate-500 outline-none focus:border-blue-400"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              <div>
                <label className="mb-1 block text-[11px] font-medium text-slate-300">ORDER BY</label>
                <select
                  value={orderCol}
                  onChange={(e) =>
                    updateFilters({
                      order_by: e.target.value ? `${e.target.value} ${orderDir}` : "",
                    })
                  }
                  className="w-full rounded-xl border border-white/15 bg-slate-950/90 px-2.5 py-1.5 text-xs text-slate-100 outline-none focus:border-blue-400"
                >
                  <option value="">-- None --</option>
                  {columns.map((c) => (
                    <option key={c.name} value={c.name}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="mb-1 block text-[11px] font-medium text-slate-300">Direction</label>
                <div className="flex rounded-xl border border-white/15 bg-slate-950/90 p-0.5 text-xs">
                  {(["ASC", "DESC"] as const).map((dir) => (
                    <button
                      key={dir}
                      type="button"
                      disabled={!orderCol}
                      onClick={() => updateFilters({ order_by: `${orderCol} ${dir}` })}
                      className={`flex-1 rounded-lg py-1 font-medium transition ${
                        orderDir === dir && orderCol
                          ? "bg-blue-600/80 text-white"
                          : "text-slate-300 hover:text-white"
                      }`}
                    >
                      {dir}
                    </button>
                  ))}
                </div>
              </div>
              <div>
                <label className="mb-1 block text-[11px] font-medium text-slate-300">LIMIT</label>
                <input
                  type="number"
                  min={1}
                  max={10000000}
                  value={filters.limit ?? ""}
                  onChange={(e) =>
                    updateFilters({
                      limit: e.target.value ? Math.max(1, Number(e.target.value)) : null,
                    })
                  }
                  placeholder="No limit"
                  className="tabular-mono w-full rounded-xl border border-white/15 bg-slate-950/90 px-2.5 py-1.5 text-xs text-slate-100 placeholder:text-slate-500 outline-none focus:border-blue-400"
                />
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
