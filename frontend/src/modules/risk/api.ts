import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { apiClient, isApiError } from '@/app/apiClient';
import type { L10n, Page } from '@/app/api/types';
import { translateApiKey } from '@/app/i18n';
import { toast } from '@/components/ui';

/* Types mirror backend/app/modules/risk/schemas.py (docs/modules/risk.md). */

export type Basis = 'observed' | 'declared' | 'rule' | 'ai_suggested' | 'specialist_confirmed';
export type RiskLevel = 'low' | 'medium' | 'high' | 'very_high';
export type Priority = 'P1' | 'P2' | 'P3' | 'P4';
export type WorkflowState = 'draft' | 'submitted' | 'approved' | 'returned';
export type ContractStatus = 'draft' | 'incomplete' | 'in_review' | 'approved' | 'stale';
export type MitigationState = 'planned' | 'in_progress' | 'implemented';
export type CitationRef = {
  source_id: string;
  article: string;
  /** The citation in each UI language ("PDPL Art. 31" / "نظام حماية البيانات الشخصية، المادة 31"). */
  label?: L10n;
  /** Official page of the authoritative (Arabic) text. */
  url?: string | null;
};
export type Citation = 'platform_proposed' | CitationRef;

export interface Recipient {
  name: string;
  role: 'processor' | 'sub_processor' | 'independent_controller' | 'public_entity' | 'other';
  country?: string | null;
}

/** Answers on the activity form (risk-facts.schema.json). null / absent = not answered. */
export interface Facts {
  purpose_category?: string | null;
  legal_basis?: string | null;
  controller_type?: string | null;
  data_subject_categories?: string[] | null;
  data_subjects_count?: number | null;
  large_scale?: boolean | null;
  collection_sources?: string[] | null;
  recipients?: Recipient[] | null;
  transfers_outside_ksa?: boolean | null;
  transfer_countries?: string[] | null;
  retention_period?: string | null;
  automated_decisions?: string | null;
  profiling?: boolean | null;
  continuous_monitoring?: boolean | null;
  new_technology?: boolean | null;
  links_datasets_from_different_sources?: boolean | null;
  access_scope?: string | null;
  serious_harm_likely?: boolean | null;
}
export type FactKey = keyof Facts;

export interface AssessmentSummary {
  id: string;
  status: WorkflowState;
  contract_status: ContractStatus;
  version: number;
  stale: boolean;
  needs_re_review: boolean;
  review_priority: Priority | null;
  priority: Priority | null;
  priority_raised: boolean;
  inherent_level: RiskLevel | null;
  residual_level: RiskLevel | null;
  severity: number | null;
  likelihood: number | null;
  severity_after: number | null;
  likelihood_after: number | null;
  dpia_required: boolean;
  missing_count: number;
  review_due_at: string | null;
  approved_at: string | null;
  submitted_at: string | null;
  updated_at: string;
}

export interface ActivityRow {
  id: string;
  key: string;
  name: L10n;
  owner: string;
  department: string | null;
  purpose_category: string | null;
  elements: number;
  updated_at: string;
  assessment: AssessmentSummary;
}

export interface FactView {
  path: string;
  label: L10n;
  value: unknown;
  answered: boolean;
  required: boolean;
  missing: boolean;
  basis: Basis | null;
  by: string | null;
  at: string | null;
  /** The AI model behind a suggested (or confirmed suggested) answer. */
  model?: string | null;
  citation: Citation | null;
  assumed_factors: string[];
}

export interface ElementOut {
  id: string;
  catalog_element_id: string | null;
  system: string | null;
  table: string | null;
  column: string | null;
  label: string;
  type_key: string;
  type_label: L10n | null;
  pdpl_category: 'non_personal' | 'personal' | 'sensitive';
  flags: string[];
  ndmo_level: 'public' | 'confidential' | 'secret' | 'top_secret' | null;
  basis: Basis;
  catalog_basis: string | null;
  catalog_confirmed: boolean | null;
  synced_at: string | null;
}

export interface EvidenceRequest {
  id: string;
  fact_path: string;
  label: L10n;
  requested_from: string;
  message: string | null;
  status: 'open' | 'answered' | 'cancelled';
  created_at: string;
  created_by: string | null;
  closed_at: string | null;
}

export interface ActivityDetail extends ActivityRow {
  purpose: L10n | null;
  description: L10n | null;
  systems: string[];
  internal_recipients: string[];
  security_measures: string[];
  facts: FactView[];
  answers: Facts;
  element_list: ElementOut[];
  evidence_requests: EvidenceRequest[];
  catalog_available: boolean;
  created_at: string;
  created_by: string | null;
  updated_by: string | null;
}

export interface CompletenessItem {
  path: string;
  label: L10n;
  citation: Citation;
  state: 'answered' | 'missing' | 'unconfirmed';
  basis: Basis | null;
  open_request_id: string | null;
}

export interface FactSource {
  kind: 'fact' | 'element';
  ref: string;
  label: L10n;
  basis: Basis;
}

export interface Factor {
  id: string;
  kind: 'severity_floor' | 'aggravating' | 'likelihood' | 'dpia_trigger';
  present: boolean;
  assumed: boolean;
  basis: Basis;
  citation: Citation;
  related_articles: string[];
  explanation: L10n;
  level: number | null;
  add: number | null;
  points: number | null;
  phase: string | null;
  fact_paths: string[];
  sources: FactSource[];
}

export interface Risk {
  key: string;
  title: L10n;
  description: L10n;
  basis: Basis;
  citation: Citation;
  related_articles: string[];
  severity: number;
  severity_factors: string[];
  likelihood_points: number;
  likelihood: number;
  likelihood_factors: string[];
  inherent_level: RiskLevel;
  applied_mitigations: string[];
  severity_after: number;
  likelihood_points_after: number;
  likelihood_after: number;
  residual_level: RiskLevel;
  assumed: boolean;
  suggested_mitigations: string[];
  explanation: L10n;
}

export interface Assumption {
  factor_id: string;
  kind: string;
  text: L10n;
  explanation: L10n;
  unknown_facts: string[];
}

export interface Mitigation {
  id: string;
  rule_id: string | null;
  title: L10n;
  citation: Citation | null;
  reduces: 'likelihood_points' | 'severity_levels' | null;
  amount: number | null;
  owner: string;
  due_date: string | null;
  status: MitigationState;
  evidence_ref: string | null;
  notes: string | null;
  risk_keys: string[];
  evidenced: boolean;
  applied: boolean;
  ignored_reason: string | null;
  overdue: boolean;
  created_at: string;
  updated_at: string;
}

export interface CatalogueMitigation {
  id: string;
  title: L10n;
  citation: Citation;
  reduces: 'likelihood_points' | 'severity_levels';
  amount: number;
  explanation: L10n;
  relevant: boolean;
  risk_keys: string[];
}

export interface LevelSnapshot {
  severity: number;
  likelihood: number;
  likelihood_points: number;
  inherent_level: RiskLevel;
  severity_after: number;
  likelihood_after: number;
  likelihood_points_after: number;
  residual_level: RiskLevel;
  priority: Priority;
  dpia_required: boolean;
  applied_mitigations: string[];
  missing_fields: string[];
}

export interface Comparison {
  id: string;
  created_at: string;
  actor: string | null;
  trigger: string;
  from_version: number;
  to_version: number;
  mitigation_title: L10n | null;
  before: LevelSnapshot;
  after: LevelSnapshot;
  change: 'raised' | 'lowered' | 'unchanged';
  explanation: L10n;
  details: L10n[];
}

export interface Version {
  version: number;
  created_at: string;
  actor: string | null;
  trigger: string;
  trigger_params: Record<string, unknown>;
  input_hash: string;
  rules_version: string;
  inherent_level: RiskLevel;
  residual_level: RiskLevel;
  priority: Priority;
}

export interface WorkflowEvent {
  id: string;
  created_at: string;
  action: string;
  version: number;
  actor: string | null;
  comment: string | null;
  input_hash: string | null;
  params: Record<string, unknown>;
}

export interface ReReviewReason {
  key: string;
  params: Record<string, unknown>;
  at: string;
  priority: Priority | null;
  from_priority: Priority | null;
  /** Why, in both languages (built by the API from the key and its parameters). */
  text?: L10n | null;
}

export interface AssessmentDetail {
  summary: AssessmentSummary;
  activity: { id: string; key: string; name: L10n; owner: string; department: string | null; purpose: L10n | null };
  rules_version: string;
  rules_approval: string;
  input_hash: string | null;
  approved_input_hash: string | null;
  approved_version: number | null;
  approved_by: string | null;
  submitted_by: string | null;
  returned_comment: string | null;
  re_review_reasons: ReReviewReason[];
  result: {
    status: 'complete' | 'blocked_missing_information';
    severity: number;
    likelihood: number;
    likelihood_points: number;
    inherent_level: RiskLevel;
    severity_after: number;
    likelihood_after: number;
    likelihood_points_after: number;
    residual_level: RiskLevel;
    dpia_required: boolean;
    priority: Priority;
    projected_residual_level: RiskLevel | null;
    projected_severity_after: number | null;
    projected_likelihood_after: number | null;
    inherent_explanation: L10n;
    residual_explanation: L10n;
  };
  completeness: {
    complete: boolean;
    can_finalise: boolean;
    missing_count: number;
    unconfirmed_count: number;
    items: CompletenessItem[];
    blocked_explanation: L10n | null;
  };
  screening: {
    required: boolean;
    requirement_citation: string;
    requirement_ref?: CitationRef;
    triggers: { id: string; present: boolean; assumed: boolean; basis: Basis; citation: Citation; explanation: L10n; phase: string | null }[];
  };
  factors: Factor[];
  risks: Risk[];
  assumptions: Assumption[];
  confirmed_facts: FactView[];
  mitigations: Mitigation[];
  mitigation_catalogue: CatalogueMitigation[];
  comparisons: Comparison[];
  versions: Version[];
  history: WorkflowEvent[];
  permissions: { can_edit: boolean; can_submit: boolean; can_approve: boolean; can_return: boolean; can_confirm: boolean };
}

export interface QueueItem {
  assessment_id: string;
  activity_id: string;
  name: L10n;
  owner: string;
  status: WorkflowState;
  contract_status: ContractStatus;
  stale: boolean;
  review_priority: Priority | null;
  priority: Priority | null;
  priority_raised: boolean;
  residual_level: RiskLevel | null;
  reasons: ReReviewReason[];
  review_due_at: string | null;
  missing_count: number;
}

export interface HeatCellActivity {
  assessment_id: string;
  activity_id: string;
  name: L10n;
  owner?: string;
  status?: WorkflowState;
  stale?: boolean;
  dpia_required?: boolean;
  missing_count?: number;
  inherent_level?: RiskLevel | null;
  residual_level?: RiskLevel | null;
  /** [severity, likelihood] on the inherent and the residual map. */
  inherent?: [number | null, number | null];
  residual?: [number | null, number | null];
}

export interface HeatCell {
  severity: number;
  likelihood: number;
  level: RiskLevel;
  count: number;
  activities: HeatCellActivity[];
}

export interface Overview {
  kpis: {
    activities: number;
    high_residual: number;
    dpia_required: number;
    pending_approval: number;
    stale: number;
    needs_re_review: number;
    blocked: number;
    approved: number;
  };
  heatmap_inherent: HeatCell[];
  heatmap_residual: HeatCell[];
  re_review_queue: QueueItem[];
  pending_approval: QueueItem[];
  blocked: QueueItem[];
  catalog_available: boolean;
  rules_version: string;
  rules_approval: string;
  rules_last_verified: string;
}

export interface CatalogElement {
  id: string;
  system: string;
  table: string;
  column: string;
  type_key: string | null;
  pdpl_category: 'non_personal' | 'personal' | 'sensitive';
  special_flags: string[];
  ndmo_level: 'public' | 'confidential' | 'secret' | 'top_secret';
  basis: Basis;
  confirmed: boolean;
}

export interface Meta {
  rules_version: string;
  rules_last_verified: string;
  rules_approval: string;
  catalog_available: boolean;
  fact_labels: Record<string, L10n>;
  required_facts: { path: string; en: string; ar: string; citation: Citation }[];
  mitigations: { id: string; title: L10n; citation: Citation; reduces: string; amount: number; explanation: L10n }[];
  data_types: { key: string; label: L10n; pdpl: string; flags: string[]; domain: string }[];
  flags: Record<string, L10n>;
  domains: Record<string, L10n>;
  risk_levels: { key: RiskLevel; en: string; ar: string }[];
  severity_levels: { level: number; key: string; en: string; ar: string }[];
  likelihood_levels: { level: number; key: string; en: string; ar: string }[];
  principles: { id: string; explanation: L10n }[];
  priorities: Record<RiskLevel, { priority: Priority; review_within_days: number; en: string; ar: string }>;
  large_volume_threshold: number;
}

export interface ExtractResult {
  engine: 'heuristic' | 'model';
  /** The local model that made the suggestion; null when the heuristic answered. */
  model?: string | null;
  facts: { path: string; value: unknown; confidence: number; evidence: string }[];
  data_types: { type: string; confidence: number; evidence: string }[];
  missing: string[];
  /** Model answers withheld by code (invalid, or lowering the risk without a quote). */
  dropped?: { path: string; reason: string }[];
  fallback_reason?: string | null;
}

export interface Explanation {
  summary: L10n;
  points: L10n[];
  engine: 'heuristic' | 'model';
  model?: string | null;
  cited?: string[];
  dropped?: number;
  fallback_reason?: string | null;
}

export interface ManualElementIn {
  label?: string;
  type: string;
  pdpl_category?: string | null;
  flags?: string[];
  basis?: 'declared' | 'ai_suggested';
}

export interface TextIn {
  en: string;
  ar: string;
}

export interface ActivityCreate {
  key?: string;
  name: TextIn;
  purpose?: TextIn | null;
  description?: TextIn | null;
  owner: string;
  department?: string | null;
  systems?: string[];
  internal_recipients?: string[];
  security_measures?: string[];
  facts?: Facts;
  fact_sources?: Record<string, 'declared' | 'ai_suggested'>;
  /** The model behind the ai_suggested answers (null for the heuristic). */
  ai_model?: string | null;
  catalog_element_ids?: string[];
  data_categories?: ManualElementIn[];
}

export type ActivityUpdate = Partial<Omit<ActivityCreate, 'key' | 'catalog_element_ids' | 'data_categories'>>;

export interface MitigationIn {
  rule_id?: string | null;
  title?: TextIn | null;
  owner: string;
  due_date?: string | null;
  status: MitigationState;
  evidence_ref?: string | null;
  notes?: string | null;
}

// ---------------------------------------------------------------------------- visuals
export type FlowStage = 'subjects' | 'sources' | 'data' | 'systems' | 'purpose' | 'recipients' | 'countries' | 'retention';
export const FLOW_STAGES: FlowStage[] = ['subjects', 'sources', 'data', 'systems', 'purpose', 'recipients', 'countries', 'retention'];
export type FlowNodeState = 'known' | 'unknown' | 'suggested' | 'none';
export type FactorKind = Factor['kind'];

export interface FlowElement {
  id: string;
  label: string;
  type_key: string;
  type_label: L10n | null;
  pdpl_category: 'non_personal' | 'personal' | 'sensitive';
  flags: string[];
  basis: Basis;
  /** Discovery's column id; null for declared elements and unlinked demo ids. */
  catalog_element_id: string | null;
  system: string | null;
  table: string | null;
  column: string | null;
}

export interface FlowNodeData {
  id: string;
  stage: FlowStage;
  kind: string;
  value: unknown;
  label: L10n | null;
  state: FlowNodeState;
  basis: Basis | null;
  model: string | null;
  fact_paths: string[];
  role: 'internal' | 'processor' | 'third_party' | null;
  country: string | null;
  cross_border: boolean;
  sensitive: boolean;
  flags: string[];
  elements: FlowElement[];
  attributes: Record<string, unknown>;
  factor_ids: string[];
  assumed_factor_ids: string[];
  required: boolean;
  blocks_final: boolean;
  open_request_id: string | null;
  mitigation_ids: string[];
}

export interface FlowEdgeData {
  id: string;
  source: string;
  target: string;
  cross_border: boolean;
  unknown: boolean;
  factor_ids: string[];
}

export interface FlowFactor {
  id: string;
  kind: FactorKind;
  assumed: boolean;
  basis: Basis;
  explanation: L10n;
  citation: Citation;
  level: number | null;
  add: number | null;
  points: number | null;
  node_ids: string[];
  edge_ids: string[];
  mitigation_ids: string[];
}

export interface FlowMitigation {
  id: string;
  rule_id: string | null;
  title: L10n;
  status: MitigationState;
  owner: string;
  due_date: string | null;
  overdue: boolean;
  evidenced: boolean;
  applied: boolean;
  ignored_reason: string | null;
  reduces: string | null;
  amount: number | null;
  factor_ids: string[];
  node_ids: string[];
}

export interface FlowMissing {
  path: string;
  label: L10n;
  state: 'missing' | 'unconfirmed';
  required: boolean;
  node_id: string | null;
  assumed_factor_ids: string[];
  open_request_id: string | null;
}

export interface ActivityFlow {
  activity_id: string;
  assessment_id: string;
  name: L10n;
  version: number;
  workflow_status: WorkflowState;
  stale: boolean;
  assessment_state: 'complete' | 'blocked_missing_information';
  inherent_level: RiskLevel;
  residual_level: RiskLevel;
  projected_residual_level: RiskLevel | null;
  dpia_required: boolean;
  dpia_triggers: string[];
  catalog_available: boolean;
  rules_version: string;
  nodes: FlowNodeData[];
  edges: FlowEdgeData[];
  factors: FlowFactor[];
  mitigations: FlowMitigation[];
  missing: FlowMissing[];
}

export type StepKind = 'inherent' | 'evidenced' | 'residual' | 'planned' | 'projected';

export interface AssessmentStep {
  kind: StepKind;
  mitigation_id: string | null;
  rule_id: string | null;
  title: L10n | null;
  owner: string | null;
  status: MitigationState | null;
  due_date: string | null;
  overdue: boolean;
  reduces: string | null;
  amount: number | null;
  severity: number;
  likelihood_points: number;
  likelihood: number;
  level: RiskLevel;
  delta_points: number;
  delta_severity: number;
  capped: boolean;
  level_change: 'raised' | 'lowered' | 'unchanged';
  explanation: L10n;
  comparison: { id: string; created_at: string; actor: string | null; from_version: number; to_version: number; explanation: L10n } | null;
}

export interface AssessmentSteps {
  steps: AssessmentStep[];
  not_counted: { mitigation_id: string; title: L10n; status: MitigationState; reason: string; reason_text: L10n }[];
  inherent_level: RiskLevel;
  residual_level: RiskLevel;
  projected_level: RiskLevel | null;
  consistent: boolean;
}

export interface ActionItem {
  id: string;
  assessment_id: string;
  activity_id: string;
  activity_name: L10n;
  activity_owner: string;
  workflow_status: WorkflowState;
  activity_residual_level: RiskLevel | null;
  rule_id: string | null;
  title: L10n;
  owner: string;
  due_date: string | null;
  status: MitigationState;
  evidence_ref: string | null;
  evidenced: boolean;
  applied: boolean;
  ignored_reason: string | null;
  overdue: boolean;
  due_soon: boolean;
  reduces: string | null;
  amount: number | null;
  risks: { key: string; title: L10n; residual_level: RiskLevel }[];
  risk_level: RiskLevel | null;
  updated_at: string;
}

export interface UncoveredRisk {
  assessment_id: string;
  activity_id: string;
  activity_name: L10n;
  activity_owner: string;
  risk_key: string;
  risk_title: L10n;
  inherent_level: RiskLevel;
  residual_level: RiskLevel;
  suggested: { id: string; title: L10n }[];
}

export interface ActionBoard {
  items: ActionItem[];
  uncovered: UncoveredRisk[];
  owners: string[];
  activities: { id: string; name: L10n }[];
  counts: { planned: number; in_progress: number; implemented: number; overdue: number; unevidenced: number; uncovered: number };
}

export interface ActionFilters {
  activity_id?: string;
  owner?: string;
  level?: RiskLevel;
  status?: MitigationState;
}

export interface LineageElement {
  catalog_element_id: string;
  linked: boolean;
  system: string | null;
  table: string | null;
  column: string | null;
  label: string;
  type_key: string;
  type_label: L10n | null;
  pdpl_category: 'non_personal' | 'personal' | 'sensitive';
  flags: string[];
  activities: {
    activity_id: string;
    assessment_id: string;
    name: L10n;
    owner: string;
    residual_level: RiskLevel | null;
    workflow_status: WorkflowState;
    stale: boolean;
    needs_re_review: boolean;
  }[];
}

export interface Lineage {
  elements: LineageElement[];
  shared: number;
  catalog_available: boolean;
}

// ---------------------------------------------------------------------------- query keys
const base = '/m/risk';
const enc = encodeURIComponent;

export const riskKeys = {
  all: ['risk'] as const,
  meta: ['risk', 'meta'] as const,
  overview: ['risk', 'overview'] as const,
  activities: (params: Record<string, unknown>) => ['risk', 'activities', params] as const,
  activity: (id: string) => ['risk', 'activity', id] as const,
  assessment: (id: string) => ['risk', 'assessment', id] as const,
  explain: (id: string) => ['risk', 'explain', id] as const,
  catalog: (q: string) => ['risk', 'catalog', q] as const,
  flow: (id: string) => ['risk', 'flow', id] as const,
  steps: (id: string) => ['risk', 'steps', id] as const,
  actions: (filters: ActionFilters) => ['risk', 'actions', filters] as const,
  lineage: (q: string) => ['risk', 'lineage', q] as const,
};

/** Translates an API error: the module's own codes first, then the platform's. */
export function useRiskError() {
  const { t } = useTranslation('risk');
  return (error: unknown) => {
    if (!isApiError(error)) {
      toast.error(t('errors:unknown'));
      return;
    }
    if (error.status === 401) return;
    const fallback = translateApiKey(error.messageKey, error.params);
    toast.error(t(`errors.${error.code}`, { ...error.params, defaultValue: fallback }), { id: `risk-error:${error.code}` });
  };
}

// ---------------------------------------------------------------------------- queries
export function useRiskMeta() {
  return useQuery({ queryKey: riskKeys.meta, queryFn: () => apiClient.get<Meta>(`${base}/meta`), staleTime: 10 * 60_000 });
}

export function useOverview() {
  return useQuery({ queryKey: riskKeys.overview, queryFn: () => apiClient.get<Overview>(`${base}/overview`) });
}

export function useActivities(params: { q?: string; status?: string; level?: string; page: number; page_size: number }) {
  return useQuery({
    queryKey: riskKeys.activities(params),
    queryFn: () => apiClient.get<Page<ActivityRow>>(`${base}/activities`, { query: params }),
    placeholderData: keepPreviousData,
  });
}

export function useActivity(id: string | undefined) {
  return useQuery({
    queryKey: riskKeys.activity(id ?? ''),
    queryFn: () => apiClient.get<ActivityDetail>(`${base}/activities/${enc(id ?? '')}`),
    enabled: !!id,
  });
}

export function useAssessment(id: string | undefined) {
  return useQuery({
    queryKey: riskKeys.assessment(id ?? ''),
    queryFn: () => apiClient.get<AssessmentDetail>(`${base}/assessments/${enc(id ?? '')}`),
    enabled: !!id,
  });
}

export function useExplanation(id: string | undefined) {
  return useQuery({
    queryKey: riskKeys.explain(id ?? ''),
    queryFn: () => apiClient.get<Explanation>(`${base}/assessments/${enc(id ?? '')}/explain`),
    enabled: !!id,
  });
}

export function useCatalogElements(q: string, enabled: boolean) {
  return useQuery({
    queryKey: riskKeys.catalog(q),
    queryFn: () => apiClient.get<{ available: boolean; items: CatalogElement[] }>(`${base}/catalog/elements`, { query: { q } }),
    enabled,
    placeholderData: keepPreviousData,
  });
}

export function useActivityFlow(id: string | undefined) {
  return useQuery({
    queryKey: riskKeys.flow(id ?? ''),
    queryFn: () => apiClient.get<ActivityFlow>(`${base}/activities/${enc(id ?? '')}/flow`),
    enabled: !!id,
  });
}

export function useAssessmentSteps(id: string | undefined) {
  return useQuery({
    queryKey: riskKeys.steps(id ?? ''),
    queryFn: () => apiClient.get<AssessmentSteps>(`${base}/assessments/${enc(id ?? '')}/steps`),
    enabled: !!id,
  });
}

export function useActionBoard(filters: ActionFilters) {
  return useQuery({
    queryKey: riskKeys.actions(filters),
    queryFn: () => apiClient.get<ActionBoard>(`${base}/actions`, { query: { ...filters } }),
    placeholderData: keepPreviousData,
  });
}

export function useLineage(q: string) {
  return useQuery({
    queryKey: riskKeys.lineage(q),
    queryFn: () => apiClient.get<Lineage>(`${base}/lineage`, { query: q ? { q } : {} }),
    placeholderData: keepPreviousData,
  });
}

// ---------------------------------------------------------------------------- mutations
function useInvalidate() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: riskKeys.all });
}

function useRiskMutation<TVars, TResult>(fn: (vars: TVars) => Promise<TResult>) {
  const invalidate = useInvalidate();
  const onError = useRiskError();
  return useMutation({
    mutationFn: fn,
    meta: { silentError: true },
    onError,
    onSuccess: () => invalidate(),
  });
}

export function useCreateActivity() {
  return useRiskMutation((body: ActivityCreate) => apiClient.post<ActivityDetail>(`${base}/activities`, body));
}

export function useUpdateActivity(id: string) {
  return useRiskMutation((body: ActivityUpdate) => apiClient.patch<ActivityDetail>(`${base}/activities/${enc(id)}`, body));
}

export function useAddElements(id: string) {
  return useRiskMutation((body: { catalog_element_ids?: string[]; manual?: ManualElementIn[] }) =>
    apiClient.post<ActivityDetail>(`${base}/activities/${enc(id)}/elements`, body),
  );
}

export function useRemoveElement(id: string) {
  return useRiskMutation((elementId: string) => apiClient.delete<ActivityDetail>(`${base}/activities/${enc(id)}/elements/${enc(elementId)}`));
}

export function useSyncElements(id: string) {
  return useRiskMutation(() => apiClient.post<ActivityDetail>(`${base}/activities/${enc(id)}/elements/sync`));
}

export function useConfirmFacts(id: string) {
  return useRiskMutation((paths: string[]) => apiClient.post<ActivityDetail>(`${base}/activities/${enc(id)}/facts/confirm`, { paths }));
}

export function useRequestEvidence(id: string) {
  return useRiskMutation((body: { paths: string[]; message?: string | null }) =>
    apiClient.post<ActivityDetail>(`${base}/activities/${enc(id)}/evidence-requests`, body),
  );
}

export function useUpdateEvidenceRequest() {
  return useRiskMutation(({ id, status }: { id: string; status: EvidenceRequest['status'] }) =>
    apiClient.patch<EvidenceRequest>(`${base}/evidence-requests/${enc(id)}`, { status }),
  );
}

export function useExtractFacts() {
  const onError = useRiskError();
  return useMutation({
    mutationFn: (text: string) => apiClient.post<ExtractResult>(`${base}/extract-facts`, { text }),
    meta: { silentError: true },
    onError,
  });
}

export function useAddMitigation(assessmentId: string) {
  return useRiskMutation((body: MitigationIn) => apiClient.post<AssessmentDetail>(`${base}/assessments/${enc(assessmentId)}/mitigations`, body));
}

export function useUpdateMitigation() {
  return useRiskMutation(({ id, body }: { id: string; body: Partial<MitigationIn> }) =>
    apiClient.patch<AssessmentDetail>(`${base}/mitigations/${enc(id)}`, body),
  );
}

export function useDeleteMitigation() {
  return useRiskMutation((id: string) => apiClient.delete<AssessmentDetail>(`${base}/mitigations/${enc(id)}`));
}

export function useSubmitAssessment(id: string) {
  return useRiskMutation((comment: string | null) => apiClient.post<AssessmentDetail>(`${base}/assessments/${enc(id)}/submit`, { comment }));
}

export function useApproveAssessment(id: string) {
  return useRiskMutation((body: { version: number; comment?: string | null }) =>
    apiClient.post<AssessmentDetail>(`${base}/assessments/${enc(id)}/approve`, body),
  );
}

export function useReturnAssessment(id: string) {
  return useRiskMutation((comment: string) => apiClient.post<AssessmentDetail>(`${base}/assessments/${enc(id)}/return`, { comment }));
}
