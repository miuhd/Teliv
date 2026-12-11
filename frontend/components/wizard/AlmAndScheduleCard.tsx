"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import React, { useMemo, useState } from "react";
import {
  CalendarClock,
  CheckCircle2,
  ExternalLink,
  Link2,
  Mail,
  Plus,
  ShieldCheck,
  X,
  XCircle,
} from "lucide-react";
import {
  AlmConfigJson,
  apiRequest,
  ConnectionItem,
  ScheduleConfigJson,
  TicketVerifyResult,
} from "@/lib/api";

interface AlmAndScheduleCardProps {
  projectId: string;
  connections: ConnectionItem[];
  almConfig: AlmConfigJson;
  emails: string[];
  scheduleConfig: ScheduleConfigJson;
  projectDefaultEmails?: string[];
  onAlmChange: (next: AlmConfigJson) => void;
  onEmailsChange: (next: string[]) => void;
  onScheduleChange: (next: ScheduleConfigJson) => void;
}

const FREQUENCIES: { key: ScheduleConfigJson["frequency"]; label: string }[] = [
  { key: "NONE", label: "None (Manual)" },
  { key: "ONCE", label: "Once" },
  { key: "DAILY", label: "Daily" },
  { key: "WEEKLY", label: "Weekly" },
];

const DAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"];
const TIMEZONES = ["UTC", "America/New_York", "America/Los_Angeles", "Europe/London", "Asia/Kolkata"];

export function AlmAndScheduleCard({
  projectId,
  connections,
  almConfig,
  emails,
  scheduleConfig,
  projectDefaultEmails = [],
  onAlmChange,
  onEmailsChange,
  onScheduleChange,
}: AlmAndScheduleCardProps) {
  const almConnections = useMemo(
    () =>
      connections.filter(
        (c) => c.connector_type === "jira" || c.connector_type === "azure_devops"
      ),
    [connections]
  );

  const [verifying, setVerifying] = useState(false);
  const [verifyFeedback, setVerifyFeedback] = useState<TicketVerifyResult | null>(null);
  const [verifyErr, setVerifyErr] = useState("");
  const [emailInput, setEmailInput] = useState("");
  const [emailErr, setEmailErr] = useState("");

  async function handleVerifyTicket() {
    if (!almConfig.connection_id || !almConfig.ticket_id?.trim()) return;
    setVerifying(true);
    setVerifyErr("");
    setVerifyFeedback(null);
    try {
      const res = await apiRequest<TicketVerifyResult>(
        `/api/v1/connections/${almConfig.connection_id}/verify-ticket?project_id=${projectId}`,
        {
          method: "POST",
          body: JSON.stringify({ ticket_id: almConfig.ticket_id.trim() }),
        }
      );
      setVerifyFeedback(res);
      if (res.verified) {
        onAlmChange({
          ...almConfig,
          ticket_id: res.ticket_id,
          title: res.title,
          status: res.status,
          url: res.url,
          simulated: res.simulated,
        });
      }
    } catch (err) {
      setVerifyErr(err instanceof Error ? err.message : "Ticket verification failed");
    } finally {
      setVerifying(false);
    }
  }

  function addEmail() {
    const trimmed = emailInput.trim().toLowerCase();
    if (!trimmed) return;
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmed)) {
      setEmailErr("Enter a valid email address");
      return;
    }
    setEmailErr("");
    if (!emails.includes(trimmed)) {
      onEmailsChange([...emails, trimmed]);
    }
    setEmailInput("");
  }

  function mergeProjectDefaults() {
    const next = new Set(emails);
    for (const e of projectDefaultEmails) {
      if (e.trim()) next.add(e.trim().toLowerCase());
    }
    onEmailsChange(Array.from(next));
  }

  const safeExternalUrl =
    almConfig.url && /^https?:\/\//i.test(almConfig.url) ? almConfig.url : "";

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
      {/* Jira / ADO Verification */}
      <div className="glass-surface p-5 space-y-3">
        <div className="flex items-center gap-2">
          <Link2 className="h-4 w-4 text-blue-400" />
          <h4 className="text-sm font-semibold text-white">Jira / Azure DevOps Ticket</h4>
        </div>

        <div className="space-y-2.5">
          <div>
            <label className="mb-1 block text-xs text-slate-300">ALM Connection</label>
            <select
              value={almConfig.connection_id || ""}
              onChange={(e) => {
                setVerifyFeedback(null);
                setVerifyErr("");
                onAlmChange({ ...almConfig, connection_id: e.target.value, title: "", status: "", url: "" });
              }}
              className="w-full rounded-xl border border-white/15 bg-slate-950/80 px-3 py-2 text-xs text-slate-100 outline-none focus:border-blue-400"
            >
              <option value="">-- Optional ALM Integration --</option>
              {almConnections.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} ({c.connector_type.toUpperCase()})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="mb-1 block text-xs text-slate-300">Ticket / Work Item ID</label>
            <div className="flex gap-2">
              <input
                type="text"
                disabled={!almConfig.connection_id}
                value={almConfig.ticket_id || ""}
                onChange={(e) => {
                  setVerifyFeedback(null);
                  onAlmChange({ ...almConfig, ticket_id: e.target.value });
                }}
                placeholder="e.g. TELIV-101 or 4521"
                className="tabular-mono flex-1 rounded-xl border border-white/15 bg-slate-950/80 px-3 py-2 text-xs text-slate-100 placeholder:text-slate-500 outline-none focus:border-blue-400 disabled:opacity-50"
              />
              <button
                type="button"
                disabled={verifying || !almConfig.connection_id || !almConfig.ticket_id?.trim()}
                onClick={handleVerifyTicket}
                className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600/90 px-3 py-2 text-xs font-medium text-white hover:bg-blue-500 disabled:opacity-45 transition"
              >
                <ShieldCheck className="h-3.5 w-3.5" />
                {verifying ? "Verifying..." : "Verify"}
              </button>
            </div>
          </div>

          {verifyErr && (
            <div className="flex items-start gap-2 rounded-xl border border-rose-400/35 bg-rose-500/15 p-2.5 text-xs text-rose-200">
              <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <span>{verifyErr}</span>
            </div>
          )}

          {verifyFeedback && !verifyFeedback.verified && (
            <div className="flex items-start gap-2 rounded-xl border border-rose-400/35 bg-rose-500/15 p-2.5 text-xs text-rose-200">
              <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <span>{verifyFeedback.message}</span>
            </div>
          )}

          {almConfig.status && (
            <div className="rounded-xl border border-emerald-400/35 bg-emerald-500/15 p-2.5 text-xs text-emerald-100 space-y-1">
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 font-semibold text-emerald-200">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  <span className="tabular-mono">{almConfig.ticket_id}</span>
                </span>
                <span className="rounded-full bg-emerald-400/20 px-2 py-0.5 text-[10px] font-medium">
                  {almConfig.status}
                  {almConfig.simulated ? " · Mock" : ""}
                </span>
              </div>
              <p className="text-[11px] text-emerald-100/90 line-clamp-2">{almConfig.title}</p>
              {safeExternalUrl && (
                <a
                  href={safeExternalUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-[11px] text-emerald-300 underline-offset-2 hover:underline"
                >
                  Open issue <ExternalLink className="h-3 w-3" />
                </a>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Email Notifications */}
      <div className="glass-surface p-5 space-y-3">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Mail className="h-4 w-4 text-violet-400" />
            <h4 className="text-sm font-semibold text-white">Notification Recipients</h4>
          </div>
          {projectDefaultEmails.length > 0 && (
            <button
              type="button"
              onClick={mergeProjectDefaults}
              className="text-[11px] font-medium text-blue-300 hover:text-blue-200"
            >
              + Project Defaults
            </button>
          )}
        </div>

        <div className="flex gap-2">
          <input
            type="email"
            value={emailInput}
            onChange={(e) => setEmailInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                addEmail();
              }
            }}
            placeholder="qa-alerts@company.com"
            className="flex-1 rounded-xl border border-white/15 bg-slate-950/80 px-3 py-2 text-xs text-slate-100 placeholder:text-slate-500 outline-none focus:border-blue-400"
          />
          <button
            type="button"
            onClick={addEmail}
            className="inline-flex items-center gap-1 rounded-xl border border-white/15 bg-white/10 px-3 py-2 text-xs font-medium text-white hover:bg-white/15 transition"
          >
            <Plus className="h-3.5 w-3.5" /> Add
          </button>
        </div>

        {emailErr && <p className="text-xs text-rose-300">{emailErr}</p>}

        <div className="flex min-h-[56px] flex-wrap content-start gap-1.5 rounded-xl border border-white/10 bg-slate-950/60 p-2.5">
          {emails.length === 0 ? (
            <span className="text-xs text-slate-400">No alert recipients added yet.</span>
          ) : (
            emails.map((email) => (
              <span
                key={email}
                className="inline-flex items-center gap-1.5 rounded-full border border-violet-400/30 bg-violet-500/15 px-2.5 py-1 text-xs text-violet-100"
              >
                {email}
                <button
                  type="button"
                  onClick={() => onEmailsChange(emails.filter((item) => item !== email))}
                  className="text-violet-300 hover:text-white"
                  aria-label={`Remove ${email}`}
                >
                  <X className="h-3 w-3" />
                </button>
              </span>
            ))
          )}
        </div>
      </div>

      {/* Schedule Selector */}
      <div className="glass-surface p-5 space-y-3">
        <div className="flex items-center gap-2">
          <CalendarClock className="h-4 w-4 text-blue-300" />
          <h4 className="text-sm font-semibold text-white">Execution Schedule</h4>
        </div>

        <div className="grid grid-cols-2 gap-1.5 rounded-xl border border-white/15 bg-slate-950/75 p-1">
          {FREQUENCIES.map((freq) => {
            const active = scheduleConfig.frequency === freq.key;
            return (
              <button
                key={freq.key}
                type="button"
                onClick={() =>
                  onScheduleChange({
                    ...scheduleConfig,
                    frequency: freq.key,
                    time: freq.key === "NONE" ? "" : scheduleConfig.time || "02:00",
                    day_of_week: freq.key === "WEEKLY" ? scheduleConfig.day_of_week || "MON" : "",
                    timezone: scheduleConfig.timezone || "UTC",
                  })
                }
                className={`rounded-lg px-2.5 py-1.5 text-xs font-medium transition ${
                  active
                    ? "bg-gradient-to-r from-blue-600 to-violet-600 text-white shadow"
                    : "text-slate-300 hover:bg-white/10 hover:text-white"
                }`}
              >
                {freq.label}
              </button>
            );
          })}
        </div>

        {scheduleConfig.frequency !== "NONE" && (
          <div className="grid grid-cols-2 gap-2 pt-1">
            <div>
              <label className="mb-1 block text-[11px] text-slate-300">Run Time</label>
              <input
                type="time"
                value={scheduleConfig.time || "02:00"}
                onChange={(e) => onScheduleChange({ ...scheduleConfig, time: e.target.value })}
                className="tabular-mono w-full rounded-xl border border-white/15 bg-slate-950/80 px-2.5 py-1.5 text-xs text-slate-100 outline-none focus:border-blue-400"
              />
            </div>

            <div>
              <label className="mb-1 block text-[11px] text-slate-300">Timezone</label>
              <select
                value={scheduleConfig.timezone || "UTC"}
                onChange={(e) => onScheduleChange({ ...scheduleConfig, timezone: e.target.value })}
                className="w-full rounded-xl border border-white/15 bg-slate-950/80 px-2.5 py-1.5 text-xs text-slate-100 outline-none focus:border-blue-400"
              >
                {TIMEZONES.map((tz) => (
                  <option key={tz} value={tz}>
                    {tz}
                  </option>
                ))}
              </select>
            </div>

            {scheduleConfig.frequency === "WEEKLY" && (
              <div className="col-span-2">
                <label className="mb-1 block text-[11px] text-slate-300">Day of Week</label>
                <div className="flex gap-1">
                  {DAYS.map((day) => (
                    <button
                      key={day}
                      type="button"
                      onClick={() => onScheduleChange({ ...scheduleConfig, day_of_week: day })}
                      className={`flex-1 rounded-lg border py-1 text-[11px] font-medium transition ${
                        (scheduleConfig.day_of_week || "MON") === day
                          ? "border-blue-400 bg-blue-500/25 text-white"
                          : "border-white/10 bg-slate-950/70 text-slate-300 hover:bg-white/10"
                      }`}
                    >
                      {day}
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
