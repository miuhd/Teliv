"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import React, { useCallback, useEffect, useState } from "react";
import { Check, Plus, Shield, Trash2, UserPlus, Users, X } from "lucide-react";
import { AppShell } from "@/components/layout/AppShell";
import { useAuth } from "@/contexts/AuthContext";
import { apiRequest, PERMISSION_LABELS, RoleItem, UserProfile } from "@/lib/api";

export default function UsersAndRolesPage() {
  const { user, projects, activeProjectId, hasPermission } = useAuth();
  const [tab, setTab] = useState<"users" | "roles">("users");
  const [users, setUsers] = useState<UserProfile[]>([]);
  const [roles, setRoles] = useState<RoleItem[]>([]);
  const [error, setError] = useState("");

  // Create User modal state
  const [showUserModal, setShowUserModal] = useState(false);
  const [uEmail, setUEmail] = useState("");
  const [uName, setUName] = useState("");
  const [uPass, setUPass] = useState("");
  const [uProjectId, setUProjectId] = useState("");
  const [uRoleId, setURoleId] = useState("");

  // Create/Edit Role modal state
  const [showRoleModal, setShowRoleModal] = useState(false);
  const [editingRole, setEditingRole] = useState<RoleItem | null>(null);
  const [rName, setRName] = useState("");
  const [rDesc, setRDesc] = useState("");
  const [rPerms, setRPerms] = useState<Record<string, boolean>>({});

  const canManageUsers =
    Boolean(user?.is_superadmin) ||
    hasPermission("users.manage") ||
    hasPermission("users.create_project_scope");
  const canManageRoles = Boolean(user?.is_superadmin) || hasPermission("roles.manage");

  const loadData = useCallback(async () => {
    if (!user) return;
    setError("");
    try {
      const roleList = await apiRequest<RoleItem[]>("/api/v1/roles");
      setRoles(roleList);
      if (canManageUsers) {
        const userList = await apiRequest<UserProfile[]>("/api/v1/users");
        setUsers(userList);
      } else {
        setUsers([]);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load identity data");
    }
  }, [user, canManageUsers]);

  useEffect(() => {
    let cancelled = false;
    async function init() {
      await Promise.resolve();
      if (!cancelled) {
        await loadData();
      }
    }
    void init();
    return () => {
      cancelled = true;
    };
  }, [loadData]);

  function openNewUserModal() {
    setUEmail("");
    setUName("");
    setUPass("");
    setUProjectId(activeProjectId || projects[0]?.id || "");
    const defaultTester = roles.find((r) => r.name === "Tester") || roles[0];
    setURoleId(defaultTester?.id || "");
    setShowUserModal(true);
  }

  async function handleCreateUser(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    try {
      await apiRequest("/api/v1/users", {
        method: "POST",
        body: JSON.stringify({
          email: uEmail.trim(),
          full_name: uName.trim(),
          password: uPass,
          project_id: uProjectId || null,
          role_id: uRoleId || null,
        }),
      });
      setShowUserModal(false);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create user");
    }
  }

  async function toggleUserActive(target: UserProfile) {
    setError("");
    try {
      await apiRequest(`/api/v1/users/${target.id}`, {
        method: "PATCH",
        body: JSON.stringify({ is_active: !target.is_active }),
      });
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update user");
    }
  }

  function openCreateRoleModal() {
    setEditingRole(null);
    setRName("");
    setRDesc("");
    const emptyPerms: Record<string, boolean> = {};
    for (const p of PERMISSION_LABELS) emptyPerms[p.key] = false;
    setRPerms(emptyPerms);
    setShowRoleModal(true);
  }

  function openEditRoleModal(role: RoleItem) {
    setEditingRole(role);
    setRName(role.name);
    setRDesc(role.description);
    setRPerms({ ...role.permissions });
    setShowRoleModal(true);
  }

  async function handleSaveRole(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    try {
      if (editingRole) {
        await apiRequest(`/api/v1/roles/${editingRole.id}`, {
          method: "PATCH",
          body: JSON.stringify({
            name: rName.trim(),
            description: rDesc.trim(),
            permissions: rPerms,
          }),
        });
      } else {
        await apiRequest("/api/v1/roles", {
          method: "POST",
          body: JSON.stringify({
            name: rName.trim(),
            description: rDesc.trim(),
            permissions: rPerms,
          }),
        });
      }
      setShowRoleModal(false);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save role");
    }
  }

  async function handleDeleteRole(roleId: string) {
    setError("");
    try {
      await apiRequest(`/api/v1/roles/${roleId}`, { method: "DELETE" });
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete role");
    }
  }

  return (
    <AppShell
      title="User Management & RBAC"
      subtitle="Provision project-scoped users and configure custom role permission matrices."
      actions={
        <div className="flex items-center gap-2">
          {tab === "users" && canManageUsers && (
            <button
              type="button"
              onClick={openNewUserModal}
              className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-4 py-2 text-sm font-semibold text-white hover:brightness-110"
            >
              <UserPlus className="h-4 w-4" /> Create User
            </button>
          )}
          {tab === "roles" && canManageRoles && (
            <button
              type="button"
              onClick={openCreateRoleModal}
              className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-4 py-2 text-sm font-semibold text-white hover:brightness-110"
            >
              <Plus className="h-4 w-4" /> Create Role
            </button>
          )}
        </div>
      }
    >
      {/* 2 Tabs: Users | Roles */}
      <div className="glass-surface inline-flex p-1.5">
        <button
          type="button"
          onClick={() => setTab("users")}
          className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold transition ${
            tab === "users"
              ? "bg-gradient-to-r from-blue-600 to-violet-600 text-white shadow"
              : "text-slate-300 hover:text-white"
          }`}
        >
          <Users className="h-4 w-4" /> Users
        </button>
        <button
          type="button"
          onClick={() => setTab("roles")}
          className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold transition ${
            tab === "roles"
              ? "bg-gradient-to-r from-blue-600 to-violet-600 text-white shadow"
              : "text-slate-300 hover:text-white"
          }`}
        >
          <Shield className="h-4 w-4" /> Roles
        </button>
      </div>

      {error && (
        <div className="rounded-2xl border border-rose-500/40 bg-rose-500/15 px-4 py-3 text-sm text-rose-200">
          {error}
        </div>
      )}

      {tab === "users" ? (
        <section className="glass-dense overflow-hidden">
          {!canManageUsers ? (
            <div className="p-8 text-sm text-slate-300">
              Your current role does not include user provisioning permissions. Switch to the{" "}
              <button
                type="button"
                onClick={() => setTab("roles")}
                className="font-semibold text-blue-300 underline"
              >
                Roles tab
              </button>{" "}
              to inspect RBAC definitions.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-white/10 bg-white/[0.03] text-xs uppercase tracking-wider text-slate-300">
                  <tr>
                    <th className="px-6 py-3.5 font-semibold">User</th>
                    <th className="px-6 py-3.5 font-semibold">Email</th>
                    <th className="px-6 py-3.5 font-semibold">Project Memberships</th>
                    <th className="px-6 py-3.5 font-semibold">Status</th>
                    <th className="px-6 py-3.5 text-right font-semibold">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/10">
                  {users.map((u) => (
                    <tr key={u.id} className="hover:bg-white/[0.04] transition">
                      <td className="px-6 py-4 font-semibold text-white">
                        {u.full_name}
                        {u.is_superadmin && (
                          <span className="ml-2 rounded-full border border-violet-400/40 bg-violet-500/20 px-2 py-0.5 text-[10px] font-semibold text-violet-200">
                            SUPERADMIN
                          </span>
                        )}
                      </td>
                      <td className="px-6 py-4 tabular-mono text-xs text-slate-300">{u.email}</td>
                      <td className="px-6 py-4">
                        <div className="flex flex-wrap gap-1.5">
                          {u.memberships.length === 0 ? (
                            <span className="text-xs text-slate-400">No project assignments</span>
                          ) : (
                            u.memberships.map((m) => (
                              <span
                                key={`${u.id}-${m.project_id}`}
                                className="rounded-lg border border-white/15 bg-slate-900/90 px-2.5 py-1 text-xs text-slate-200"
                              >
                                <span className="font-semibold text-white">{m.project_name}</span>
                                <span className="mx-1 text-slate-500">·</span>
                                <span className="text-blue-300">{m.role_name}</span>
                              </span>
                            ))
                          )}
                        </div>
                      </td>
                      <td className="px-6 py-4">
                        <span
                          className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                            u.is_active
                              ? "border border-emerald-400/35 bg-emerald-500/15 text-emerald-200"
                              : "border border-slate-500/40 bg-slate-700/30 text-slate-300"
                          }`}
                        >
                          {u.is_active ? "Active" : "Inactive"}
                        </span>
                      </td>
                      <td className="px-6 py-4 text-right">
                        {!u.is_superadmin && (
                          <button
                            type="button"
                            onClick={() => toggleUserActive(u)}
                            className="rounded-lg border border-white/15 px-3 py-1 text-xs font-medium text-slate-200 hover:bg-white/10"
                          >
                            {u.is_active ? "Deactivate" : "Activate"}
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ) : (
        <section className="grid gap-4 lg:grid-cols-2">
          {roles.map((role) => (
            <div key={role.id} className="glass-surface flex flex-col justify-between p-6">
              <div>
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <h3 className="font-[family-name:var(--font-space)] text-lg font-bold text-white">
                        {role.name}
                      </h3>
                      {role.is_system && (
                        <span className="rounded-full border border-blue-400/35 bg-blue-500/15 px-2 py-0.5 text-[10px] font-semibold uppercase text-blue-200">
                          System
                        </span>
                      )}
                    </div>
                    <p className="mt-1 text-xs text-slate-300">{role.description}</p>
                  </div>
                  {canManageRoles && role.name !== "Superadmin" && (
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => openEditRoleModal(role)}
                        className="rounded-lg border border-white/15 px-2.5 py-1 text-xs font-medium text-slate-200 hover:bg-white/10"
                      >
                        Edit
                      </button>
                      {!role.is_system && (
                        <button
                          type="button"
                          onClick={() => handleDeleteRole(role.id)}
                          aria-label={`Delete ${role.name}`}
                          className="rounded-lg border border-rose-500/30 p-1.5 text-rose-300 hover:bg-rose-500/20"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>
                  )}
                </div>

                <div className="mt-4 grid gap-2 sm:grid-cols-2">
                  {PERMISSION_LABELS.map((perm) => {
                    const enabled = Boolean(role.permissions?.[perm.key]);
                    return (
                      <div
                        key={perm.key}
                        className={`flex items-center justify-between rounded-xl border px-3 py-2 text-xs ${
                          enabled
                            ? "border-blue-400/30 bg-blue-500/10 text-white"
                            : "border-white/10 bg-slate-950/50 text-slate-400"
                        }`}
                      >
                        <span className="truncate pr-2">{perm.label}</span>
                        {enabled ? (
                          <Check className="h-3.5 w-3.5 shrink-0 text-blue-300" />
                        ) : (
                          <span className="text-[10px] text-slate-500">Off</span>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          ))}
        </section>
      )}

      {/* Create User Modal */}
      {showUserModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/75 p-4 backdrop-blur-sm">
          <div className="glass-dense w-full max-w-md p-6">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="font-[family-name:var(--font-space)] text-lg font-semibold text-white">
                Create User
              </h2>
              <button
                type="button"
                onClick={() => setShowUserModal(false)}
                className="rounded-lg p-1 text-slate-400 hover:text-white"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleCreateUser} className="space-y-3.5">
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-200">Full Name</label>
                <input
                  required
                  value={uName}
                  onChange={(e) => setUName(e.target.value)}
                  className="w-full rounded-xl border border-white/15 bg-slate-900 px-3.5 py-2 text-sm text-white focus:border-blue-400 focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-200">Work Email</label>
                <input
                  type="email"
                  required
                  value={uEmail}
                  onChange={(e) => setUEmail(e.target.value)}
                  className="w-full rounded-xl border border-white/15 bg-slate-900 px-3.5 py-2 text-sm text-white focus:border-blue-400 focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-200">
                  Initial Password (min 8 chars)
                </label>
                <input
                  type="password"
                  required
                  minLength={8}
                  value={uPass}
                  onChange={(e) => setUPass(e.target.value)}
                  className="w-full rounded-xl border border-white/15 bg-slate-900 px-3.5 py-2 text-sm text-white focus:border-blue-400 focus:outline-none"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-200">Project</label>
                  <select
                    required
                    value={uProjectId}
                    onChange={(e) => setUProjectId(e.target.value)}
                    className="w-full rounded-xl border border-white/15 bg-slate-900 px-3 py-2 text-xs text-white focus:border-blue-400 focus:outline-none"
                  >
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-200">Role</label>
                  <select
                    required
                    value={uRoleId}
                    onChange={(e) => setURoleId(e.target.value)}
                    className="w-full rounded-xl border border-white/15 bg-slate-900 px-3 py-2 text-xs text-white focus:border-blue-400 focus:outline-none"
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
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowUserModal(false)}
                  className="rounded-xl border border-white/15 px-4 py-2 text-sm text-slate-200 hover:bg-white/10"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-4 py-2 text-sm font-semibold text-white"
                >
                  Create User
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Create/Edit Role Modal */}
      {showRoleModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/75 p-4 backdrop-blur-sm">
          <div className="glass-dense max-h-[90vh] w-full max-w-lg overflow-y-auto p-6">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="font-[family-name:var(--font-space)] text-lg font-semibold text-white">
                {editingRole ? `Edit Role: ${editingRole.name}` : "Create Custom Role"}
              </h2>
              <button
                type="button"
                onClick={() => setShowRoleModal(false)}
                className="rounded-lg p-1 text-slate-400 hover:text-white"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleSaveRole} className="space-y-4">
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-200">Role Name</label>
                <input
                  required
                  value={rName}
                  onChange={(e) => setRName(e.target.value)}
                  placeholder="e.g., QA Auditor"
                  className="w-full rounded-xl border border-white/15 bg-slate-900 px-3.5 py-2 text-sm text-white focus:border-blue-400 focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-200">Description</label>
                <input
                  value={rDesc}
                  onChange={(e) => setRDesc(e.target.value)}
                  placeholder="Scope and responsibilities"
                  className="w-full rounded-xl border border-white/15 bg-slate-900 px-3.5 py-2 text-sm text-white focus:border-blue-400 focus:outline-none"
                />
              </div>

              <div>
                <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
                  Permission Matrix
                </p>
                <div className="space-y-2">
                  {PERMISSION_LABELS.map((perm) => (
                    <label
                      key={perm.key}
                      className="flex cursor-pointer items-center justify-between rounded-xl border border-white/10 bg-slate-900/80 px-3.5 py-2.5 text-xs text-slate-200 hover:border-blue-400/35"
                    >
                      <span>
                        <span className="font-medium text-white">{perm.label}</span>
                        <span className="ml-2 font-mono text-[10px] text-slate-400">
                          {perm.key}
                        </span>
                      </span>
                      <input
                        type="checkbox"
                        checked={Boolean(rPerms[perm.key])}
                        onChange={(e) =>
                          setRPerms((prev) => ({ ...prev, [perm.key]: e.target.checked }))
                        }
                        className="h-4 w-4 rounded border-white/25 bg-slate-950 text-blue-500"
                      />
                    </label>
                  ))}
                </div>
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowRoleModal(false)}
                  className="rounded-xl border border-white/15 px-4 py-2 text-sm text-slate-200 hover:bg-white/10"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-4 py-2 text-sm font-semibold text-white"
                >
                  Save Role
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </AppShell>
  );
}
