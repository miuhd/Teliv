"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import React, { useEffect, useState } from "react";
import { CheckCircle2, ExternalLink, Loader2, Send, X } from "lucide-react";
import { AlmUploadResult, apiRequest, ConnectionItem } from "@/lib/api";

interface AlmUploadModalProps {
  open: boolean;
  runId: string;
  projectId: string;
  defaultConnectionId?: string;
  defaultTicketId?: string;
  onClose: () => void;
}

export function AlmUploadModal({
  open,
  runId,
  projectId,
  defaultConnectionId = "",
  defaultTicketId = "",
  onClose,
}: AlmUploadModalProps) {
  const [almConns, setAlmConns] = useState<ConnectionItem[]>([]);
  const [connectionId, setConnectionId] = useState(defaultConnectionId);
  const [ticketId, setTicketId] = useState(defaultTicketId);
  const [reportFormat, setReportFormat] = useState<"pdf" | "xlsx">("pdf");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<AlmUploadResult | null>(null);

  useEffect(() => {
    if (!open || !projectId) return;
    let cancelled = false;
    apiRequest<ConnectionItem[]>(`/api/v1/connections?project_id=${projectId}`)
      .then((list) => {
        if (cancelled) return;
        const filtered = list.filter(
          (c) => c.connector_type === "jira" || c.connector_type === "azure_devops"
        );
        setAlmConns(filtered);
        if (!defaultConnectionId && filtered.length > 0) {
          setConnectionId(filtered[0].id);
        }
      })
      .catch(() => {
        if (!cancelled) setAlmConns([]);
      });
    return () => {
      cancelled = true;
    };
  }, [open, projectId, defaultConnectionId]);

  if (!open) return null;

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!connectionId || !ticketId.trim()) {
      setError("Please select an ALM integration and enter a ticket ID.");
      return;
    }
    setSubmitting(true);
    setError("");
    setResult(null);
    try {
      const res = await apiRequest<AlmUploadResult>(`/api/v1/runs/${runId}/upload-alm`, {
        method: "POST",
        body: JSON.stringify({
          connection_id: connectionId,
          ticket_id: ticketId.trim(),
          report_format: reportFormat,
        }),
      });
      setResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to upload report to ALM");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/75 p-4 backdrop-blur-sm">
      <div className="glass-surface w-full max-w-lg p-6">
        <div className="flex items-center justify-between border-b border-white/10 pb-3.5">
          <div>
            <h3 className="text-base font-semibold text-white">Upload Report to Jira / Azure DevOps</h3>
            <p className="mt-0.5 text-xs text-slate-400">
              Attach the execution report and post a structured QA summary comment.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close modal"
            className="rounded-xl border border-white/15 bg-white/5 p-1.5 text-slate-300 hover:bg-white/10 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-4 space-y-4">
          <div>
            <label className="mb-1.5 block text-xs font-medium text-slate-300">
              ALM Connection (Jira / Azure DevOps)
            </label>
            <select
              value={connectionId}
              onChange={(e) => setConnectionId(e.target.value)}
              className="w-full rounded-xl border border-white/15 bg-slate-950/85 px-3 py-2 text-sm text-slate-100 focus:border-blue-400/60 focus:outline-none"
            >
              <option value="">Select ALM connection...</option>
              {almConns.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} ({c.connector_type === "jira" ? "Jira" : "Azure DevOps"})
                </option>
              ))}
            </select>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-300">
                Ticket / Work Item ID
              </label>
              <input
                type="text"
                value={ticketId}
                onChange={(e) => setTicketId(e.target.value)}
                placeholder="PROJ-123 or 4521"
                className="w-full rounded-xl border border-white/15 bg-slate-950/85 px-3 py-2 font-mono text-sm text-slate-100 placeholder:text-slate-500 focus:border-blue-400/60 focus:outline-none"
              />
            </div>

            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-300">
                Attachment Format
              </label>
              <select
                value={reportFormat}
                onChange={(e) => setReportFormat(e.target.value as "pdf" | "xlsx")}
                className="w-full rounded-xl border border-white/15 bg-slate-950/85 px-3 py-2 text-sm text-slate-100 focus:border-blue-400/60 focus:outline-none"
              >
                <option value="pdf">Executive PDF (.pdf)</option>
                <option value="xlsx">Multi-Sheet Excel (.xlsx)</option>
              </select>
            </div>
          </div>

          {error && (
            <div className="rounded-xl border border-rose-500/40 bg-rose-500/15 px-3.5 py-2.5 text-xs text-rose-200">
              {error}
            </div>
          )}

          {result && (
            <div className="rounded-xl border border-emerald-400/35 bg-emerald-500/15 p-3.5 text-xs text-emerald-100">
              <div className="flex items-center gap-2 font-semibold">
                <CheckCircle2 className="h-4 w-4 text-emerald-300" />
                {result.message}
              </div>
              <div className="mt-1.5 flex flex-wrap items-center gap-3 font-mono text-[11px] text-emerald-200/90">
                <span>File: {result.filename}</span>
                {result.simulated && <span>(Mock Mode)</span>}
                {result.url && (
                  <a
                    href={result.url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 underline hover:text-white"
                  >
                    Open Ticket
                    <ExternalLink className="h-3 w-3" />
                  </a>
                )}
              </div>
            </div>
          )}

          <div className="flex justify-end gap-2 border-t border-white/10 pt-3.5">
            <button
              type="button"
              onClick={onClose}
              className="rounded-xl border border-white/15 bg-white/5 px-4 py-2 text-xs font-semibold text-slate-300 hover:bg-white/10"
            >
              Close
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-4 py-2 text-xs font-semibold text-white shadow-lg shadow-blue-900/30 hover:opacity-95 disabled:opacity-50"
            >
              {submitting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
              {submitting ? "Uploading..." : "Upload Report"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
