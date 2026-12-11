"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import {
  apiRequest,
  ProjectItem,
  ProjectMembershipBrief,
  UserProfile,
} from "@/lib/api";

interface AuthContextValue {
  user: UserProfile | null;
  projects: ProjectItem[];
  activeProjectId: string | null;
  activeProject: ProjectItem | null;
  activeMembership: ProjectMembershipBrief | null;
  loading: boolean;
  setActiveProjectId: (projectId: string) => void;
  hasPermission: (perm: string) => boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
  refreshSession: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [activeProjectId, setActiveProjectIdState] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const router = useRouter();
  const pathname = usePathname();

  const setActiveProjectId = useCallback((projectId: string) => {
    setActiveProjectIdState(projectId);
    if (typeof window !== "undefined") {
      localStorage.setItem("teliv_project_id", projectId);
    }
  }, []);

  const hydrate = useCallback(async () => {
    const token = typeof window !== "undefined" ? localStorage.getItem("teliv_token") : null;
    if (!token) {
      setUser(null);
      setProjects([]);
      setLoading(false);
      return;
    }

    try {
      const [profile, projectList] = await Promise.all([
        apiRequest<UserProfile>("/api/v1/auth/me", {}, token),
        apiRequest<ProjectItem[]>("/api/v1/projects", {}, token),
      ]);
      setUser(profile);
      setProjects(projectList);

      const storedProjectId =
        typeof window !== "undefined" ? localStorage.getItem("teliv_project_id") : null;
      const validStored = projectList.find((p) => p.id === storedProjectId);
      const nextProjectId = validStored ? validStored.id : projectList[0]?.id || null;
      if (nextProjectId) {
        setActiveProjectId(nextProjectId);
      }
    } catch {
      if (typeof window !== "undefined") {
        localStorage.removeItem("teliv_token");
        localStorage.removeItem("teliv_project_id");
      }
      setUser(null);
      setProjects([]);
    } finally {
      setLoading(false);
    }
  }, [setActiveProjectId]);

  useEffect(() => {
    let cancelled = false;
    async function init() {
      await Promise.resolve();
      if (!cancelled) {
        await hydrate();
      }
    }
    void init();
    return () => {
      cancelled = true;
    };
  }, [hydrate]);

  useEffect(() => {
    if (!loading && !user && pathname !== "/login") {
      router.replace("/login");
    }
  }, [loading, user, pathname, router]);

  const login = useCallback(
    async (email: string, password: string) => {
      const res = await apiRequest<{ access_token: string; user: UserProfile }>(
        "/api/v1/auth/login",
        {
          method: "POST",
          body: JSON.stringify({ email, password }),
        },
        null
      );
      if (typeof window !== "undefined") {
        localStorage.setItem("teliv_token", res.access_token);
      }
      await hydrate();
      router.replace("/");
    },
    [hydrate, router]
  );

  const logout = useCallback(() => {
    if (typeof window !== "undefined") {
      localStorage.removeItem("teliv_token");
      localStorage.removeItem("teliv_project_id");
    }
    setUser(null);
    setProjects([]);
    setActiveProjectIdState(null);
    router.replace("/login");
  }, [router]);

  const activeProject = useMemo(
    () => projects.find((p) => p.id === activeProjectId) || null,
    [projects, activeProjectId]
  );

  const activeMembership = useMemo(() => {
    if (!user || !activeProjectId) return null;
    return user.memberships.find((m) => m.project_id === activeProjectId) || null;
  }, [user, activeProjectId]);

  const hasPermission = useCallback(
    (perm: string) => {
      if (!user) return false;
      if (user.is_superadmin) return true;
      return Boolean(activeMembership?.permissions?.[perm]);
    },
    [user, activeMembership]
  );

  return (
    <AuthContext.Provider
      value={{
        user,
        projects,
        activeProjectId,
        activeProject,
        activeMembership,
        loading,
        setActiveProjectId,
        hasPermission,
        login,
        logout,
        refreshSession: hydrate,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}
