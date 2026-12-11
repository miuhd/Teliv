"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import React, { useEffect, useMemo, useState } from "react";
import {
  ColumnDef,
  flexRender,
  getCoreRowModel,
  useReactTable,
} from "@tanstack/react-table";
import {
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  Database,
  Filter,
  Loader2,
  Search,
  X,
} from "lucide-react";
import { apiRequest, EvidencePageResponse } from "@/lib/api";

interface EvidenceDrawerProps {
  runId: string;
  artifact: string | null;
  title?: string;
  columnFilter?: string | null;
  onClearColumnFilter?: () => void;
  onClose: () => void;
}

interface ParsedDiffMap {
  [columnName: string]: {
    source: unknown;
    target: unknown;
  };
}

function formatPrimaryKey(raw: unknown): string {
  const txt = String(raw ?? "");
  try {
    const obj = JSON.parse(txt);
    if (obj && typeof obj === "object" && !Array.isArray(obj)) {
      const entries = Object.entries(obj);
      if (entries.length === 1) return `${entries[0][0]}: ${String(entries[0][1])}`;
      return entries.map(([k, v]) => `${k}=${String(v)}`).join(" | ");
    }
  } catch {
    // keep raw string
  }
  return txt;
}

function parseJsonSafe<T>(val: unknown, fallback: T): T {
  try {
    return JSON.parse(String(val ?? "")) as T;
  } catch {
    return fallback;
  }
}

export function EvidenceDrawer({
  runId,
  artifact,
  title,
  columnFilter,
  onClearColumnFilter,
  onClose,
}: EvidenceDrawerProps) {
  "use no memo";
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const limit = 50;
  const [pageData, setPageData] = useState<EvidencePageResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!artifact) return;
    let cancelled = false;
    const timer = setTimeout(async () => {
      if (!cancelled) {
        setLoading(true);
        setError("");
      }
      const params = new URLSearchParams({
        offset: String(offset),
        limit: String(limit),
      });
      if (search.trim()) params.set("search", search.trim());
      if (columnFilter && artifact === "mismatches") params.set("column", columnFilter);

      try {
        const res = await apiRequest<EvidencePageResponse>(
          `/api/v1/runs/${runId}/evidence/${encodeURIComponent(artifact)}?${params.toString()}`
        );
        if (!cancelled) {
          setPageData(res);
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to load Parquet evidence");
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }, 150);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [runId, artifact, offset, search, columnFilter]);

  const isMismatches = artifact === "mismatches";

  const tableColumns = useMemo<ColumnDef<Record<string, unknown>>[]>(() => {
    const rows = pageData?.rows || [];
    if (isMismatches) {
      const discoveredCols = new Set<string>();
      for (const row of rows) {
        const diffs = parseJsonSafe<ParsedDiffMap>(row.diffs_json, {});
        for (const k of Object.keys(diffs)) {
          discoveredCols.add(k);
        }
      }
      if (columnFilter) {
        discoveredCols.add(columnFilter);
      }

      const cols: ColumnDef<Record<string, unknown>>[] = [
        {
          id: "primary_key",
          header: "Primary Key",
          cell: ({ row }) => (
            <span className="font-mono text-xs font-semibold text-white">
              {formatPrimaryKey(row.original.primary_key)}
            </span>
          ),
        },
        {
          id: "mismatched_columns",
          header: "Mismatched Cols",
          cell: ({ row }) => {
            const list = parseJsonSafe<string[]>(row.original.mismatched_columns, []);
            return (
              <div className="flex flex-wrap gap-1">
                {list.map((c) => (
                  <span
                    key={c}
                    className={`rounded-md border px-1.5 py-0.5 font-mono text-[10px] ${
                      columnFilter === c
                        ? "border-violet-400/50 bg-violet-500/25 text-violet-100"
                        : "border-rose-400/30 bg-rose-500/15 text-rose-200"
                    }`}
                  >
                    {c}
                  </span>
                ))}
              </div>
            );
          },
        },
      ];

      for (const diffCol of Array.from(discoveredCols)) {
        cols.push({
          id: `diff_${diffCol}`,
          header: diffCol,
          cell: ({ row }) => {
            const diffs = parseJsonSafe<ParsedDiffMap>(row.original.diffs_json, {});
            const pair = diffs[diffCol];
            if (!pair) {
              return <span className="font-mono text-[11px] text-slate-500">Matched</span>;
            }
            const sVal = pair.source === null || pair.source === undefined ? "NULL" : String(pair.source);
            const tVal = pair.target === null || pair.target === undefined ? "NULL" : String(pair.target);
            return (
              <div className="inline-flex flex-wrap items-center gap-1.5 rounded-lg border border-rose-400/35 bg-rose-500/15 px-2.5 py-1 font-mono text-[11px]">
                <span className="text-rose-200">{sVal}</span>
                <ArrowRight className="h-3 w-3 text-rose-400" />
                <span className="text-emerald-200">{tVal}</span>
              </div>
            );
          },
        });
      }
      return cols;
    }

    const rawCols = pageData?.columns || [];
    return rawCols.map((col) => ({
      id: col,
      header: col,
      cell: ({ row }) => {
        const val = row.original[col];
        if (col === "primary_key") {
          return (
            <span className="font-mono text-xs font-semibold text-white">
              {formatPrimaryKey(val)}
            </span>
          );
        }
        return (
          <span className="font-mono text-xs text-slate-200">
            {val === null || val === undefined ? (
              <span className="text-slate-500 italic">NULL</span>
            ) : (
              String(val)
            )}
          </span>
        );
      },
    }));
  }, [pageData, isMismatches, columnFilter]);

  // eslint-disable-next-line react-hooks/incompatible-library -- TanStack Table v8 returns un-memoizable table helper callbacks
  const table = useReactTable({
    data: pageData?.rows || [],
    columns: tableColumns,
    getCoreRowModel: getCoreRowModel(),
  });

  if (!artifact) return null;

  const totalRows = pageData?.total_rows || 0;
  const startIdx = totalRows === 0 ? 0 : offset + 1;
  const endIdx = Math.min(totalRows, offset + limit);

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-950/70 backdrop-blur-sm">
      <div className="glass-dense flex h-full w-full max-w-6xl flex-col rounded-none border-l border-white/15 sm:rounded-l-[24px]">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/10 px-6 py-4">
          <div>
            <div className="flex items-center gap-2">
              <Database className="h-4 w-4 text-blue-400" />
              <h3 className="text-base font-semibold text-white">
                {title || artifact.replaceAll("_", " ").toUpperCase()}
              </h3>
              <span className="rounded-lg border border-white/15 bg-white/5 px-2 py-0.5 font-mono text-[11px] text-slate-300">
                {totalRows.toLocaleString()} records
              </span>
            </div>
            {isMismatches && (
              <p className="mt-1 text-xs text-slate-400">
                Primary-Key aligned Cell-to-Cell Diff Grid (<span className="text-rose-300">Source Value</span>{" "}
                -&gt; <span className="text-emerald-300">Target Value</span>)
              </p>
            )}
          </div>

          <button
            type="button"
            onClick={onClose}
            aria-label="Close evidence drawer"
            className="rounded-xl border border-white/15 bg-white/5 p-2 text-slate-300 transition hover:bg-white/15 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Search & Column Filter Toolbar */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/10 bg-white/[0.02] px-6 py-3">
          <div className="relative min-w-[260px] flex-1">
            <Search className="pointer-events-none absolute top-1/2 left-3.5 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setOffset(0);
              }}
              placeholder="Filter rows by primary key or cell value..."
              className="w-full rounded-xl border border-white/15 bg-slate-950/90 py-1.5 pr-3 pl-9 text-xs text-slate-100 placeholder:text-slate-500 focus:border-blue-400/60 focus:outline-none"
            />
          </div>

          {columnFilter && isMismatches && (
            <button
              type="button"
              onClick={onClearColumnFilter}
              className="inline-flex items-center gap-1.5 rounded-xl border border-violet-400/40 bg-violet-500/20 px-3 py-1.5 text-xs font-semibold text-violet-100 hover:bg-violet-500/30"
            >
              <Filter className="h-3 w-3" />
              Column: {columnFilter}
              <X className="h-3 w-3" />
            </button>
          )}
        </div>

        {/* High-Density Paginated TanStack Table */}
        <div className="flex-1 overflow-auto p-4">
          {error ? (
            <div className="rounded-xl border border-rose-500/40 bg-rose-500/15 p-4 text-sm text-rose-200">
              {error}
            </div>
          ) : loading && !pageData ? (
            <div className="flex h-48 items-center justify-center gap-2 text-sm text-slate-300">
              <Loader2 className="h-5 w-5 animate-spin text-blue-400" />
              Streaming Parquet evidence slice via DuckDB...
            </div>
          ) : (pageData?.rows.length || 0) === 0 ? (
            <div className="flex h-48 items-center justify-center text-sm text-slate-400">
              No records match this evidence filter.
            </div>
          ) : (
            <div className="overflow-x-auto rounded-2xl border border-white/10 bg-slate-950/90">
              <table className="w-full text-left text-xs">
                <thead className="sticky top-0 z-10 border-b border-white/10 bg-slate-900/95 text-[11px] font-semibold tracking-wider text-slate-300 uppercase">
                  {table.getHeaderGroups().map((hg) => (
                    <tr key={hg.id}>
                      {hg.headers.map((header) => (
                        <th key={header.id} className="whitespace-nowrap px-4 py-3">
                          {header.isPlaceholder
                            ? null
                            : flexRender(header.column.columnDef.header, header.getContext())}
                        </th>
                      ))}
                    </tr>
                  ))}
                </thead>
                <tbody className="divide-y divide-white/5">
                  {table.getRowModel().rows.map((row) => (
                    <tr key={row.id} className="transition hover:bg-white/[0.04]">
                      {row.getVisibleCells().map((cell) => (
                        <td key={cell.id} className="whitespace-nowrap px-4 py-2.5 align-top">
                          {flexRender(cell.column.columnDef.cell, cell.getContext())}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Pagination Footer */}
        <div className="flex items-center justify-between border-t border-white/10 px-6 py-3.5 text-xs text-slate-300">
          <div className="font-mono">
            Showing {startIdx.toLocaleString()} - {endIdx.toLocaleString()} of {totalRows.toLocaleString()}
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={offset === 0 || loading}
              onClick={() => setOffset((prev) => Math.max(0, prev - limit))}
              className="inline-flex items-center gap-1 rounded-xl border border-white/15 bg-white/5 px-3 py-1.5 font-medium text-slate-200 transition hover:bg-white/10 disabled:opacity-40"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
              Prev
            </button>
            <button
              type="button"
              disabled={offset + limit >= totalRows || loading}
              onClick={() => setOffset((prev) => prev + limit)}
              className="inline-flex items-center gap-1 rounded-xl border border-white/15 bg-white/5 px-3 py-1.5 font-medium text-slate-200 transition hover:bg-white/10 disabled:opacity-40"
            >
              Next
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
