// Types mirror docs/api-platform.md. Keep them in sync with the contract.

export type Locale = 'ar' | 'en';
export type ThemePreference = 'light' | 'dark' | 'system';

/** Localized text as stored by the API: `{"en": "...", "ar": "..."}`. */
export type L10n = Partial<Record<Locale, string>>;

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface ErrorEnvelope {
  error: {
    code: string;
    message_key: string;
    params?: Record<string, unknown> | null;
    details?: unknown;
  };
}

export interface Me {
  id: string;
  username: string;
  display_name: string;
  email: string | null;
  roles: string[];
  permissions: string[];
  locale: Locale;
  theme: ThemePreference;
}

export interface PlatformInfo {
  name: L10n;
  version: string;
  environment: string;
}

export interface Health {
  status: 'ok' | 'degraded';
  db: boolean;
  ai: boolean;
}

export type ModuleStatus = 'ready' | 'needs_setup' | 'degraded' | 'disabled';

export interface ReasonRef {
  key: string;
  params?: Record<string, unknown> | null;
}

export interface ModuleInfo {
  key: string;
  name: L10n;
  description: L10n;
  order: number;
  enabled: boolean;
  status: ModuleStatus;
  reason: ReasonRef | null;
  setup_route: string | null;
  consumes: { capability: string; available: boolean }[];
  can_access: boolean;
}

export type KpiTone = 'neutral' | 'good' | 'warning' | 'danger';

export interface Kpi {
  key: string;
  label: L10n;
  value: number | string;
  unit?: string | null;
  tone?: KpiTone | null;
}

export interface AuditItem {
  id: string;
  at: string;
  actor: { id: string; username: string } | null;
  action: string;
  module: string | null;
  entity_type: string;
  entity_id: string;
  summary: Record<string, unknown> | null;
  request_id: string | null;
}

export interface DashboardModule {
  key: string;
  status: ModuleStatus;
  kpis: Kpi[];
  pending_reviews: number;
}

export interface Dashboard {
  modules: DashboardModule[];
  pending_total: number;
  recent_activity: AuditItem[];
}

export interface AiModel {
  name: string;
  size_bytes: number | null;
  family: string | null;
  parameter_size: string | null;
  quantization: string | null;
}

export interface AiStatus {
  provider: 'ollama' | 'none';
  connected: boolean;
  base_url: string | null;
  models_available: AiModel[];
  active: Record<string, string>;
  error: string | null;
}

export interface AiTask {
  key: string;
  module: string;
  name: L10n;
  /** Used when the platform settings name no model for the task. */
  default_model: string;
}

export type JobStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'retrying';

export interface Job {
  id: string;
  kind: string;
  status: JobStatus;
  attempts: number;
  progress: number | null;
  result: unknown;
  error: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface PlatformSettings {
  ai: {
    provider: string;
    base_url: string;
    timeout_s: number;
    models: Record<string, string>;
  };
  retention: { samples_days: number; audit_days: number; notes_days: number; notes_deleted_days: number };
  locale_default: Locale;
}

export interface User {
  id: string;
  username: string;
  display_name: string;
  email: string | null;
  roles: string[];
  is_active: boolean;
  last_login_at: string | null;
  created_at: string;
}

export interface Role {
  key: string;
  name: L10n;
  description: L10n;
  permissions: string[];
  is_system: boolean;
}

export interface Permission {
  key: string;
  module: string;
  name: L10n;
}

export interface AuditVerify {
  valid: boolean;
  checked: number;
  first_broken_id: string | null;
}
