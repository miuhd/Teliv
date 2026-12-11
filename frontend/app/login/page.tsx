"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import React, { useState } from "react";
import { Eye, EyeOff, Lock, Mail, ShieldCheck, Sparkles } from "lucide-react";
import { AuroraBackground } from "@/components/layout/AuroraBackground";
import { useAuth } from "@/contexts/AuthContext";

const DEMO_ACCOUNTS = [
  { label: "Superadmin", email: "admin@teliv.io", pass: "TelivAdmin#2026!" },
  { label: "Team A PM", email: "pm.alpha@teliv.io", pass: "TelivPM#2026!" },
  { label: "Team A Tester", email: "tester.alpha@teliv.io", pass: "TelivTester#2026!" },
  { label: "Team B Tester", email: "tester.beta@teliv.io", pass: "TelivBeta#2026!" },
];

export default function LoginPage() {
  const { login } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPass, setShowPass] = useState(false);
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setSubmitting(true);
    try {
      await login(email.trim(), password);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="relative flex min-h-screen items-center justify-center bg-[#070917] px-4 py-12 text-[#F8FAFC]">
      <AuroraBackground />

      <div className="relative z-10 w-full max-w-md">
        <div className="glass-surface p-8">
          <div className="mb-7 flex items-center gap-3">
            <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-gradient-to-br from-blue-600 to-violet-600 shadow-lg shadow-blue-950/60">
              <ShieldCheck className="h-6 w-6 text-white" />
            </div>
            <div>
              <h1 className="font-[family-name:var(--font-space)] text-2xl font-bold tracking-tight text-white">
                Sign in to Teliv
              </h1>
              <p className="text-xs text-slate-300">
                DuckDB + ADBC Reconciliation &amp; Data Quality Control Plane
              </p>
            </div>
          </div>

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label
                htmlFor="login-email"
                className="mb-1.5 block text-xs font-medium text-slate-200"
              >
                Work Email
              </label>
              <div className="relative">
                <Mail className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-slate-400" />
                <input
                  id="login-email"
                  type="email"
                  required
                  autoComplete="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="name@company.io"
                  className="w-full rounded-xl border border-white/15 bg-slate-950/80 py-2.5 pl-10 pr-4 text-sm text-white placeholder:text-slate-500 focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-500/40"
                />
              </div>
            </div>

            <div>
              <label
                htmlFor="login-password"
                className="mb-1.5 block text-xs font-medium text-slate-200"
              >
                Password
              </label>
              <div className="relative">
                <Lock className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-slate-400" />
                <input
                  id="login-password"
                  type={showPass ? "text" : "password"}
                  required
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Enter your password"
                  className="w-full rounded-xl border border-white/15 bg-slate-950/80 py-2.5 pl-10 pr-10 text-sm text-white placeholder:text-slate-500 focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-500/40"
                />
                <button
                  type="button"
                  onClick={() => setShowPass((v) => !v)}
                  aria-label={showPass ? "Hide password" : "Show password"}
                  className="absolute right-3 top-2.5 rounded-md p-0.5 text-slate-400 hover:text-white"
                >
                  {showPass ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </div>

            {error && (
              <div
                role="alert"
                className="rounded-xl border border-rose-500/40 bg-rose-500/15 px-3.5 py-2.5 text-xs text-rose-200"
              >
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={submitting}
              className="mt-2 w-full rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 px-4 py-2.5 text-sm font-semibold text-white shadow-lg shadow-blue-950/50 transition hover:brightness-110 disabled:opacity-60"
            >
              {submitting ? "Authenticating..." : "Sign In"}
            </button>
          </form>

          {/* Dev RBAC Persona Switcher Helper */}
          <div className="mt-6 border-t border-white/10 pt-5">
            <div className="mb-2.5 flex items-center gap-1.5 text-xs font-medium text-slate-300">
              <Sparkles className="h-3.5 w-3.5 text-violet-300" />
              <span>Demo RBAC Personas (Quick Fill)</span>
            </div>
            <div className="grid grid-cols-2 gap-2">
              {DEMO_ACCOUNTS.map((acct) => (
                <button
                  key={acct.email}
                  type="button"
                  onClick={() => {
                    setEmail(acct.email);
                    setPassword(acct.pass);
                    setError("");
                  }}
                  className="rounded-xl border border-white/10 bg-slate-950/65 px-3 py-2 text-left text-xs text-slate-200 transition hover:border-blue-400/40 hover:bg-blue-500/10"
                >
                  <span className="block font-semibold text-white">{acct.label}</span>
                  <span className="block truncate font-mono text-[10px] text-slate-400">
                    {acct.email}
                  </span>
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
