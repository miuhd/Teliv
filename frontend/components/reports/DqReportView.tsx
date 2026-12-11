"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import React from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { CheckCircle2, MousePointerClick, ShieldAlert, XCircle } from "lucide-react";
import { DqResultEntry, TestRunDetailItem } from "@/lib/api";

interface DqReportViewProps {
  run: TestRunDetailItem;
  onInspectArtifact: (artifact: string, title: string) => void;
}

const TOOLTIP_STYLE = {
  backgroundColor: "rgba(7, 9, 23, 0.94)",
  borderColor: "rgba(255, 255, 255, 0.16)",
  borderRadius: "12px",
  color: "#F8FAFC",
  fontSize: "12px",
};

export function DqReportView({ run, onInspectArtifact }: DqReportViewProps) {
  const metrics = run.summary_metrics_json || {};
  const results = (metrics.results || []) as DqResultEntry[];

  const chartData = results.map((r) => ({
    name: r.name,
    violations: Number(r.violation_count || 0),
    passed: r.passed,
    artifact: r.artifact,
  }));

  return (
    <div className="space-y-6">
      {/* Violations Bar Chart */}
      <div className="glass-surface p-5">
        <div className="mb-3 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <ShieldAlert className="h-4 w-4 text-violet-400" />
            <h3 className="text-sm font-semibold text-white">Violations per Data Quality Rule</h3>
          </div>
          <span className="font-mono text-xs text-slate-400">
            {Number(metrics.passed_rules || 0)}/{Number(metrics.total_rules || 0)} Rules Passed
          </span>
        </div>

        <div className="h-[280px] min-w-0 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chartData} margin={{ top: 10, right: 16, left: -12, bottom: 20 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.08)" />
              <XAxis dataKey="name" tick={{ fill: "#94A3B8", fontSize: 11 }} />
              <YAxis allowDecimals={false} tick={{ fill: "#94A3B8", fontSize: 11 }} />
              <Tooltip contentStyle={TOOLTIP_STYLE} />
              <Bar
                dataKey="violations"
                name="Violations"
                radius={[6, 6, 0, 0]}
                className="cursor-pointer"
                onClick={(entry) => {
                  const payload = entry?.payload as { artifact?: string; name?: string; violations?: number } | undefined;
                  if (payload?.artifact && (payload.violations || 0) > 0) {
                    onInspectArtifact(payload.artifact, `DQ Violations: ${payload.name || payload.artifact}`);
                  }
                }}
              >
                {chartData.map((entry) => (
                  <Cell key={entry.artifact} fill={entry.passed ? "#10B981" : "#F43F5E"} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
        <p className="mt-2 flex items-center gap-1.5 text-[11px] text-slate-400">
          <MousePointerClick className="h-3.5 w-3.5 text-violet-400" />
          Click any failed bar or rule card below to inspect offending rows in the Parquet drawer.
        </p>
      </div>

      {/* Rule-by-Rule Pass/Fail Cards */}
      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
        {results.map((rule) => (
          <button
            key={rule.id}
            type="button"
            onClick={() => {
              if (!rule.passed && rule.artifact) {
                onInspectArtifact(rule.artifact, `DQ Violations: ${rule.name}`);
              }
            }}
            className={`glass-surface text-left p-5 transition ${
              rule.passed
                ? "border-emerald-400/25 hover:border-emerald-400/40"
                : "cursor-pointer border-rose-400/35 hover:bg-rose-500/10"
            }`}
          >
            <div className="flex items-start justify-between gap-2">
              <div>
                <span className="font-mono text-[10px] tracking-wider text-slate-400 uppercase">
                  {rule.rule_type}
                </span>
                <h4 className="mt-1 text-sm font-semibold text-white">{rule.name}</h4>
              </div>
              {rule.passed ? (
                <span className="inline-flex items-center gap-1 rounded-full border border-emerald-400/35 bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-300">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  PASS
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 rounded-full border border-rose-400/35 bg-rose-500/15 px-2.5 py-0.5 text-[11px] font-semibold text-rose-300">
                  <XCircle className="h-3.5 w-3.5" />
                  FAIL
                </span>
              )}
            </div>

            <div className="mt-4 flex items-center justify-between border-t border-white/10 pt-3 font-mono text-xs">
              <span className="text-slate-400">
                Col: <span className="text-slate-200">{rule.column || "(Table)"}</span>
              </span>
              <span className={rule.passed ? "text-emerald-300" : "font-semibold text-rose-300"}>
                {rule.violation_count.toLocaleString()} violations
              </span>
            </div>
          </button>
        ))}
      </div>
    </div>
  );
}
