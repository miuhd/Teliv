"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import React, { useState } from "react";
import { CalendarClock, Mail, Plus, X } from "lucide-react";
import { apiRequest, ScheduleItem, TestCaseItem, TestSuite } from "@/lib/api";

const DAYS_OF_WEEK = [
  { value: 0, label: "Monday" },
  { value: 1, label: "Tuesday" },
  { value: 2, label: "Wednesday" },
  { value: 3, label: "Thursday" },
  { value: 4, label: "Friday" },
  { value: 5, label: "Saturday" },
  { value: 6, label: "Sunday" },
];

const TIMEZONES = [
  "UTC",
  "Asia/Kolkata",
  "America/New_York",
  "America/Los_Angeles",
  "Europe/London",
  "Europe/Berlin",
  "Asia/Singapore",
  "Australia/Sydney",
];

export function ScheduleModal({
  projectId,
  testCases,
  suites,
  editingSchedule,
  onClose,
  onSaved,
}: {
  projectId: string;
  testCases: TestCaseItem[];
  suites: TestSuite[];
  editingSchedule: ScheduleItem | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [name, setName] = useState(editingSchedule?.name || "");
  const [targetType, setTargetType] = useState<"TEST_CASE" | "TEST_SUITE">(
    editingSchedule?.target_type || (suites.length > 0 ? "TEST_SUITE" : "TEST_CASE")
  );
  const [targetId, setTargetId] = useState(
    editingSchedule?.target_id ||
      (suites.length > 0 ? suites[0].id : testCases.length > 0 ? testCases[0].id : "")
  );
  const [frequency, setFrequency] = useState<"ONCE" | "DAILY" | "WEEKLY">(
    editingSchedule?.frequency || "DAILY"
  );
  const [runTime, setRunTime] = useState(editingSchedule?.run_time || "02:00");
  const [dayOfWeek, setDayOfWeek] = useState<number>(editingSchedule?.day_of_week ?? 0);
  const [timezone, setTimezone] = useState(editingSchedule?.timezone || "UTC");
  const [emails, setEmails] = useState<string[]>(editingSchedule?.notification_emails_json || []);
  const [emailInput, setEmailInput] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const availableTargets = targetType === "TEST_SUITE" ? suites : testCases;

  function handleTargetTypeChange(nextType: "TEST_CASE" | "TEST_SUITE") {
    setTargetType(nextType);
    const list = nextType === "TEST_SUITE" ? suites : testCases;
    setTargetId(list[0]?.id || "");
  }

  function addEmail() {
    const clean = emailInput.trim();
    if (!clean) return;
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(clean)) {
      setError(`Invalid email address: ${clean}`);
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
      setError("Schedule name is required.");
      return;
    }
    if (!targetId) {
      setError(`Select a ${targetType === "TEST_SUITE" ? "Test Suite" : "Test Case"} target.`);
      return;
    }
    setSaving(true);
    setError("");
    try {
      const payload = {
        project_id: projectId,
        name: name.trim(),
        target_type: targetType,
        target_id: targetId,
        frequency,
        run_time: runTime,
        day_of_week: frequency === "WEEKLY" ? dayOfWeek : null,
        timezone,
        notification_emails_json: emails,
      };
      if (editingSchedule) {
        await apiRequest(`/api/v1/schedules/${editingSchedule.id}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
      } else {
        await apiRequest("/api/v1/schedules", {
          method: "POST",
          body: JSON.stringify(payload),
        });
      }
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save schedule");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/75 p-4 backdrop-blur-md">
      <div className="glass-surface max-h-[90vh] w-full max-w-xl overflow-y-auto p-6 shadow-2xl">
        <div className="flex items-start justify-between gap-4 border-b border-white/10 pb-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-white/15 bg-gradient-to-br from-blue-600/30 to-violet-600/30 text-blue-200">
              <CalendarClock className="h-5 w-5" />
            </div>
            <div>
              <h2 className="font-[family-name:var(--font-space)] text-lg font-bold text-white">
                {editingSchedule ? "Edit Schedule" : "New Automated Schedule"}
              </h2>
              <p className="text-xs text-slate-300">
                Dispatch recurring Celery Beat jobs across Timezones with optional email alerts.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl border border-white/10 bg-white/5 p-2 text-slate-300 hover:bg-white/10 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-5 space-y-4">
          {error && (
            <div className="rounded-xl border border-rose-500/40 bg-rose-500/15 px-3.5 py-2.5 text-xs text-rose-200">
              {error}
            </div>
          )}

          <div>
            <label className="mb-1.5 block text-xs font-medium text-slate-300">Schedule Name</label>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g., Daily Midnight Ledger Reconciliation"
              className="w-full rounded-xl border border-white/15 bg-slate-950/75 px-3.5 py-2 text-sm text-white placeholder-slate-500 focus:border-blue-500 focus:outline-none"
            />
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-300">Target Type</label>
              <div className="grid grid-cols-2 gap-1.5 rounded-xl border border-white/15 bg-slate-950/75 p-1">
                {(["TEST_CASE", "TEST_SUITE"] as const).map((tt) => (
                  <button
                    key={tt}
                    type="button"
                    onClick={() => handleTargetTypeChange(tt)}
                    className={`rounded-lg py-1.5 text-xs font-semibold transition ${
                      targetType === tt
                        ? "bg-gradient-to-r from-blue-600 to-violet-600 text-white shadow"
                        : "text-slate-300 hover:text-white"
                    }`}
                  >
                    {tt === "TEST_CASE" ? "Test Case" : "Test Suite"}
                  </button>
                ))}
              </div>
            </div>

            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-300">Target Resource</label>
              <select
                value={targetId}
                onChange={(e) => setTargetId(e.target.value)}
                className="w-full rounded-xl border border-white/15 bg-slate-950/90 px-3 py-2 text-xs text-white focus:border-blue-500 focus:outline-none"
              >
                {availableTargets.length === 0 ? (
                  <option value="">No items available</option>
                ) : (
                  availableTargets.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name}
                    </option>
                  ))
                )}
              </select>
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-3">
            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-300">Frequency</label>
              <select
                value={frequency}
                onChange={(e) => setFrequency(e.target.value as "ONCE" | "DAILY" | "WEEKLY")}
                className="w-full rounded-xl border border-white/15 bg-slate-950/90 px-3 py-2 text-xs text-white focus:border-blue-500 focus:outline-none"
              >
                <option value="ONCE">Once</option>
                <option value="DAILY">Daily</option>
                <option value="WEEKLY">Weekly</option>
              </select>
            </div>

            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-300">Run Time (24h)</label>
              <input
                type="time"
                value={runTime}
                onChange={(e) => setRunTime(e.target.value)}
                className="w-full rounded-xl border border-white/15 bg-slate-950/90 px-3 py-2 tabular-mono text-xs text-white focus:border-blue-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-300">Timezone</label>
              <select
                value={timezone}
                onChange={(e) => setTimezone(e.target.value)}
                className="w-full rounded-xl border border-white/15 bg-slate-950/90 px-3 py-2 text-xs text-white focus:border-blue-500 focus:outline-none"
              >
                {TIMEZONES.map((tz) => (
                  <option key={tz} value={tz}>
                    {tz}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {frequency === "WEEKLY" && (
            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-300">Day of Week</label>
              <select
                value={dayOfWeek}
                onChange={(e) => setDayOfWeek(Number(e.target.value))}
                className="w-full rounded-xl border border-white/15 bg-slate-950/90 px-3 py-2 text-xs text-white focus:border-blue-500 focus:outline-none"
              >
                {DAYS_OF_WEEK.map((d) => (
                  <option key={d.value} value={d.value}>
                    {d.label}
                  </option>
                ))}
              </select>
            </div>
          )}

          <div>
            <label className="mb-1.5 block text-xs font-medium text-slate-300">
              Email Notification Recipients (Optional)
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
                  placeholder="alerts@company.com"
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
              {saving ? "Saving..." : editingSchedule ? "Save Changes" : "Create Schedule"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
