# Teliv — Enterprise ETL, Big Data Reconciliation & Data Quality Platform
**Master Product Specification, HLD & Antigravity Build Blueprint (v1.0)**

---

## 1. Executive Summary & Visual Identity

**Teliv** (derived from the Tamil *Thelivu*, meaning clarity and precision) is an enterprise-grade automated ETL/ELT, Big Data reconciliation, and Data Quality testing platform powered by **DuckDB** and **Apache Arrow ADBC**. It is engineered to eliminate legacy testing tool bottlenecks (such as plain-text credential storage and JVM Out-Of-Memory crashes) while providing multi-team project isolation, granular RBAC, and interactive visual reporting.

### UI/UX Design Language
*   **Theme:** Futuristic Glassmorphism over an Abstract 3D Fluid Aurora background (deep electric blue `#1D4ED8`, royal violet `#7C3AED`, midnight canvas `#090B1A`).
*   **Surfaces:** Frosted glass cards (`backdrop-filter: blur(20px)`, 1px `rgba(255,255,255,0.18)` inner border, `20px` rounded corners) with high-contrast opaque containers (`bg-slate-950/80`) for data grids and SQL editors.
*   **Typography:** `Plus Jakarta Sans` / `Space Grotesk` for UI; `JetBrains Mono` for SQL, keys, row counts, and cell values.

---

## 2. Multi-Project Isolation (`Projects -> Tests & Settings`)

To support multiple teams (e.g., **Team A** and **Team B**) on a single Teliv deployment without cross-team data leakage, all operational resources are strictly scoped to **Projects**.

*   **Global vs. Project Scope:**
    *   Connections can be created in the **Connections Hub** and explicitly mapped to one or more **Projects** under `Project -> Settings -> Mapped Connections`.
    *   Users are assigned to specific Projects with a designated **Role**.
*   **Strict Visibility Enforcement:**
    *   When a user in **Team A** opens **Project Alpha** to create a test case, the Data Source dropdowns will **only** display connections, schemas, tables, and uploaded files mapped to **Project Alpha**. Team B's connections and datasets remain completely invisible.
*   **Project Navigation Structure:**
    *   `Projects` (Project Switcher in Top Bar)
        *   `Overview & Analytics`
        *   `Tests` (Reconciliation & Data Quality Jobs)
        *   `Test Suites` (Parallel / Sequential Bundles)
        *   `Run History & Reports`
        *   `Schedules`
        *   `Metadata Validation` *(Upcoming — Phase 2)*
        *   `Project Settings` (Mapped Connections, Team Members, Default Alert Emails)

---

## 3. User Management, RBAC & Usage Analytics

### A. User Management (Two Tabs: `Users` | `Roles`)
*   **Users Tab:** Create, edit, deactivate, or reset passwords for users; assign users to Projects and map them to Roles.
*   **Roles Tab (Dynamic RBAC):** Superusers/Admins can create custom roles (e.g., *Project Manager*, *Test Lead*, *Tester*, *Auditor*) using a granular permission matrix:

| Permission Module | Admin / Superuser | Project Manager | Test Lead | Tester |
| :--- | :---: | :---: | :---: | :---: |
| **Create / Manage Users & Roles** | Full | Create Users (Project Scope) | View Only | None |
| **Create / Map Connections** | Full | View / Map to Project | Full | View Mapped Only |
| **Create / Edit / Delete Test Cases & Suites** | Full | View Only | Full | Full |
| **Execute & Schedule Tests / Suites** | Full | Run & Schedule | Run & Schedule | Run Only |
| **View Usage & Analytics Dashboard** | Global | Project Scope | Project Scope | Own Activity |
| **Export Reports / Push to Jira & ADO** | Full | Full | Full | Full |

### B. Usage & Analytics Dashboard
Tracks platform adoption, audit trails, and QA velocity across Projects:
*   **User Activity Ledger:** Who created, updated, deleted, or executed which test case/suite, with exact timestamps.
*   **Execution Metrics:** Total runs per user, per project, and per test case; most frequently executed tests; average execution duration.
*   **Quality Trends:** Overall Pass vs. Fail vs. Error ratios over time, average Match Accuracy %, and top failing tables/connections.

---

## 4. Connections Hub & Phase 1 Implementation Strategy (ADBC Live vs. Hardcoded)

All database credentials are encrypted at rest using **AES-256-GCM** (zero plain-text passwords in config files or logs). Every database connection modal follows a standardized flow: **Select Auth Type -> Enter Connection Parameters (`Connection Name`, `IP/URL`, `Port`, `Database Name`, `Username`, `Password`) -> `Test Connection` -> `Save Connection`**.

Based on the **Apache Arrow ADBC 25** ecosystem and **ADBC Driver Foundry** (`dbc` registry), Phase 1 will implement **live, production-grade connectivity** for all formats natively supported by DuckDB and ADBC, while **hardcoding/stubbing** unsupported or Phase 2 connectors in the UI so the enterprise catalog is complete from day one