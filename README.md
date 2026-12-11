# Teliv

Enterprise **ETL/ELT, Big Data Reconciliation, and Data Quality Testing Platform** powered by **DuckDB (>= 1.5) + Apache Arrow ADBC**, **FastAPI**, **Celery + Redis**, and **Next.js**.

---

## Key Capabilities (Phase 1)
- **Out-of-Core DuckDB + ADBC Engine:** Two-pass hash cell reconciliation (Count, Unique, Duplicates, Orphans, Cell Mismatches, Null checks) with Parquet discrepancy evidence and configurable disk spilling (`temp_directory`, `memory_limit`).
- **Rule-Based Data Quality Suite:** Vectorized DuckDB checks (`NOT_NULL`, `REGEX`, `RANGE`, `ACCEPTED_VALUES`, `UNIQUE`, `CUSTOM_SQL`) with quarantined row-level Parquet artifacts.
- **No-Code 3-Box Wizard & STM Import:** Schema -> Table/File -> Filters cascading discovery, Excel/CSV Source-to-Target Mapping parser, and Jira/Azure DevOps ticket verification & report attachment.
- **Interactive Dashboards & Exports:** Clickable Recharts visuals, TanStack Table v8 drill-down drawers, and formula-safe CSV, multi-sheet Excel (`openpyxl`), and ReportLab PDF exports.
- **Suites, Celery Beat Schedules & Email Alerts:** Parallel (`group`/`chord`) and ordered Sequential (`chain`, with `Stop on Failure`) suites, timezone-aware `Once`/`Daily`/`Weekly` schedules, and SMTP + Safe Outbox email delivery.
- **Enterprise Security:** AES-256-GCM encrypted connection secrets, JWT auth, strict project-scoped RBAC, SQL sandbox identifier/filter validation, and full audit logging.

---

## Quick Start — Docker Compose (Recommended)

1. Copy `.env.example` to `.env` and replace the encryption keys (`TELIV_MASTER_KEY_B64` 32-byte base64 key, `JWT_SECRET_KEY`, and optional `SMTP_*` settings):
   ```powershell
   Copy-Item .env.example .env
   ```
2. Build and launch all 6 services (`postgres`, `redis`, `backend`, `celery-worker`, `celery-beat`, `frontend`):
   ```powershell
   docker compose up --build
   ```
3. Run database migrations (first boot):
   ```powershell
   docker compose exec backend alembic upgrade head
   ```
4. Open the UI at `http://localhost:3000` (API docs at `http://localhost:8000/docs`).

---

## Quick Start — Local Windows Development

### 1. Backend (FastAPI + DuckDB)
```powershell
cd D:\Projects\Teliv\backend
.venv\Scripts\alembic.exe upgrade head
.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
```

*(Optional background worker & Beat scheduler when Redis is running)*:
```powershell
cd D:\Projects\Teliv\backend
.venv\Scripts\celery.exe -A app.worker.celery_app worker --loglevel=info --pool=solo
.venv\Scripts\celery.exe -A app.worker.celery_app beat --loglevel=info
```

### 2. Frontend (Next.js)
```powershell
cd D:\Projects\Teliv\frontend
npm.cmd install
npm.cmd run dev
```

---

## Default Seeded Credentials (Development Only)
Change all passwords immediately outside local development:

| Role | Email | Password | Scope |
| :--- | :--- | :--- | :--- |
| **Superadmin** | `admin@teliv.io` | `TelivAdmin#2026!` | Full platform + All Projects |
| **Project Manager** | `pm.alpha@teliv.io` | `TelivPM#2026!` | Project Alpha |
| **Tester** | `tester.alpha@teliv.io` | `TelivTester#2026!` | Project Alpha |
| **Tester** | `tester.beta@teliv.io` | `TelivBeta#2026!` | Project Beta |

---

## Verification Commands
```powershell
# Backend tests (from D:\Projects\Teliv)
backend\.venv\Scripts\pytest.exe backend/tests -v

# Frontend lint & production build (from D:\Projects\Teliv\frontend)
npm.cmd run lint; npm.cmd run build
```

---

## Author & License
**Teliv** — Created and architected by **Karthick N**.  
Copyright © 2026 Teliv by Karthick N. All rights reserved. See [LICENSE](LICENSE).
