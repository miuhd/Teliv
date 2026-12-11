"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import React, { useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  ChevronDown,
  ChevronUp,
  Eye,
  GitCompare,
  Layers,
  MousePointerClick,
  ShieldCheck,
  Users,
} from "lucide-react";
import {
  apiRequest,
  DuplicateBreakdownItem,
  EvidencePageResponse,
  NullSummaryEntry,
  TestRunDetailItem,
} from "@/lib/api";

interface ReconChartsGridProps {
  run: TestRunDetailItem;
  onInspectArtifact: (artifact: string, title: string, columnFilter?: string) => void;
}

const TOOLTIP_STYLE = {
  backgroundColor: "rgba(7, 9, 23, 0.94)",
  borderColor: "rgba(255, 255, 255, 0.16)",
  borderRadius: "12px",
  color: "#F8FAFC",
  fontSize: "12px",
};

export function ReconChartsGrid({ run, onInspectArtifact }: ReconChartsGridProps) {
  const metrics = run.summary_metrics_json || {};
  const srcDupBreakdown = (metrics.source_duplicate_breakdown || []) as DuplicateBreakdownItem[];
  const tgtDupBreakdown = (metrics.target_duplicate_breakdown || []) as DuplicateBreakdownItem[];

  const srcOrphans = Number(metrics.source_orphan_count || 0);
  const tgtOrphans = Number(metrics.target_orphan_count || 0);
  const exactMatches = Number(metrics.exact_match_count || 0);
  const mismatchedKeys = Number(metrics.mismatched_key_count || 0);

  const colMismatches = (metrics.column_mismatch_counts || {}) as Record<string, number>;
  const nullSummary = (metrics.null_summary || {}) as Record<string, NullSummaryEntry>;
  const showNullPanel =
    run.validations_json?.null !== false && Object.keys(nullSummary).length > 0;

  const [sampleOpen, setSampleOpen] = useState(false);
  const [matchedSample, setMatchedSample] = useState<EvidencePageResponse | null>(null);

  useEffect(() => {
    if (!sampleOpen || matchedSample) return;
    let cancelled = false;
    apiRequest<EvidencePageResponse>(`/api/v1/runs/${run.id}/evidence/matched_sample?offset=0&limit=10`)
      .then((res) => {
        if (!cancelled) setMatchedSample(res);
      })
      .catch(() => {
        // leave empty if unavailable
      });
    return () => {
      cancelled = true;
    };
  }, [sampleOpen, matchedSample, run.id]);

  // Combine key-wise duplicates for chart
  const dupChartData = [
    ...srcDupBreakdown.slice(0, 8).map((d) => ({
      name: `SRC: ${d.key}`,
      count: d.count,
      side: "source_duplicates",
      label: "Source Duplicate Keys",
    })),
    ...tgtDupBreakdown.slice(0, 8).map((d) => ({
      name: `TGT: ${d.key}`,
      count: d.count,
      side: "target_duplicates",
      label: "Target Duplicate Keys",
    })),
  ];

  const orphanChartData = [
    { name: "Source Orphans", count: srcOrphans, artifact: "source_orphans", fill: "#F43F5E" },
    { name: "Target Orphans", count: tgtOrphans, artifact: "target_orphans", fill: "#FB923C" },
  ];

  const colMismatchData = Object.entries(colMismatches).map(([col, count]) => ({
    column: col,
    mismatches: Number(count || 0),
  }));

  const matchedVsMismatchData = [
    { name: "Exact Matches", count: exactMatches, artifact: "matched_sample", fill: "#10B981" },
    { name: "Mismatched Keys", count: mismatchedKeys, artifact: "mismatches", fill: "#F43F5E" },
  ];

  const nullChartData = Object.entries(nullSummary).map(([col, stats]) => ({
    column: col,
    source_nulls: stats.source_nulls,
    target_nulls: stats.target_nulls,
  }));

  return (
    <div className="space-y-6">
      <div className="grid gap-6 lg:grid-cols-2">
        {/* 1. Key-Wise Duplicates Chart (Source & Target) */}
        <div className="glass-surface p-5">
          <div className="mb-3 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Users className="h-4 w-4 text-violet-400" />
              <h3 className="text-sm font-semibold text-white">Duplicates Breakdown (Source &amp; Target)</h3>
            </div>
            <div className="flex items-center gap-2 text-[11px]">
              <button
                type="button"
                onClick={() => onInspectArtifact("source_duplicates", "Source Duplicate Records")}
                className="rounded-lg border border-white/15 bg-white/5 px-2 py-1 text-slate-300 hover:bg-white/10"
              >
                Source ({Number(metrics.source_duplicate_keys || 0)})
              </button>
              <button
                type="button"
                onClick={() => onInspectArtifact("target_duplicates", "Target Duplicate Records")}
                className="rounded-lg border border-white/15 bg-white/5 px-2 py-1 text-slate-300 hover:bg-white/10"
              >
                Target ({Number(metrics.target_duplicate_keys || 0)})
              </button>
            </div>
          </div>

          {dupChartData.length === 0 ? (
            <div className="flex h-[280px] items-center justify-center rounded-2xl border border-emerald-400/20 bg-emerald-500/5 text-xs text-emerald-300">
              Zero duplicate primary keys detected on Source or Target.
            </div>
          ) : (
            <div className="h-[280px] min-w-0 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={dupChartData} margin={{ top: 10, right: 16, left: -12, bottom: 20 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.08)" />
                  <XAxis dataKey="name" tick={{ fill: "#94A3B8", fontSize: 11 }} />
                  <YAxis allowDecimals={false} tick={{ fill: "#94A3B8", fontSize: 11 }} />
                  <Tooltip contentStyle={TOOLTIP_STYLE} />
                  <Bar
                    dataKey="count"
                    name="Occurrences"
                    radius={[6, 6, 0, 0]}
                    className="cursor-pointer"
                    onClick={(entry) => {
                      const payload = entry?.payload as { side?: string; label?: string } | undefined;
                      if (payload?.side) {
                        onInspectArtifact(payload.side, payload.label || "Duplicate Records");
                      }
                    }}
                  >
                    {dupChartData.map((entry, idx) => (
                      <Cell
                        key={`${entry.name}-${idx}`}
                        fill={entry.side === "source_duplicates" ? "#7C3AED" : "#3B82F6"}
                      />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
          <p className="mt-2 flex items-center gap-1.5 text-[11px] text-slate-400">
            <MousePointerClick className="h-3.5 w-3.5 text-blue-400" />
            Click any bar to inspect duplicate rows in the evidence drawer.
          </p>
        </div>

        {/* 2. Orphan Records Bar Chart (Source vs Target) */}
        <div className="glass-surface p-5">
          <div className="mb-3 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Layers className="h-4 w-4 text-rose-400" />
              <h3 className="text-sm font-semibold text-white">Orphan Records (Source vs Target)</h3>
            </div>
            <span className="font-mono text-xs text-slate-400">
              {srcOrphans + tgtOrphans} total orphans
            </span>
          </div>

          <div className="h-[280px] min-w-0 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={orphanChartData} margin={{ top: 10, right: 16, left: -12, bottom: 20 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.08)" />
                <XAxis dataKey="name" tick={{ fill: "#94A3B8", fontSize: 11 }} />
                <YAxis allowDecimals={false} tick={{ fill: "#94A3B8", fontSize: 11 }} />
                <Tooltip contentStyle={TOOLTIP_STYLE} />
                <Bar
                  dataKey="count"
                  name="Orphan Keys"
                  radius={[8, 8, 0, 0]}
                  className="cursor-pointer"
                  onClick={(entry) => {
                    const payload = entry?.payload as { artifact?: string; name?: string } | undefined;
                    if (payload?.artifact) {
                      onInspectArtifact(payload.artifact, payload.name || "Orphan Records");
                    }
                  }}
                >
                  {orphanChartData.map((item) => (
                    <Cell key={item.artifact} fill={item.fill} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
          <p className="mt-2 flex items-center gap-1.5 text-[11px] text-slate-400">
            <MousePointerClick className="h-3.5 w-3.5 text-rose-400" />
            Click Source or Target Orphans bar to inspect unmatched primary keys.
          </p>
        </div>

        {/* 3. Column-Level Mismatches Breakdown */}
        <div className="glass-surface p-5">
          <div className="mb-3 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <GitCompare className="h-4 w-4 text-amber-400" />
              <h3 className="text-sm font-semibold text-white">Column-Level Cell Mismatches</h3>
            </div>
            <button
              type="button"
              onClick={() => onInspectArtifact("mismatches", "All Cell Mismatches")}
              className="rounded-lg border border-rose-400/30 bg-rose-500/15 px-2.5 py-1 text-[11px] font-semibold text-rose-200 hover:bg-rose-500/25"
            >
              Open Diff Grid ({mismatchedKeys})
            </button>
          </div>

          {colMismatchData.length === 0 ? (
            <div className="flex h-[280px] items-center justify-center rounded-2xl border border-white/10 bg-white/[0.02] text-xs text-slate-400">
              No non-key column mappings configured for diff comparison.
            </div>
          ) : (
            <div className="h-[280px] min-w-0 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={colMismatchData} margin={{ top: 10, right: 16, left: -12, bottom: 20 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.08)" />
                  <XAxis dataKey="column" tick={{ fill: "#94A3B8", fontSize: 11 }} />
                  <YAxis allowDecimals={false} tick={{ fill: "#94A3B8", fontSize: 11 }} />
                  <Tooltip contentStyle={TOOLTIP_STYLE} />
                  <Bar
                    dataKey="mismatches"
                    name="Mismatched Rows"
                    fill="#F43F5E"
                    radius={[6, 6, 0, 0]}
                    className="cursor-pointer"
                    onClick={(entry) => {
                      const payload = entry?.payload as { column?: string } | undefined;
                      if (payload?.column) {
                        onInspectArtifact(
                          "mismatches",
                          `Mismatches in "${payload.column}"`,
                          payload.column
                        );
                      }
                    }}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
          <p className="mt-2 flex items-center gap-1.5 text-[11px] text-slate-400">
            <MousePointerClick className="h-3.5 w-3.5 text-amber-400" />
            Click any column bar to launch the Cell-to-Cell Diff Grid filtered to that column.
          </p>
        </div>

        {/* 4. Matched vs Mismatched Counts + Expandable 10-Record Sample Preview */}
        <div className="glass-surface p-5">
          <div className="mb-3 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-emerald-400" />
              <h3 className="text-sm font-semibold text-white">Matched Counts &amp; Sample</h3>
            </div>
            <button
              type="button"
              onClick={() => setSampleOpen((v) => !v)}
              className="inline-flex items-center gap-1 rounded-lg border border-emerald-400/30 bg-emerald-500/15 px-2.5 py-1 text-[11px] font-semibold text-emerald-200 hover:bg-emerald-500/25"
            >
              <Eye className="h-3 w-3" />
              10-Row Sample Preview
              {sampleOpen ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
            </button>
          </div>

          <div className="h-[280px] min-w-0 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={matchedVsMismatchData} margin={{ top: 10, right: 16, left: -12, bottom: 20 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.08)" />
                <XAxis dataKey="name" tick={{ fill: "#94A3B8", fontSize: 11 }} />
                <YAxis allowDecimals={false} tick={{ fill: "#94A3B8", fontSize: 11 }} />
                <Tooltip contentStyle={TOOLTIP_STYLE} />
                <Bar
                  dataKey="count"
                  name="Keys"
                  radius={[8, 8, 0, 0]}
                  className="cursor-pointer"
                  onClick={(entry) => {
                    const payload = entry?.payload as { artifact?: string; name?: string } | undefined;
                    if (payload?.artifact) {
                      onInspectArtifact(payload.artifact, payload.name || "Matched Sample");
                    }
                  }}
                >
                  {matchedVsMismatchData.map((item) => (
                    <Cell key={item.artifact} fill={item.fill} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
          <p className="mt-2 flex items-center gap-1.5 text-[11px] text-slate-400">
            <MousePointerClick className="h-3.5 w-3.5 text-emerald-400" />
            Click a bar to open the full evidence drawer, or toggle the 10-row matched preview below.
          </p>
        </div>
      </div>

      {/* Expandable 10-Record Matched Sample Preview Table */}
      {sampleOpen && (
        <div className="glass-dense overflow-hidden p-5">
          <div className="mb-3 flex items-center justify-between">
            <h4 className="text-sm font-semibold text-emerald-200">
              Matched Records Sample Preview (Top 10 Exact Matches)
            </h4>
            <span className="font-mono text-xs text-slate-400">
              {matchedSample?.rows.length || 0} rows shown
            </span>
          </div>
          {matchedSample && matchedSample.rows.length > 0 ? (
            <div className="overflow-x-auto rounded-xl border border-white/10">
              <table className="w-full text-left font-mono text-xs">
                <thead className="border-b border-white/10 bg-white/[0.04] text-[11px] text-slate-300 uppercase">
                  <tr>
                    {matchedSample.columns.map((c) => (
                      <th key={c} className="whitespace-nowrap px-3 py-2">
                        {c}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/5">
                  {matchedSample.rows.map((row, idx) => (
                    <tr key={idx} className="hover:bg-white/[0.03]">
                      {matchedSample.columns.map((c) => (
                        <td key={c} className="whitespace-nowrap px-3 py-2 text-slate-200">
                          {row[c] === null || row[c] === undefined ? "NULL" : String(row[c])}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="text-xs text-slate-400">No exact matched rows available in sample artifact.</p>
          )}
        </div>
      )}

      {/* 5. Null Validation Panel */}
      {showNullPanel && (
        <div className="glass-surface p-5">
          <div className="mb-4 flex items-center justify-between">
            <div>
              <h3 className="text-sm font-semibold text-white">Null Count Validation (Source vs Target)</h3>
              <p className="text-xs text-slate-400">
                Column-by-column NULL comparison across filtered Source and Target datasets.
              </p>
            </div>
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            <div className="h-[280px] min-w-0 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={nullChartData} margin={{ top: 10, right: 16, left: -12, bottom: 20 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.08)" />
                  <XAxis dataKey="column" tick={{ fill: "#94A3B8", fontSize: 11 }} />
                  <YAxis allowDecimals={false} tick={{ fill: "#94A3B8", fontSize: 11 }} />
                  <Tooltip contentStyle={TOOLTIP_STYLE} />
                  <Legend wrapperStyle={{ fontSize: "11px" }} />
                  <Bar dataKey="source_nulls" name="Source Nulls" fill="#3B82F6" radius={[4, 4, 0, 0]} />
                  <Bar dataKey="target_nulls" name="Target Nulls" fill="#8B5CF6" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>

            <div className="glass-dense overflow-auto rounded-2xl border border-white/10">
              <table className="w-full text-left font-mono text-xs">
                <thead className="border-b border-white/10 bg-white/[0.04] text-[11px] text-slate-400 uppercase">
                  <tr>
                    <th className="px-4 py-2.5">Column</th>
                    <th className="px-4 py-2.5 text-right">Source Nulls</th>
                    <th className="px-4 py-2.5 text-right">Target Nulls</th>
                    <th className="px-4 py-2.5 text-right">Diff</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/5">
                  {Object.entries(nullSummary).map(([col, stats]) => (
                    <tr key={col} className="hover:bg-white/[0.03]">
                      <td className="px-4 py-2 font-semibold text-slate-100">{col}</td>
                      <td className="px-4 py-2 text-right text-slate-300">{stats.source_nulls}</td>
                      <td className="px-4 py-2 text-right text-slate-300">{stats.target_nulls}</td>
                      <td
                        className={`px-4 py-2 text-right font-semibold ${
                          stats.diff === 0 ? "text-emerald-300" : "text-amber-300"
                        }`}
                      >
                        {stats.diff > 0 ? `+${stats.diff}` : stats.diff}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
