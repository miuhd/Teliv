"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import React, { useState } from "react";
import { ArrowDown, ArrowUp, GitCompareArrows, Layers, Mail, Plus, ShieldCheck, X } from "lucide-react";
import { apiRequest, TestCaseItem, TestSuite } from "@/lib/api";

interface SuiteModalProps {
  projectId: string;
  testCases: TestCaseItem[];
  editingSuite: TestSuite | null;
  onClose: () => void;
  onSaved: (suite: TestSuite) => void;
}

export function SuiteModal({ projectId, testCases, editingSuite, onClose, onSaved }: SuiteModalProps) {
  const [name, setName] = useState(editingSuite?.name || "");
  const [description, setDescription] = useState(editingSuite?.description || "");
  const [executionMode, setExecutionMode] = useState<"PARALLEL" | "SEQUENTIAL">(
    editingSuite?.execution_mode || "PARALLEL"
  );
  const [stopOnFailure, setStopOnFailure] = useState(editingSuite?.stop_on_failure || false);
  const [selectedIds, setSelectedIds] = useState<string[]>(
    editingSuite ? editingSuite.items.map((it) => it.test_case_id) : []
  );
  const [emails, setEmails] = useState<string[]>(editingSuite?.notification_emails_json || []);
  const [emailInput, setEmailInput] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const tcMap = new Map(testCases.map((tc) => [tc.id, tc]));

  function toggleTestCase(id: string) {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  }

  function moveItem(index: number, delta: -1 | 1) {
    setSelectedIds((prev) => {
      const targetIdx = index + delta;
      if (targetIdx < 0 || targetIdx >= prev.length) return prev;
      const copy = [...prev];
      const [item] = copy.splice(index, 1);
      copy.splice(targetIdx, 0, item);
      return copy;
    });
  }

  function addEmail() {
    const clean = emailInput.trim();
    if (!clean) return;
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(clean)) {
      setError(`Invalid email format: ${clean}`);
      return;
    }
    if (!emails.some((e) => e.toLowerCase() === clean.toLowerCase())) {
      setEmails((prev) => [...prev, clean]);
    }
    setEmailInput("");
    setError("");
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) {
      setError("Suite name is required.");
      return;
    }
    if (selectedIds.length === 0) {
      setError("Select at least one Reconciliation or Data Quality test case.");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const payload = {
        project_id: projectId,
        name: name.trim(),
        description: description.trim(),
        execution_mode: executionMode,
        stop_on_failure: executionMode === "SEQUENTIAL" ? stopOnFailure : false,
        notification_emails_json: emails,
        test_case_ids: selectedIds,
      };
      const saved = editingSuite
        ? await apiRequest<TestSuite>(`/api/v1/suites/${editingSuite.id}`, {
            method: "PUT",
            body: JSON.stringify(payload),
          })
        : await apiRequest<TestSuite>("/api/v1/suites", {
            method: "POST",
            body: JSON.stringify(payload),
          });
      onSaved(saved);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save suite");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/75 p-4 backdrop-blur-md">
      <div className="glass-surface relative max-h-[90vh] w-full max-w-2xl overflow-y-auto p-6 shadow-2xl">
        <div className="flex items-start justify-between gap-4 border-b border-white/10 pb-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-blue-600/30 to-violet-600/30 text-blue-200 border border-white/15">
              <Layers className="h-5 w-5" />
            </div>
            <div>
              <h2 className="font-[family-name:var(--font-space)] text-lg font-bold text-white">
                {editingSuite ? "Edit Test Suite" : "Create Test Suite"}
              </h2>
              <p className="text-xs text-slate-300">
                Bundle Reconciliation &amp; DQ jobs for Parallel or ordered Sequential execution.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl border border-white/10 bg-white/5 p-2 text-slate-300 hover:bg-white/10 hover:text-white transition"
            aria-label="Close modal"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-5 space-y-5">
          {error && (
            <div className="rounded-xl border border-rose-500/40 bg-rose-500/15 px-3.5 py-2.5 text-xs text-rose-200">
              {error}
            </div>
          )}

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-300">Suite Name</label>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g., Nightly Finance Recon + DQ"
                className="w-full rounded-xl border border-white/15 bg-slate-950/75 px-3.5 py-2 text-sm text-white placeholder-slate-500 focus:border-blue-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-300">Execution Mode</label>
              <div className="grid grid-cols-2 gap-1.5 rounded-xl border border-white/15 bg-slate-950/75 p-1">
                {(["PARALLEL", "SEQUENTIAL"] as const).map((mode) => (
                  <button
                    key={mode}
                    type="button"
                    onClick={() => setExecutionMode(mode)}
                    className={`rounded-lg py-1.5 text-xs font-semibold transition ${
                      executionMode === mode
                        ? "bg-gradient-to-r from-blue-600 to-violet-600 text-white shadow"
                        : "text-slate-300 hover:text-white"
                    }`}
                  >
                    {mode === "PARALLEL" ? "Parallel" : "Sequential"}
                  </button>
                ))}
              </div>
            </div>
          </div>

          <div>
            <label className="mb-1.5 block text-xs font-medium text-slate-300">Description</label>
            <input
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Optional description of suite SLA and scope"
              className="w-full rounded-xl border border-white/15 bg-slate-950/75 px-3.5 py-2 text-sm text-white placeholder-slate-500 focus:border-blue-500 focus:outline-none"
            />
          </div>

          {executionMode === "SEQUENTIAL" && (
            <div className="flex items-center justify-between rounded-2xl border border-amber-400/25 bg-amber-500/10 px-4 py-3">
              <div>
                <p className="text-xs font-semibold text-amber-100">Stop on Failure</p>
                <p className="text-[11px] text-amber-200/80">
                  Immediately skip remaining queued tests if any step ends in FAIL or ERROR.
                </p>
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={stopOnFailure}
                onClick={() => setStopOnFailure((v) => !v)}
                className={`relative h-6 w-11 rounded-full transition ${
                  stopOnFailure ? "bg-amber-500" : "bg-slate-700"
                }`}
              >
                <span
                  className={`absolute top-0.5 left-0.5 h-5 w-5 rounded-full bg-white transition ${
                    stopOnFailure ? "translate-x-5" : "translate-x-0"
                  }`}
                />
              </button>
            </div>
          )}

          {/* Available Project Test Cases */}
          <div>
            <label className="mb-2 block text-xs font-medium text-slate-300">
              Select Project Tests ({selectedIds.length} selected)
            </label>
            {testCases.length === 0 ? (
              <div className="rounded-xl border border-white/10 bg-slate-950/65 p-4 text-xs text-slate-400">
                No test cases found in this project. Create Reconciliation or Data Quality tests first.
              </div>
            ) : (
              <div className="max-h-44 overflow-y-auto rounded-xl border border-white/15 bg-slate-950/75 divide-y divide-white/10">
                {testCases.map((tc) => {
                  const checked = selectedIds.includes(tc.id);
                  return (
                    <label
                      key={tc.id}
                      className="flex cursor-pointer items-center justify-between px-3.5 py-2.5 hover:bg-white/[0.04] transition"
                    >
                      <div className="flex items-center gap-3">
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleTestCase(tc.id)}
                          className="h-4 w-4 rounded border-white/20 bg-slate-900 text-blue-600"
                        />
                        <span className="text-xs font-medium text-white">{tc.name}</span>
                      </div>
                      <span
                        className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                          tc.test_type === "DATA_QUALITY"
                            ? "bg-violet-500/20 text-violet-200 border border-violet-400/30"
                            : "bg-blue-500/20 text-blue-200 border border-blue-400/30"
                        }`}
                      >
                        {tc.test_type === "DATA_QUALITY" ? (
                          <ShieldCheck className="h-3 w-3" />
                        ) : (
                          <GitCompareArrows className="h-3 w-3" />
                        )}
                        {tc.test_type === "DATA_QUALITY" ? "DQ" : "Recon"}
                      </span>
                    </label>
                  );
                })}
              </div>
            )}
          </div>

          {/* Execution Order List (for Sequential ordering & visibility) */}
          {selectedIds.length > 0 && (
            <div>
              <label className="mb-2 block text-xs font-medium text-slate-300">
                {executionMode === "SEQUENTIAL" ? "Sequential Execution Order" : "Bundled Execution Order"}
              </label>
              <div className="space-y-1.5 rounded-xl border border-white/15 bg-slate-950/75 p-2.5">
                {selectedIds.map((id, idx) => {
                  const tc = tcMap.get(id);
                  return (
                    <div
                      key={id}
                      className="flex items-center justify-between rounded-lg border border-white/10 bg-white/[0.04] px-3 py-1.5"
                    >
                      <div className="flex items-center gap-2.5">
                        <span className="tabular-mono text-xs font-semibold text-blue-300">#{idx + 1}</span>
                        <span className="text-xs text-white">{tc?.name || id}</span>
                      </div>
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => moveItem(idx, -1)}
                          disabled={idx === 0}
                          className="rounded p-1 text-slate-300 hover:bg-white/10 disabled:opacity-30"
                          title="Move up"
                        >
                          <ArrowUp className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => moveItem(idx, 1)}
                          disabled={idx === selectedIds.length - 1}
                          className="rounded p-1 text-slate-300 hover:bg-white/10 disabled:opacity-30"
                          title="Move down"
                        >
                          <ArrowDown className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* Email Notification Recipients */}
          <div>
            <label className="mb-1.5 block text-xs font-medium text-slate-300">
              Email Notifications on Suite Completion (Optional)
            </label>
            <div className="flex gap-2">
              <div className="relative flex-1">
                <Mail className="pointer-events-none absolute top-2.5 left-3 h-4 w-4 text-slate-400" />
                <input
                  value={emailInput}
                  onChange={(e) => setEmailInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      addEmail();
                    }
                  }}
                  placeholder="qa-alerts@company.com"
                  className="w-full rounded-xl border border-white/15 bg-slate-950/75 py-2 pr-3 pl-9 text-xs text-white placeholder-slate-500 focus:border-blue-500 focus:outline-none"
                />
              </div>
              <button
                type="button"
                onClick={addEmail}
                className="inline-flex items-center gap-1 rounded-xl border border-white/15 bg-white/10 px-3 py-2 text-xs font-semibold text-white hover:bg-white/15 transition"
              >
                <Plus className="h-3.5 w-3.5" /> Add
              </button>
            </div>
            {emails.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1.5">
                {emails.map((em) => (
                  <span
                    key={em}
                    className="inline-flex items-center gap-1.5 rounded-full border border-blue-400/30 bg-blue-500/15 px-2.5 py-0.5 text-xs text-blue-200"
                  >
                    {em}
                    <button
                      type="button"
                      onClick={() => setEmails((prev) => prev.filter((x) => x !== em))}
                      className="text-blue-200 hover:text-white"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </span>
                ))}
              </div>
            )}
          </div>

          <div className="flex items-center justify-end gap-3 border-t border-white/10 pt-4">
            <button
              type="button"
              onClick={onClose}
              className="rounded-xl border border-white/15 bg-white/5 px-4 py-2 text-xs font-semibold text-slate-200 hover:bg-white/10 transition"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-5 py-2 text-xs font-semibold text-white hover:brightness-110 disabled:opacity-50 transition"
            >
              {saving ? "Saving..." : editingSuite ? "Save Changes" : "Create Suite"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
