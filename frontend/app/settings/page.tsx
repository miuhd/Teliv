"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import React, { useCallback, useEffect, useState } from "react";
import { Database, Save, Trash2, UserPlus } from "lucide-react";
import { AppShell } from "@/components/layout/AppShell";
import { useAuth } from "@/contexts/AuthContext";
import {
  apiRequest,
  ConnectionItem,
  ProjectItem,
  ProjectMemberItem,
  RoleItem,
  UserProfile,
} from "@/lib/api";

function ProjectMetadataForm({
  project,
  canEdit,
  onSaved,
  onError,
}: {
  project: ProjectItem | null;
  canEdit: boolean;
  onSaved: () => Promise<void>;
  onError: (msg: string) => void;
}) {
  const [description, setDescription] = useState(project?.description || "");
  const [alertEmails, setAlertEmails] = useState(
    (project?.default_alert_emails || []).join(", ")
  );

  async function handleSaveProject(e: React.FormEvent) {
    e.preventDefault();
    if (!project) return;
    onError("");
    const emails = alertEmails
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    try {
      await apiRequest(`/api/v1/projects/${project.id}`, {
        method: "PATCH",
        body: JSON.stringify({ description, default_alert_emails: emails }),
      });
      await onSaved();
    } catch (err) {
      onError(err instanceof Error ? err.message : "Failed to update project");
    }
  }

  return (
    <form onSubmit={handleSaveProject} className="mt-4 space-y-4">
      <div>
        <label className="mb-1.5 block text-xs font-medium text-slate-200">Description</label>
        <textarea
          rows={3}
          disabled={!canEdit}
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          className="w-full rounded-xl border border-white/15 bg-slate-950/75 px-3.5 py-2.5 text-sm text-white disabled:opacity-60 focus:border-blue-400 focus:outline-none"
        />
      </div>
      <div>
        <label className="mb-1.5 block text-xs font-medium text-slate-200">
          Default Alert Emails (comma-separated)
        </label>
        <input
          disabled={!canEdit}
          value={alertEmails}
          onChange={(e) => setAlertEmails(e.target.value)}
          placeholder="qa-alerts@company.io, data-ops@company.io"
          className="w-full rounded-xl border border-white/15 bg-slate-950/75 px-3.5 py-2.5 text-sm text-white disabled:opacity-60 focus:border-blue-400 focus:outline-none"
        />
      </div>
      {canEdit && (
        <button
          type="submit"
          className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-4 py-2 text-sm font-semibold text-white hover:brightness-110"
        >
          <Save className="h-4 w-4" /> Save Settings
        </button>
      )}
    </form>
  );
}

export default function ProjectSettingsPage() {
  const { user, activeProjectId, activeProject, hasPermission, refreshSession } = useAuth();
  const [members, setMembers] = useState<ProjectMemberItem[]>([]);
  const [allUsers, setAllUsers] = useState<UserProfile[]>([]);
  const [roles, setRoles] = useState<RoleItem[]>([]);
  const [allConnections, setAllConnections] = useState<ConnectionItem[]>([]);
  const [mappedConnIds, setMappedConnIds] = useState<string[]>([]);
  const [selectedUserId, setSelectedUserId] = useState("");
  const [selectedRoleId, setSelectedRoleId] = useState("");
  const [statusMsg, setStatusMsg] = useState("");
  const [error, setError] = useState("");

  const canManageMembers =
    Boolean(user?.is_superadmin) || hasPermission("users.create_project_scope");
  const canEditProject = Boolean(user?.is_superadmin) || hasPermission("connections.map");

  const loadSettings = useCallback(async () => {
    if (!activeProjectId || !user) return;
    setError("");
    try {
      const [memberList, roleList, mappedConns] = await Promise.all([
        apiRequest<ProjectMemberItem[]>(`/api/v1/projects/${activeProjectId}/members`),
        apiRequest<RoleItem[]>("/api/v1/roles"),
        apiRequest<ConnectionItem[]>(`/api/v1/projects/${activeProjectId}/connections`),
      ]);
      setMembers(memberList);
      setRoles(roleList);
      setMappedConnIds(mappedConns.map((c) => c.id));
      setSelectedRoleId(roleList.find((r) => r.name === "Tester")?.id || roleList[0]?.id || "");
      if (canEditProject) {
        const visibleConns = await apiRequest<ConnectionItem[]>("/api/v1/connections");
        setAllConnections(visibleConns);
      } else {
        setAllConnections(mappedConns);
      }
      if (canManageMembers) {
        const userList = await apiRequest<UserProfile[]>("/api/v1/users");
        setAllUsers(userList);
        setSelectedUserId(userList[0]?.id || "");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load project settings");
    }
  }, [activeProjectId, user, canManageMembers, canEditProject]);

  useEffect(() => {
    let cancelled = false;
    async function init() {
      await Promise.resolve();
      if (!cancelled) {
        await loadSettings();
      }
    }
    void init();
    return () => {
      cancelled = true;
    };
  }, [loadSettings]);

  async function handleSaveConnectionMappings() {
    if (!activeProjectId) return;
    setError("");
    setStatusMsg("");
    try {
      await apiRequest(`/api/v1/projects/${activeProjectId}/connections`, {
        method: "PUT",
        body: JSON.stringify({ connection_ids: mappedConnIds }),
      });
      await loadSettings();
      setStatusMsg("Mapped connections updated for this project.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to map connections");
    }
  }

  async function handleAssignMember(e: React.FormEvent) {
    e.preventDefault();
    if (!activeProjectId || !selectedUserId || !selectedRoleId) return;
    setError("");
    setStatusMsg("");
    try {
      await apiRequest(`/api/v1/projects/${activeProjectId}/members`, {
        method: "POST",
        body: JSON.stringify({ user_id: selectedUserId, role_id: selectedRoleId }),
      });
      await loadSettings();
      setStatusMsg("Member role updated for this project.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to assign member");
    }
  }

  async function handleRemoveMember(userId: string) {
    if (!activeProjectId) return;
    setError("");
    try {
      await apiRequest(`/api/v1/projects/${activeProjectId}/members/${userId}`, {
        method: "DELETE",
      });
      await loadSettings();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to remove member");
    }
  }

  return (
    <AppShell
      title={`${activeProject?.name || "Project"} — Settings`}
      subtitle="Configure team isolation, mapped connections, role assignments, and alert defaults."
    >
      {error && (
        <div className="rounded-2xl border border-rose-500/40 bg-rose-500/15 px-4 py-3 text-sm text-rose-200">
          {error}
        </div>
      )}
      {statusMsg && (
        <div className="rounded-2xl border border-emerald-500/40 bg-emerald-500/15 px-4 py-3 text-sm text-emerald-200">
          {statusMsg}
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-2">
        <section className="glass-surface p-6">
          <h2 className="font-[family-name:var(--font-space)] text-base font-semibold text-white">
            Project Metadata &amp; Alert Defaults
          </h2>
          <ProjectMetadataForm
            key={activeProject?.id || "none"}
            project={activeProject}
            canEdit={canEditProject}
            onError={setError}
            onSaved={async () => {
              await refreshSession();
              setStatusMsg("Project settings updated.");
            }}
          />
        </section>

        <section className="glass-surface p-6">
          <h2 className="font-[family-name:var(--font-space)] text-base font-semibold text-white">
            Assign Team Member
          </h2>
          {!canManageMembers ? (
            <p className="mt-3 text-sm text-slate-300">
              Only Superadmins or Project Managers can modify project membership.
            </p>
          ) : (
            <form onSubmit={handleAssignMember} className="mt-4 space-y-4">
              <div>
                <label className="mb-1.5 block text-xs font-medium text-slate-200">User</label>
                <select
                  value={selectedUserId}
                  onChange={(e) => setSelectedUserId(e.target.value)}
                  className="w-full rounded-xl border border-white/15 bg-slate-950/85 px-3.5 py-2.5 text-sm text-white focus:border-blue-400 focus:outline-none"
                >
                  {allUsers.map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.full_name} ({u.email})
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="mb-1.5 block text-xs font-medium text-slate-200">
                  Project Role
                </label>
                <select
                  value={selectedRoleId}
                  onChange={(e) => setSelectedRoleId(e.target.value)}
                  className="w-full rounded-xl border border-white/15 bg-slate-950/85 px-3.5 py-2.5 text-sm text-white focus:border-blue-400 focus:outline-none"
                >
                  {roles
                    .filter((r) => user?.is_superadmin || !r.permissions?.["roles.manage"])
                    .map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.name}
                      </option>
                    ))}
                </select>
              </div>
              <button
                type="submit"
                className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-4 py-2 text-sm font-semibold text-white hover:brightness-110"
              >
                <UserPlus className="h-4 w-4" /> Assign to Project
              </button>
            </form>
          )}
        </section>
      </div>

      {/* Project-to-Connection Mapping */}
      <section className="glass-surface p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 font-[family-name:var(--font-space)] text-base font-semibold text-white">
              <Database className="h-4 w-4 text-blue-400" /> Mapped Connections
            </h2>
            <p className="mt-0.5 text-xs text-slate-300">
              Only checked connections are visible inside {activeProject?.name || "this project"}.
            </p>
          </div>
          {canEditProject && allConnections.length > 0 && (
            <button
              type="button"
              onClick={handleSaveConnectionMappings}
              className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-4 py-2 text-xs font-semibold text-white hover:brightness-110"
            >
              <Save className="h-3.5 w-3.5" /> Save Connection Mapping
            </button>
          )}
        </div>

        <div className="mt-4 grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
          {allConnections.length === 0 ? (
            <p className="text-sm text-slate-400">
              No connections created yet. Visit Connections Hub to add one.
            </p>
          ) : (
            allConnections.map((c) => {
              const checked = mappedConnIds.includes(c.id);
              return (
                <label
                  key={c.id}
                  className={`flex cursor-pointer items-center justify-between rounded-xl border px-3.5 py-2.5 text-xs ${
                    checked
                      ? "border-blue-400/50 bg-blue-500/15 text-white"
                      : "border-white/10 bg-slate-950/60 text-slate-300"
                  }`}
                >
                  <span className="truncate pr-2">
                    <span className="block font-semibold text-white">{c.name}</span>
                    <span className="tabular-mono text-[11px] text-slate-400">
                      {c.category} · {c.connector_type}
                    </span>
                  </span>
                  <input
                    type="checkbox"
                    disabled={!canEditProject}
                    checked={checked}
                    onChange={(e) =>
                      setMappedConnIds((prev) =>
                        e.target.checked ? [...prev, c.id] : prev.filter((id) => id !== c.id)
                      )
                    }
                    className="h-4 w-4"
                  />
                </label>
              );
            })
          )}
        </div>
      </section>

      <section className="glass-dense overflow-hidden">
        <div className="border-b border-white/10 px-6 py-4">
          <h2 className="font-[family-name:var(--font-space)] text-base font-semibold text-white">
            Project Members ({members.length})
          </h2>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-white/10 bg-white/[0.03] text-xs uppercase tracking-wider text-slate-300">
              <tr>
                <th className="px-6 py-3 font-semibold">Member</th>
                <th className="px-6 py-3 font-semibold">Email</th>
                <th className="px-6 py-3 font-semibold">Assigned Role</th>
                <th className="px-6 py-3 text-right font-semibold">Remove</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/10">
              {members.map((m) => (
                <tr key={m.id} className="hover:bg-white/[0.04] transition">
                  <td className="px-6 py-3.5 font-semibold text-white">{m.user_full_name}</td>
                  <td className="px-6 py-3.5 tabular-mono text-xs text-slate-300">
                    {m.user_email}
                  </td>
                  <td className="px-6 py-3.5">
                    <span className="rounded-full border border-blue-400/35 bg-blue-500/15 px-2.5 py-0.5 text-xs font-medium text-blue-200">
                      {m.role_name}
                    </span>
                  </td>
                  <td className="px-6 py-3.5 text-right">
                    {canManageMembers && m.user_id !== user?.id && (
                      <button
                        type="button"
                        onClick={() => handleRemoveMember(m.user_id)}
                        aria-label={`Remove ${m.user_email}`}
                        className="rounded-lg border border-rose-500/30 p-1.5 text-rose-300 hover:bg-rose-500/20"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </AppShell>
  );
}
