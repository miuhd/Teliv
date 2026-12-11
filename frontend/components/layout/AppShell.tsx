"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import React, { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  BarChart3,
  CalendarClock,
  CheckCircle2,
  ChevronDown,
  Database,
  FolderKanban,
  GitCompareArrows,
  Layers,
  LayoutDashboard,
  LogOut,
  Menu,
  Plus,
  Settings,
  ShieldCheck,
  Sparkles,
  Users,
  X,
} from "lucide-react";
import { AuroraBackground } from "@/components/layout/AuroraBackground";
import { ActiveRunsMonitor } from "@/components/ActiveRunsMonitor";
import { useAuth } from "@/contexts/AuthContext";
import { apiRequest } from "@/lib/api";

interface NavItem {
  label: string;
  href: string;
  icon: React.ComponentType<{ className?: string }>;
  badge?: string;
}

const NAV_ITEMS: NavItem[] = [
  { label: "Overview", href: "/", icon: LayoutDashboard },
  { label: "Connections", href: "/connections", icon: Database },
  { label: "Reconciliation", href: "/reconciliation", icon: GitCompareArrows },
  { label: "Data Quality", href: "/data-quality", icon: CheckCircle2 },
  { label: "Test Suites", href: "/suites", icon: Layers },
  { label: "Schedules", href: "/schedules", icon: CalendarClock },
  { label: "Metadata", href: "/metadata", icon: Sparkles, badge: "Soon" },
  { label: "Run History", href: "/runs", icon: Activity },
  { label: "Usage & Analytics", href: "/analytics", icon: BarChart3 },
  { label: "User Management", href: "/users", icon: Users },
];

export function AppShell({
  title,
  subtitle,
  actions,
  children,
}: {
  title: string;
  subtitle?: string;
  actions?: React.ReactNode;
  children: React.ReactNode;
}) {
  const pathname = usePathname();
  const {
    user,
    projects,
    activeProjectId,
    activeProject,
    activeMembership,
    loading,
    setActiveProjectId,
    logout,
    refreshSession,
  } = useAuth();

  const [mobileOpen, setMobileOpen] = useState(false);
  const [showNewProject, setShowNewProject] = useState(false);
  const [newProjName, setNewProjName] = useState("");
  const [newProjDesc, setNewProjDesc] = useState("");
  const [projErr, setProjErr] = useState("");
  const [creatingProj, setCreatingProj] = useState(false);

  if (loading || !user) {
    return (
      <div className="relative min-h-screen flex items-center justify-center bg-[#070917]">
        <AuroraBackground />
        <div className="glass-surface relative z-10 px-8 py-6 text-sm text-slate-200">
          Loading Teliv workspace...
        </div>
      </div>
    );
  }

  async function handleCreateProject(e: React.FormEvent) {
    e.preventDefault();
    setProjErr("");
    setCreatingProj(true);
    try {
      const created = await apiRequest<{ id: string }>("/api/v1/projects", {
        method: "POST",
        body: JSON.stringify({ name: newProjName, description: newProjDesc }),
      });
      await refreshSession();
      setActiveProjectId(created.id);
      setNewProjName("");
      setNewProjDesc("");
      setShowNewProject(false);
    } catch (err) {
      setProjErr(err instanceof Error ? err.message : "Failed to create project");
    } finally {
      setCreatingProj(false);
    }
  }

  const sidebarContent = (
    <div className="flex h-full flex-col justify-between p-4">
      <div className="space-y-4">
        {/* TELIV Brand Header */}
        <div className="flex items-center justify-between px-1.5 pt-1">
          <Link href="/" className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-blue-600 to-violet-600 shadow-lg shadow-blue-900/40">
              <ShieldCheck className="h-5 w-5 text-white" />
            </div>
            <div>
              <span className="font-[family-name:var(--font-space)] text-lg font-bold tracking-tight text-white">
                TELIV
              </span>
              <span className="block text-[11px] font-medium text-slate-300">
                DuckDB + ADBC
              </span>
            </div>
          </Link>
          <button
            type="button"
            onClick={() => setMobileOpen(false)}
            className="rounded-lg p-1.5 text-slate-300 hover:bg-white/10 lg:hidden"
            aria-label="Close navigation"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Project Switcher Dropdown */}
        <div className="rounded-2xl border border-white/15 bg-slate-950/60 p-3">
          <div className="mb-1.5 flex items-center justify-between text-xs font-medium text-slate-300">
            <span className="flex items-center gap-1.5">
              <FolderKanban className="h-3.5 w-3.5 text-blue-400" />
              Active Project
            </span>
            {user.is_superadmin && (
              <button
                type="button"
                onClick={() => setShowNewProject(true)}
                className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] font-medium text-blue-300 hover:bg-blue-500/20 hover:text-white transition"
              >
                <Plus className="h-3 w-3" /> New
              </button>
            )}
          </div>
          <div className="relative">
            <select
              aria-label="Active Project Switcher"
              value={activeProjectId || ""}
              onChange={(e) => setActiveProjectId(e.target.value)}
              className="w-full appearance-none rounded-xl border border-white/15 bg-slate-900/90 px-3 py-2 pr-8 text-sm font-medium text-white focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-500/40"
            >
              {projects.length === 0 && <option value="">No assigned projects</option>}
              {projects.map((p) => (
                <option key={p.id} value={p.id} className="bg-slate-950 text-white">
                  {p.name}
                </option>
              ))}
            </select>
            <ChevronDown className="pointer-events-none absolute right-2.5 top-2.5 h-4 w-4 text-slate-400" />
          </div>
          {activeProject && (
            <div className="mt-2 flex items-center justify-between text-[11px] text-slate-300">
              <span className="truncate font-mono text-slate-400">{activeProject.slug}</span>
              <Link
                href="/settings"
                className="inline-flex items-center gap-1 text-slate-300 hover:text-white"
              >
                <Settings className="h-3 w-3" /> Settings
              </Link>
            </div>
          )}
        </div>

        {/* Navigation Links */}
        <nav aria-label="Main navigation" className="space-y-1">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const isActive =
              item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                onClick={() => setMobileOpen(false)}
                className={`flex items-center justify-between rounded-xl px-3 py-2 text-sm font-medium transition ${
                  isActive
                    ? "bg-gradient-to-r from-blue-600/80 to-violet-600/75 text-white shadow-md shadow-blue-950/50 border border-white/20"
                    : "text-slate-300 hover:bg-white/10 hover:text-white border border-transparent"
                }`}
              >
                <span className="flex items-center gap-2.5">
                  <Icon className="h-4 w-4 shrink-0" />
                  <span>{item.label}</span>
                </span>
                {item.badge && (
                  <span className="rounded-full border border-violet-400/40 bg-violet-500/20 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-violet-200">
                    {item.badge}
                  </span>
                )}
              </Link>
            );
          })}
        </nav>
      </div>

      {/* User Profile & Logout */}
      <div className="mt-4 rounded-2xl border border-white/15 bg-slate-950/60 p-3">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold text-white">{user.full_name}</p>
            <p className="truncate text-xs text-slate-300">{user.email}</p>
          </div>
          <button
            type="button"
            onClick={logout}
            title="Sign out"
            className="rounded-lg p-1.5 text-slate-300 hover:bg-rose-500/20 hover:text-rose-200 transition"
          >
            <LogOut className="h-4 w-4" />
          </button>
        </div>
        <div className="mt-2 flex flex-wrap gap-1.5">
          <span className="rounded-full border border-blue-400/35 bg-blue-500/15 px-2.5 py-0.5 text-[11px] font-medium text-blue-200">
            {user.is_superadmin
              ? "Superadmin"
              : activeMembership?.role_name || "Scoped User"}
          </span>
        </div>
      </div>
    </div>
  );

  return (
    <div className="relative min-h-screen bg-[#070917] text-[#F8FAFC]">
      <AuroraBackground />

      <div className="relative z-10 mx-auto flex min-h-screen max-w-[1600px] gap-5 p-4 lg:p-5">
        {/* Desktop Floating Glass Sidebar */}
        <aside className="glass-surface hidden w-[272px] shrink-0 lg:sticky lg:top-5 lg:block lg:h-[calc(100vh-2.5rem)] lg:overflow-y-auto">
          {sidebarContent}
        </aside>

        {/* Mobile Sidebar Drawer */}
        {mobileOpen && (
          <div className="fixed inset-0 z-50 flex lg:hidden">
            <div
              className="fixed inset-0 bg-slate-950/75 backdrop-blur-sm"
              onClick={() => setMobileOpen(false)}
            />
            <aside className="glass-surface relative z-10 m-3 w-[280px] overflow-y-auto">
              {sidebarContent}
            </aside>
          </div>
        )}

        {/* Main Workspace Canvas */}
        <main className="flex min-w-0 flex-1 flex-col gap-5">
          <header className="glass-surface flex flex-wrap items-center justify-between gap-4 px-6 py-4">
            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={() => setMobileOpen(true)}
                className="rounded-xl border border-white/15 bg-slate-950/60 p-2 text-slate-200 hover:bg-white/10 lg:hidden"
                aria-label="Open navigation"
              >
                <Menu className="h-5 w-5" />
              </button>
              <div>
                <h1 className="font-[family-name:var(--font-space)] text-xl font-bold tracking-tight text-white sm:text-2xl">
                  {title}
                </h1>
                {subtitle && <p className="mt-0.5 text-sm text-slate-300">{subtitle}</p>}
              </div>
            </div>
            {actions && <div className="flex flex-wrap items-center gap-2.5">{actions}</div>}
          </header>

          <div className="flex-1 space-y-5">{children}</div>
        </main>
      </div>

      {/* Create Project Modal (Superadmin) */}
      {showNewProject && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/75 p-4 backdrop-blur-sm">
          <div className="glass-dense w-full max-w-md p-6">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="font-[family-name:var(--font-space)] text-lg font-semibold text-white">
                Create Isolated Project
              </h2>
              <button
                type="button"
                onClick={() => setShowNewProject(false)}
                className="rounded-lg p-1 text-slate-400 hover:bg-white/10 hover:text-white"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleCreateProject} className="space-y-4">
              <div>
                <label className="mb-1.5 block text-xs font-medium text-slate-200">
                  Project Name
                </label>
                <input
                  required
                  value={newProjName}
                  onChange={(e) => setNewProjName(e.target.value)}
                  placeholder="e.g., Finance Data Mart"
                  className="w-full rounded-xl border border-white/15 bg-slate-900/90 px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:border-blue-400 focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1.5 block text-xs font-medium text-slate-200">
                  Description
                </label>
                <textarea
                  rows={3}
                  value={newProjDesc}
                  onChange={(e) => setNewProjDesc(e.target.value)}
                  placeholder="Scope of connections, reconciliation jobs, and team ownership..."
                  className="w-full rounded-xl border border-white/15 bg-slate-900/90 px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:border-blue-400 focus:outline-none"
                />
              </div>
              {projErr && (
                <p className="rounded-xl border border-rose-500/40 bg-rose-500/15 px-3 py-2 text-xs text-rose-200">
                  {projErr}
                </p>
              )}
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowNewProject(false)}
                  className="rounded-xl border border-white/15 px-4 py-2 text-sm font-medium text-slate-200 hover:bg-white/10"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={creatingProj}
                  className="rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-4 py-2 text-sm font-semibold text-white hover:brightness-110 disabled:opacity-60"
                >
                  {creatingProj ? "Creating..." : "Create Project"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
      <ActiveRunsMonitor />
    </div>
  );
}
