# Teliv — Project Rules & Architecture

## Overview
Teliv is an enterprise ETL/ELT, Big Data Reconciliation, and Data Quality testing platform powered by **DuckDB (>= 1.5) + Apache Arrow ADBC**.

## Tech Stack
- **Frontend:** Next.js (App Router), TypeScript, Tailwind CSS v4, Shadcn/UI, Lucide Icons, TanStack Table v8, Recharts/ECharts.
- **Backend:** Python 3.11+, FastAPI, SQLAlchemy 2.0 (Async), Alembic, Pydantic v2, DuckDB >= 1.5, ADBC drivers, Celery + Redis + Celery Beat, WeasyPrint/ReportLab, OpenPyXL.
- **Database:** PostgreSQL (metadata, encrypted connections, projects, RBAC, suites, schedules, audit logs, run history).
- **Storage:** Local/Object Parquet files for mismatch & DQ failure exports, plus configurable DuckDB `temp_directory` for disk spill.
- **Infrastructure:** Docker Compose (`postgres`, `redis`, `backend`, `celery-worker`, `celery-beat`, `frontend`).

## DuckDB + ADBC Rules
- Always configure DuckDB with `memory_limit` and a disk-spill `temp_directory` so large joins never OOM.
- Use DuckDB's `adbc` community extension (`INSTALL adbc FROM community; LOAD adbc;`) and execute remote filters via `read_adbc()` for predicate pushdown.
- Isolate concurrent ADBC test runs across separate Celery worker processes.

## Security Rules (Strict)
- NEVER store plain-text database passwords, tokens, or private keys. All connection secrets must be encrypted at rest using **AES-256-GCM** via `backend/app/core/security.py` (master key from `TELIV_MASTER_KEY_B64` in `.env`).
- Scrub all passwords, connection strings, private keys, and bearer tokens from logs, tracebacks, and API responses.
- Enforce JWT authentication and strict **Project-scoped RBAC** on every backend route.

## UI/UX Design System
- **Theme:** Futuristic Glassmorphism over a dark midnight canvas (`#070917`) with electric royal blue (`#1D4ED8`) and vibrant violet (`#7C3AED`) 3D liquid silk aurora backdrop (`#F8FAFC` / `#CBD5E1` typography).
- **Glass Surfaces:** Frosted glass cards (`backdrop-blur-xl bg-slate-900/55 border border-white/15 rounded-[20px]`).
- **Performance Rule:** Use static WebP / pure CSS radial mesh gradients for the aurora background—do NOT use `Three.js`, `GSAP`, `Remotion`, `cursify`, or `hyperiux` inside dashboard/table views so 100k+ row tables scroll at 60fps.
- **Typography:** `Plus Jakarta Sans` / `Space Grotesk` for headings and UI; `JetBrains Mono` for SQL, primary keys, row counts, and cell diffs.
- **Readability Rule:** Keep high-density data tables (Diff Explorer, Audit Ledger) and SQL editors inside high-contrast frosted containers (`bg-slate-950/85 backdrop-blur-xl`).

## Engineering Workflow
- Always follow **Explore -> Plan -> Execute -> Verify** for every milestone, stopping after verification for user approval before proceeding.
- Always create an Implementation Plan Artifact before editing multiple files.
- Follow TDD (`red -> green`) at agreed seams: write failing `pytest` / Playwright verification tests before implementing each engine or API module.
- Run security audits at the end of every milestone.

## Verification Commands
```powershell
# Backend tests (from D:\Projects\Teliv)
backend\.venv\Scripts\pytest.exe backend/tests -v

# Frontend TypeScript & production build (from D:\Projects\Teliv\frontend)
npm.cmd run build
```
