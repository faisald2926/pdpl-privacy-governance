// Types mirror backend/app/modules/discovery/schemas.py (contract: docs/modules/discovery.md, "API").
import type { L10n } from '@/app/api/types';

export type SourceKind = 'postgresql' | 'mysql' | 'mssql' | 'oracle' | 'file';
export type Environment = 'production' | 'staging' | 'development' | 'test' | 'other';
export type ReviewStatus = 'pending' | 'confirmed' | 'corrected';
export type Band = 'high' | 'review' | 'safe_default';
export type PdplCategory = 'non_personal' | 'personal' | 'sensitive';
export type NdmoLevel = 'public' | 'confidential' | 'secret' | 'top_secret';
export type ScanStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'retrying';
export type ConnectionStatus = 'untested' | 'ok' | 'warning' | 'error';
export type Basis = 'observed' | 'declared' | 'rule' | 'ai_suggested' | 'specialist_confirmed';
export type SslMode = 'disable' | 'allow' | 'prefer' | 'require' | 'verify-ca' | 'verify-full';

export type Params = Record<string, unknown>;

export interface ReasonRef {
  key: string;
  params?: Params;
}

export interface ConnectionIn {
  host: string;
  port?: number | null;
  database: string;
  username: string;
  password?: string | null;
  sslmode?: SslMode | null;
  schemas?: string[];
}

export interface ConnectionOut {
  host: string;
  port: number | null;
  database: string;
  username: string;
  sslmode: string | null;
  schemas: string[];
  has_password: boolean;
}

export interface SourceIn {
  name: string;
  kind: SourceKind;
  owner?: string;
  business_description?: string;
  environment?: Environment;
  access_limits?: string;
  visible_to_roles?: string[];
  connection?: ConnectionIn | null;
  sample_size?: number;
}

export type SourcePatch = Partial<Omit<SourceIn, 'kind'>>;

export interface ConnectionCheck {
  ok: boolean;
  read_only: boolean | null;
  can_write: boolean;
  write_privileges: string[];
  server_version: string;
  schemas: string[];
  tables: number;
  latency_ms: number;
  error: string | null;
  warnings: string[];
  checked_at: string | null;
}

export interface FileInfo {
  filename: string;
  size_bytes: number;
  format: string;
  uploaded_at: string;
  tables: string[];
  pending_scan: boolean;
}

export interface SourceStats {
  tables: number;
  columns: number;
  personal: number;
  sensitive: number;
  pending_review: number;
  confirmed: number;
}

export interface ScanStats {
  tables: number;
  columns: number;
  personal: number;
  sensitive: number;
  needs_review: number;
  high_band: number;
  relationships_inferred: number;
  memory_applied: number;
  changed: number;
  duration_ms: number;
  ai?: AiPassStats;
  [extra: string]: unknown;
}

/** The AI pass of one scan (rules first, the model on what the rules left uncertain). */
export interface AiPassStats {
  status: 'off' | 'ok' | 'partial' | 'unavailable';
  model: string | null;
  mode: 'selective' | 'all';
  reason: string | null;
  columns_total: number;
  columns_selected: number;
  columns_answered: number;
  columns_raised: number;
  calls: number;
  failed_calls: number;
  invalid_calls: number;
  skipped_calls: number;
  seconds: number;
  latency_mean_s: number | null;
  latency_p50_s: number | null;
  latency_p95_s: number | null;
  errors: Record<string, number>;
  calibrator: string;
  calibrated: boolean;
  calibrated_for?: string | null;
  strength: number | null;
}

export interface Scan {
  id: string;
  source_id: string;
  job_id: string | null;
  status: ScanStatus;
  progress: number | null;
  stats: ScanStats;
  error: string | null;
  triggered_by: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface Source {
  id: string;
  name: string;
  kind: SourceKind;
  owner: string;
  business_description: string;
  environment: Environment;
  access_limits: string;
  visible_to_roles: string[];
  connection: ConnectionOut | null;
  file: FileInfo | null;
  sample_size: number;
  connection_status: ConnectionStatus;
  connection_check: ConnectionCheck | null;
  last_scan: Scan | null;
  stats: SourceStats;
  created_at: string;
  updated_at: string;
}

export interface SourceDetail extends Source {
  scans: Scan[];
}

export interface TableSummary {
  id: string;
  source_id: string;
  schema_name: string;
  table_name: string;
  row_estimate: number | null;
  column_count: number;
  subject: string;
  domain_key: string | null;
  pdpl_max: PdplCategory;
  ndmo_max: NdmoLevel;
  personal_columns: number;
  sensitive_columns: number;
  pending_review: number;
  value_score: number | null;
  value_level: string | null;
  present: boolean;
}

export interface ColumnSummary {
  id: string;
  source_id: string;
  source_name: string;
  table_id: string;
  schema_name: string;
  table_name: string;
  column_name: string;
  data_type: string;
  type_key: string;
  type_name: L10n;
  pdpl_category: PdplCategory;
  special_flags: string[];
  ndmo_level: NdmoLevel;
  identifier_strength: string;
  domain_key: string;
  certainty: number;
  band: Band;
  calibrated: boolean;
  needs_review: boolean;
  basis: Basis;
  review_status: ReviewStatus;
  reviewed_by: string | null;
  reviewed_at: string | null;
  null_rate: number | null;
  memory_applied: boolean;
  top_reason: ReasonRef | null;
}

export interface Signal {
  source: string;
  producer: string;
  rule: string;
  type_key: string;
  pdpl: PdplCategory;
  strength: number;
  hard: boolean;
  basis: Basis;
  reason: ReasonRef;
  supports: boolean;
  contains: string[];
  /** The model behind an AI signal (producer `llm`). */
  model?: string | null;
}

export interface HistoryItem {
  id: string;
  at: string;
  actor: string | null;
  action: string;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  reason: string | null;
}

export interface Alternative {
  type_key: string;
  score: number;
  pdpl: PdplCategory;
}

export interface ShapeShare {
  shape: string;
  share: number;
}

export interface ColumnProfileOut {
  rows?: number | null;
  non_null?: number | null;
  distinct?: number | null;
  null_rate?: number | null;
  distinct_ratio?: number | null;
  min_length?: number | null;
  max_length?: number | null;
  avg_length?: number | null;
  sample_size?: number | null;
  exact?: boolean;
  shapes?: ShapeShare[];
}

export interface QualityIssue {
  column?: string | null;
  key: string;
  dimension?: string;
  rate?: number | null;
  count?: number | null;
  sample?: number | null;
  params?: Params;
}

export type QualityDimension = 'completeness' | 'validity' | 'uniqueness' | 'consistency' | 'timeliness';

export interface QualityOut {
  scores?: Partial<Record<QualityDimension | 'overall', number | null>>;
  issues?: QualityIssue[];
  [extra: string]: unknown;
}

export interface ValueReason {
  key: string;
  params?: Params;
  impact?: number;
}

export interface ValueOut {
  score?: number | null;
  level?: string | null;
  statement?: L10n | null;
  reasons?: ValueReason[];
}

export interface Restriction {
  kind: string;
  column?: string | null;
  severity?: string;
  params?: Params;
}

export interface ColumnDetail extends ColumnSummary {
  ordinal: number;
  nullable: boolean;
  is_primary_key: boolean;
  is_foreign_key: boolean;
  references: string | null;
  comment: string | null;
  meaning: L10n | null;
  reasons: ReasonRef[];
  signals: Signal[];
  alternatives: Alternative[];
  contains: string[];
  machine: Record<string, unknown>;
  profile: ColumnProfileOut;
  masked_samples: string[];
  quality: QualityOut;
  review_reason: string | null;
  history: HistoryItem[];
  memory: { corrected_by?: string | null; corrected_at?: string | null; reason?: string | null; type_key?: string } | null;
  /** What the certainty is calibrated for: `rules`, a model name, or null (uncalibrated). */
  calibrated_for?: string | null;
}

export interface Relationship {
  id: string;
  from_table: string;
  from_columns: string[];
  to_table_id: string;
  to_table: string;
  to_columns: string[];
  declared: boolean;
  confidence: number;
  evidence: Record<string, unknown>;
}

export interface TableDetail extends TableSummary {
  comment: string | null;
  primary_key: string[];
  quality: QualityOut;
  value: ValueOut;
  restrictions: Restriction[];
  columns: ColumnSummary[];
  relationships: Relationship[];
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface CorrectIn {
  type_key: string;
  pdpl_category?: PdplCategory | null;
  special_flags?: string[] | null;
  ndmo_level?: NdmoLevel | null;
  reason: string;
  remember?: boolean;
}

export interface BulkConfirmOut {
  confirmed: number;
  skipped: { id: string; reason: string }[];
}

export interface ReviewSummary {
  pending: number;
  needs_review: number;
  high_ready: number;
  safe_default: number;
  confirmed: number;
  corrected: number;
  by_source: { source_id: string; source_name?: string; pending?: number; [extra: string]: unknown }[];
}

export interface DomainDescription {
  meaning: L10n;
  contents: L10n;
  boundaries: L10n;
  relations: L10n;
}

export interface DomainTableRef {
  id?: string;
  schema?: string;
  name?: string;
  columns?: number;
}

export interface DomainRelated {
  key: string;
  via?: string;
  columns?: number;
}

export interface Domain {
  id: string;
  source_id: string;
  source_name: string;
  key: string;
  name: L10n;
  description: DomainDescription;
  basis: Basis;
  edited_by: string | null;
  edited_at: string | null;
  stats: { tables?: number; columns?: number; personal?: number; sensitive?: number; [extra: string]: unknown };
  tables: DomainTableRef[];
  related: DomainRelated[];
  ai_model?: string | null;
}

export interface DomainPatch {
  name?: L10n;
  description?: DomainDescription;
  reset?: boolean;
}

export interface TableQuality {
  table_id: string;
  source_id: string;
  source_name: string;
  schema_name: string;
  table_name: string;
  row_estimate: number | null;
  pdpl_max: PdplCategory;
  quality: QualityOut;
  value: ValueOut;
  restrictions: Restriction[];
}

export interface OverviewKpis {
  sources: number;
  tables: number;
  columns: number;
  personal: number;
  sensitive: number;
  pending_review: number;
  high_ready: number;
  confirmed: number;
  confirmed_share: number;
  [extra: string]: unknown;
}

export interface Overview {
  kpis: OverviewKpis;
  by_pdpl: Record<string, number>;
  by_ndmo: Record<string, number>;
  by_flag: Record<string, number>;
  by_domain: { key: string; name?: L10n; columns?: number; personal?: number; sensitive?: number; [extra: string]: unknown }[];
  review_preview: ColumnSummary[];
  sources: Source[];
  recent_scans: Scan[];
  calibrated: boolean;
  calibrated_for?: string | null;
  ai?: AiPassStats | null;
  /** Live counts behind the six steps from a source to a reviewed catalog. */
  journey?: Partial<Record<JourneyKey, number>>;
}

export type JourneyKey =
  | 'sources'
  | 'sources_with_owner'
  | 'sources_with_limits'
  | 'tables'
  | 'columns'
  | 'relationships_declared'
  | 'relationships_inferred'
  | 'domains'
  | 'domains_described'
  | 'domains_ai_suggested'
  | 'domains_confirmed'
  | 'tables_valued'
  | 'tables_reduced_value'
  | 'tables_restricted'
  | 'pending'
  | 'corrected'
  | 'confirmed'
  | 'corrections_in_memory';

// AI layer & model evaluation ------------------------------------------------

export interface AiSettings {
  invocation: 'selective' | 'all';
  batch_size: number;
  describe_domains: boolean;
}

export interface AiStatus {
  provider: string;
  connected: boolean;
  reason: string | null;
  model: string;
  describe_model: string;
  calibrated_for: string | null;
  strength: number;
  fitted_models: string[];
  settings: AiSettings;
  prompt_version: string;
}

export type EvalMetricKey =
  | 'pdpl_accuracy'
  | 'sensitive_recall'
  | 'personal_or_sensitive_recall'
  | 'over_flag_rate'
  | 'under_flag_rate'
  | 'type_accuracy'
  | 'ndmo_accuracy'
  | 'review_share'
  | 'high_band_share'
  | 'high_band_precision';

export interface EvalDelta {
  delta: number;
  ci: [number, number] | null;
  significant: boolean;
  better: boolean;
}

export interface EvalMiss {
  key: string;
  kind: 'under_flag' | 'over_flag' | 'wrong_type';
  gold: { type: string; pdpl: PdplCategory };
  pred: { type: string; pdpl: PdplCategory };
  band: Band;
  certainty: number;
  /** Reasons with their parameters (older result files hold bare keys). */
  reasons: (ReasonRef | string)[];
  ai: { type: string | null; pdpl: string | null; rationale: string | null } | null;
}

export interface EvalReliabilityBin {
  low: number;
  high: number;
  n: number;
  certainty: number;
  accuracy: number;
}

export interface EvalAiStats {
  model?: string;
  status?: string;
  columns_sent?: number;
  share_sent?: number | null;
  columns_answered?: number;
  columns_raised?: number;
  calls: number;
  failed_calls?: number;
  invalid_calls?: number;
  latency_mean_s?: number | null;
  latency_p50_s?: number | null;
  latency_p95_s?: number | null;
  model_seconds?: number;
  prompt_tokens_mean?: number | null;
  answer_tokens_mean?: number | null;
  strength?: number | null;
  calibrated?: boolean;
}

export interface EvalDatasetResult {
  dataset: string;
  split: string;
  kind: 'gold' | 'synthetic';
  columns: number;
  metrics: Record<EvalMetricKey, number | null>;
  counts: Record<EvalMetricKey, [number, number]>;
  ci: Record<EvalMetricKey, [number, number] | null>;
  delta_vs_rules?: Record<EvalMetricKey, EvalDelta | null>;
  confusion: Record<PdplCategory, Record<PdplCategory, number>>;
  reliability: EvalReliabilityBin[];
  ece: number;
  miss_counts: Record<EvalMiss['kind'], number>;
  misses: EvalMiss[];
  ai: EvalAiStats;
  calibrated_for: string | null;
  seconds: number;
}

export interface EvalApproach {
  approach: string;
  model: string | null;
  mode: string | null;
  prompt_version: string | null;
  generated_at: string;
  datasets: Record<string, EvalDatasetResult>;
}

export interface Evaluation {
  available: boolean;
  protocol: Record<string, unknown>;
  datasets: { key: string; columns: number }[];
  approaches: EvalApproach[];
}

export interface TaxonomyType {
  key: string;
  domain: string;
  en: string;
  ar: string;
  pdpl: PdplCategory;
  flags: string[];
  ndmo: NdmoLevel;
  identifier: string;
}

export interface TaxonomyItem {
  key: string;
  en: string;
  ar: string;
  [extra: string]: unknown;
}

export interface Taxonomy {
  version: string;
  types: TaxonomyType[];
  flags: TaxonomyItem[];
  domains: TaxonomyItem[];
  pdpl_categories: TaxonomyItem[];
  ndmo_levels: TaxonomyItem[];
  roles: string[];
}

export interface ColumnFilters {
  source_id?: string;
  table_id?: string;
  q?: string;
  pdpl?: string[];
  flag?: string[];
  ndmo?: string[];
  status?: string[];
  band?: string[];
  domain?: string;
  type?: string;
  certainty_min?: number;
  certainty_max?: number;
  needs_review?: boolean;
  sort?: string;
  page?: number;
  page_size?: number;
}

/** The report endpoint returns a structured document; the page renders what it finds. */
export interface CatalogReport {
  generated_at?: string;
  source?: Source | null;
  sources?: Source[];
  summary?: Record<string, unknown>;
  tables?: (TableSummary & { columns?: ColumnSummary[]; value?: ValueOut; restrictions?: Restriction[] })[];
  columns?: ColumnSummary[];
  [extra: string]: unknown;
}

// Data map (/map, /map/path, /map/linkability) ------------------------------------------

export interface MapSource {
  id: string;
  name: string;
  kind: SourceKind;
}

export interface MapDomain {
  id: string | null;
  source_id: string;
  key: string;
  name: L10n;
  basis: string;
  tables: number;
  personal: number;
  sensitive: number;
}

export interface MapNode {
  id: string;
  source_id: string;
  schema_name: string;
  table_name: string;
  subject: string;
  domain_key: string | null;
  pdpl_max: PdplCategory;
  ndmo_max: NdmoLevel;
  column_count: number;
  personal_columns: number;
  sensitive_columns: number;
  pending_review: number;
  row_estimate: number | null;
  value_score: number | null;
  value_level: string | null;
  has_primary_key: boolean;
  degree: number;
}

export interface MapEdge {
  id: string;
  source_id: string;
  from_table_id: string;
  from_columns: string[];
  to_table_id: string;
  to_columns: string[];
  declared: boolean;
  confidence: number;
  ownership: boolean;
  evidence: { name_score?: number; overlap?: number; checked?: number; orphan_rate?: number };
}

export interface MapColumn {
  id: string;
  table_id: string;
  name: string;
  type_key: string;
  pdpl_category: PdplCategory;
  identifier_strength: string;
  is_primary_key: boolean;
  is_foreign_key: boolean;
}

export interface LinkTotals {
  tables: number;
  personal: number;
  sensitive: number;
}

export type LinkTier = 'direct' | 'value_match' | 'indirect';

export interface DataMap {
  generated_at: string;
  sources: MapSource[];
  domains: MapDomain[];
  nodes: MapNode[];
  edges: MapEdge[];
  columns: MapColumn[];
  insights: {
    tables: number;
    declared: number;
    inferred: number;
    hubs: { table_id: string; degree: number }[];
    isolated: string[];
    personal_without_pk: string[];
    most_linkable: { column_id: string; table_id: string; totals: Record<LinkTier, LinkTotals> } | null;
  };
}

export interface PathHop {
  edge_id: string;
  start_table_id: string;
  end_table_id: string;
  key_table_id: string;
  key_columns: string[];
  ref_table_id: string;
  ref_columns: string[];
  declared: boolean;
  confidence: number;
  forward: boolean;
}

export interface JoinPath {
  from_table_id: string;
  to_table_id: string;
  found: boolean;
  hops: PathHop[];
}

export interface LinkReach {
  table_id: string;
  hops: number;
  via_edge_id: string | null;
  column_ids: string[];
}

export interface Linkability {
  column_id: string;
  table_id: string;
  type_key: string;
  matched_by_value: boolean;
  direct: LinkReach[];
  value_match: LinkReach[];
  indirect: LinkReach[];
  totals: Record<LinkTier, LinkTotals>;
}

// "How Athar reads this database" (/sources/{id}/connection) ----------------------------

export interface ConnectionFacts {
  source: { id: string; name: string; kind: SourceKind; owner: string; environment: Environment; access_limits: string; visible_to_roles: string[] };
  connector: {
    driver: string;
    host: string;
    port: number | null;
    database: string;
    role: string;
    sslmode: SslMode | null;
    schemas_configured: string[];
    schemas_seen: string[];
    connection_status: ConnectionStatus;
    checked: boolean;
    check_ok: boolean | null;
    read_only_session: boolean | null;
    read_only_verified: boolean;
    can_write: boolean;
    write_privileges: string[];
    warnings: string[];
    error: string | null;
    server_version: string;
    latency_ms: number | null;
    checked_at: string | null;
    tables_visible: number | null;
    connect_timeout_s: number;
    statement_timeout_s: number;
    has_password: boolean;
  };
  read: {
    sample_size: number;
    masked_samples_kept: number;
    exact_stats_up_to_rows: number;
    scanned: boolean;
    scan_id: string | null;
    scan_status: string | null;
    scanned_at: string | null;
    duration_ms: number | null;
    tables: number | null;
    columns: number | null;
    relationships_declared: number;
    relationships_inferred: number;
    file: { filename: string; format: string; size_bytes: number; pending_scan: boolean } | null;
  };
  classification: {
    producers: string[];
    ai: {
      provider: string;
      configured_model: string;
      enabled: boolean;
      last_status: string | null;
      last_model: string | null;
      last_reason: string | null;
      columns_selected: number | null;
      columns_answered: number | null;
      columns_raised: number | null;
    };
    calibrated_for: string | null;
    bands: Record<Band, number>;
    high_band_last_scan: number | null;
    needs_review_last_scan: number | null;
  };
  review: {
    pending: number;
    confirmed: number;
    corrected: number;
    corrections_in_memory: number;
    memory_applied_last_scan: number | null;
    reopened_last_scan: number | null;
  };
  consumers: { key: string; name: L10n; enabled: boolean; state: string; reason_key: string | null }[];
  retention: { samples_days: number; audit_days: number };
}
