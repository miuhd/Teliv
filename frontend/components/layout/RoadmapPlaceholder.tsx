"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import Link from "next/link";
import { ArrowRight, Lock } from "lucide-react";
import { AppShell } from "@/components/layout/AppShell";
import { useAuth } from "@/contexts/AuthContext";

export function RoadmapPlaceholder({
  title,
  subtitle,
  milestone,
  capabilities,
}: {
  title: string;
  subtitle: string;
  milestone: string;
  capabilities: string[];
}) {
  const { activeProject } = useAuth();

  return (
    <AppShell title={title} subtitle={subtitle}>
      <div className="glass-surface p-8">
        <div className="flex flex-wrap items-center justify-between gap-4 border-b border-white/10 pb-6">
          <div>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-violet-400/35 bg-violet-500/15 px-3 py-1 text-xs font-semibold text-violet-200">
              <Lock className="h-3.5 w-3.5" /> {milestone}
            </span>
            <h2 className="mt-3 font-[family-name:var(--font-space)] text-2xl font-bold text-white">
              {title}
            </h2>
            <p className="mt-1 max-w-2xl text-sm text-slate-300">
              Scoped to{" "}
              <span className="font-semibold text-white">
                {activeProject?.name || "Active Project"}
              </span>
              . Project isolation, AES-256-GCM credential vaulting, and RBAC gates are active in
              the control plane and ready for this module.
            </p>
          </div>
          <Link
            href="/analytics"
            className="inline-flex items-center gap-2 rounded-xl border border-white/15 bg-slate-950/70 px-4 py-2.5 text-sm font-medium text-white hover:bg-white/10 transition"
          >
            View Audit Ledger <ArrowRight className="h-4 w-4" />
          </Link>
        </div>

        <div className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {capabilities.map((cap) => (
            <div
              key={cap}
              className="rounded-2xl border border-white/10 bg-slate-950/65 px-4 py-3.5 text-sm text-slate-200"
            >
              {cap}
            </div>
          ))}
        </div>
      </div>
    </AppShell>
  );
}
