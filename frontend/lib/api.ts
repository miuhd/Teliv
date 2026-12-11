// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export interface ProjectMembershipBrief {
  project_id: string;
  project_name: string;
  project_slug: string;
  role_id: string;
  role_name: string;
  permissions: Record<string, boolean>;
}

export interface UserProfile {
  id: string;
  email: string;
  full_name: string;
  is_superadmin: boolean;
  is_active: boolean;
  created_at: string;
  memberships: ProjectMembershipBrief[];
}

export interface ProjectItem {
  id: string;
  name: string;
  slug: string;
  description: string;
  default_alert_emails: string[];
  is_active: boolean;
  created_at: string;
}

export interface RoleItem {
  id: string;
  name: string;
  description: string;
  is_system: boolean;
  permissions: Record<string, boolean>;
  created_at: string;
}

export interface ProjectMemberItem {
  id: string;
  project_id: string;
  user_id: string;
  user_email: string;
  user_full_name: string;
  role_id: string;
  role_name: string;
  created_at: string;
}

export interface AuditLogItem {
  id: string;
  project_id: string | null;
  user_id: string | null;
  actor_email: string;
  action: string;
  resource_type: string;
  resource_id: string;
  details: Record<string, unknown>;
  ip_address: string;
  created_at: string;
}

export interface AnalyticsSummary {
  total_events: number;
  active_users: number;
  project_members: number;
  action_breakdown: Record<string, number>;
  user_activity: { email: string; events: number }[];
  timeline: { date: string; events: number }[];
}

export interface ConnectorFieldDef {
  key: string;
  label: string;
  type: "text" | "password" | "number" | "boolean" | "select" | "textarea" | "file";
  required: boolean;
  secret: boolean;
  default: string | number | boolean;
  options: string[];
  placeholder: string;
}

export interface ConnectorCatalogItem {
  category: "files" | "databases" | "cloud" | "external_tools";
  connector_type: string;
  label: string;
  engine: string;
  is_stub: boolean;
  supports_upload: boolean;
  fields: ConnectorFieldDef[];
}

export interface ConnectionItem {
  id: string;
  name: string;
  category: string;
  connector_type: string;
  is_stub: boolean;
  config: Record<string, unknown>;
  secret_fields_set: string[];
  project_ids: string[];
  last_tested_at: string | null;
  last_test_status: string;
  last_test_message: string;
  created_at: string;
  updated_at: string;
}

export interface ConnectionTestResult {
  success: boolean;
  is_stub: boolean;
  message: string;
  row_count_preview: number | null;
  available_tables: string[];
  columns: { name: string; type: string }[];
  sample_rows: Record<string, unknown>[];
}

export interface ColumnMeta {
  name: string;
  type: string;
  is_primary_key: boolean;
}

export interface ConnectionColumnsResult {
  columns: ColumnMeta[];
  primary_keys: string[];
}

export interface DatasetFilters {
  where?: string;
  starts_with?: { column: string; prefix: string };
  order_by?: string;
  limit?: number | null;
}

export interface DatasetConfigJson {
  schema?: string;
  table?: string;
  sheet_name?: string;
  filters?: DatasetFilters;
}

export interface ColumnMappingRow {
  source_col: string;
  target_col: string;
  transform_rule?: string | null;
  tolerance?: number | null;
  trim_whitespace?: boolean;
  case_insensitive?: boolean;
  empty_as_null?: boolean;
}

export interface PrimaryKeyObject {
  source_col: string;
  target_col: string;
}

export interface ValidationsConfig {
  count: boolean;
  unique: boolean;
  duplicates: boolean;
  orphans: boolean;
  mismatch: boolean;
  null: boolean;
}

export type DqRuleType =
  | "NOT_NULL"
  | "UNIQUE"
  | "REGEX"
  | "MIN_MAX_RANGE"
  | "ACCEPTED_VALUES"
  | "ROW_COUNT_THRESHOLD"
  | "CUSTOM_SQL_ASSERTION";

export interface DqRuleItem {
  id: string;
  name: string;
  rule_type: DqRuleType;
  column?: string;
  params: Record<string, unknown>;
}

export interface AlmConfigJson {
  connection_id?: string;
  ticket_id?: string;
  title?: string;
  status?: string;
  url?: string;
  simulated?: boolean;
}

export interface ScheduleConfigJson {
  frequency: "NONE" | "ONCE" | "DAILY" | "WEEKLY";
  time?: string;
  day_of_week?: string;
  timezone?: string;
}

export interface TestCaseItem {
  id: string;
  project_id: string;
  name: string;
  description: string;
  test_type: "RECONCILIATION" | "DATA_QUALITY";
  source_connection_id: string;
  source_config_json: DatasetConfigJson;
  target_connection_id: string | null;
  target_config_json: DatasetConfigJson;
  column_mappings_json: ColumnMappingRow[];
  primary_keys_json: (string | PrimaryKeyObject)[];
  validations_json: ValidationsConfig;
  dq_rules_json: DqRuleItem[];
  alm_config_json: AlmConfigJson;
  notification_emails_json: string[];
  schedule_config_json: ScheduleConfigJson;
  created_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface TestRunItem {
  id: string;
  project_id: string;
  test_case_id: string;
  suite_run_id: string | null;
  status: "QUEUED" | "RUNNING" | "PASS" | "FAIL" | "CANCELLED" | "ERROR";
  progress_pct: number;
  current_stage: string;
  match_accuracy_pct: number | null;
  summary_metrics_json: Record<string, unknown>;
  evidence_dir: string;
  error_message: string;
  executed_by: string | null;
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number | null;
  created_at: string;
  test_case_name?: string;
  test_type?: "RECONCILIATION" | "DATA_QUALITY";
  source_dataset?: string;
  target_dataset?: string;
  executed_by_email?: string;
}

export interface ArtifactSummary {
  artifact: string;
  row_count: number;
}

export interface DuplicateBreakdownItem {
  key: string;
  raw_key: string;
  count: number;
}

export interface NullSummaryEntry {
  source_nulls: number;
  target_nulls: number;
  diff: number;
}

export interface DqResultEntry {
  id: string;
  name: string;
  rule_type: DqRuleType;
  column?: string;
  passed: boolean;
  total_rows: number;
  violation_count: number;
  artifact: string;
}

export interface TestRunDetailItem extends TestRunItem {
  alm_config_json: AlmConfigJson;
  validations_json: ValidationsConfig;
  primary_keys_json: (string | PrimaryKeyObject)[];
  available_artifacts: ArtifactSummary[];
}

export interface EvidencePageResponse {
  artifact: string;
  total_rows: number;
  offset: number;
  limit: number;
  columns: string[];
  rows: Record<string, unknown>[];
}

export interface AlmUploadResult {
  uploaded: boolean;
  ticket_id: string;
  filename: string;
  comment_posted: boolean;
  simulated: boolean;
  url: string;
  message: string;
}

export interface MappingParseResult {
  column_mappings: ColumnMappingRow[];
  primary_keys: string[];
  warnings: string[];
}

export interface TicketVerifyResult {
  verified: boolean;
  ticket_id: string;
  title: string;
  status: string;
  url: string;
  simulated: boolean;
  message: string;
}

export interface TestSuiteItemRow {
  id: string;
  test_case_id: string;
  sort_order: number;
  test_case_name: string;
  test_type: "RECONCILIATION" | "DATA_QUALITY" | string;
}

export interface SuiteRunChild {
  id: string;
  test_case_id: string;
  test_case_name: string;
  test_type: "RECONCILIATION" | "DATA_QUALITY" | string;
  status: string;
  progress_pct: number;
  match_accuracy_pct: number | null;
  duration_ms: number | null;
}

export interface SuiteRunItem {
  id: string;
  project_id: string;
  suite_id: string;
  suite_name: string;
  execution_mode: "PARALLEL" | "SEQUENTIAL" | string;
  status: string;
  total_tests: number;
  passed_tests: number;
  failed_tests: number;
  skipped_tests: number;
  executed_by: string | null;
  executed_by_email: string;
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number | null;
  created_at: string;
  test_runs: SuiteRunChild[];
}

export interface TestSuite {
  id: string;
  project_id: string;
  name: string;
  description: string;
  execution_mode: "PARALLEL" | "SEQUENTIAL";
  stop_on_failure: boolean;
  notification_emails_json: string[];
  items: TestSuiteItemRow[];
  last_run: SuiteRunItem | null;
  created_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface ScheduleItem {
  id: string;
  project_id: string;
  name: string;
  target_type: "TEST_CASE" | "TEST_SUITE";
  target_id: string;
  target_name: string;
  frequency: "ONCE" | "DAILY" | "WEEKLY";
  run_time: string;
  day_of_week: number | null;
  timezone: string;
  is_active: boolean;
  notification_emails_json: string[];
  next_run_at: string | null;
  last_run_at: string | null;
  created_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProjectOverviewData {
  total_runs: number;
  pass_rate_pct: number | null;
  active_suites: number;
  active_schedules: number;
  recent_runs: TestRunItem[];
}

export interface LocalFileEntry {
  file_path: string;
  name: string;
  size_bytes: number;
  size_human: string;
  directory: string;
}

export interface ChunkUploadInitResult {
  upload_id: string;
  filename: string;
  chunk_size_bytes: number;
}

export interface ChunkUploadCompleteResult {
  file_path: string;
  filename: string;
  size_bytes: number;
}

export const PERMISSION_LABELS: { key: string; label: string; group: string }[] = [
  { key: "users.manage", label: "Global User Management", group: "Identity" },
  { key: "users.create_project_scope", label: "Project-Scoped User Provisioning", group: "Identity" },
  { key: "roles.manage", label: "Manage Custom Roles", group: "Identity" },
  { key: "connections.manage", label: "Create & Edit Connections", group: "Data Sources" },
  { key: "connections.map", label: "Map Connections & Project Settings", group: "Data Sources" },
  { key: "tests.crud", label: "Create, Edit & Delete Tests", group: "Testing" },
  { key: "tests.execute", label: "Execute Reconciliation & DQ Tests", group: "Testing" },
  { key: "suites.schedule", label: "Schedule Test Suites", group: "Orchestration" },
  { key: "analytics.view_project", label: "View Project Usage & Analytics", group: "Governance" },
  { key: "analytics.view_global", label: "View Global Cross-Project Analytics", group: "Governance" },
  { key: "reports.export", label: "Export Reports & Push to Jira/ADO", group: "Governance" },
];

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export async function apiRequest<T>(
  path: string,
  options: RequestInit = {},
  token?: string | null
): Promise<T> {
  const headers = new Headers(options.headers);
  if (!headers.has("Content-Type") && options.body && !(options.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }
  const activeToken =
    token !== undefined
      ? token
      : typeof window !== "undefined"
      ? localStorage.getItem("teliv_token")
      : null;

  if (activeToken) {
    headers.set("Authorization", `Bearer ${activeToken}`);
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers,
  });

  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const errBody = await response.json();
      if (errBody?.detail) {
        detail = typeof errBody.detail === "string" ? errBody.detail : JSON.stringify(errBody.detail);
      }
    } catch {
      // ignore non-json error body
    }
    throw new ApiError(response.status, detail);
  }

  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export async function downloadAuthenticatedFile(
  path: string,
  fallbackFilename: string,
  token?: string | null
): Promise<void> {
  const activeToken =
    token !== undefined
      ? token
      : typeof window !== "undefined"
      ? localStorage.getItem("teliv_token")
      : null;

  const headers = new Headers();
  if (activeToken) {
    headers.set("Authorization", `Bearer ${activeToken}`);
  }

  const response = await fetch(`${API_BASE_URL}${path}`, { headers });
  if (!response.ok) {
    let detail = `Export failed (${response.status})`;
    try {
      const errBody = await response.json();
      if (errBody?.detail) {
        detail = typeof errBody.detail === "string" ? errBody.detail : JSON.stringify(errBody.detail);
      }
    } catch {
      // ignore non-json error body
    }
    throw new ApiError(response.status, detail);
  }

  const disp = response.headers.get("Content-Disposition") || "";
  const match = disp.match(/filename="?([^";\n]+)"?/i);
  const filename = match?.[1] || fallbackFilename;

  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  try {
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
  } finally {
    URL.revokeObjectURL(url);
  }
}

export interface ActiveRunItem {
  id: string;
  kind: "TEST_RUN" | "SUITE_RUN";
  test_case_name: string;
  test_type: string;
  status: string;
  progress_pct: number;
  current_stage: string;
  started_at: string | null;
  created_at: string;
  suite_run_id: string | null;
}

export interface ActiveRunsResponse {
  items: ActiveRunItem[];
}

export function notifyActiveRunsRefresh(): void {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent("teliv:active-runs-refresh"));
  }
}

export async function cancelTestRun(runId: string): Promise<TestRunItem> {
  const res = await apiRequest<TestRunItem>(`/api/v1/runs/${runId}/cancel`, { method: "POST" });
  notifyActiveRunsRefresh();
  return res;
}

export async function cancelSuiteRun(suiteRunId: string): Promise<SuiteRunItem> {
  const res = await apiRequest<SuiteRunItem>(`/api/v1/suites/runs/${suiteRunId}/cancel`, { method: "POST" });
  notifyActiveRunsRefresh();
  return res;
}
