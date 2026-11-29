import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiClient, type QueryParams } from '@/app/apiClient';
import type {
  AiSettings,
  AiStatus,
  BulkConfirmOut,
  CatalogReport,
  ColumnDetail,
  ColumnFilters,
  ColumnSummary,
  ConnectionCheck,
  ConnectionFacts,
  ConnectionIn,
  CorrectIn,
  DataMap,
  Domain,
  DomainPatch,
  Evaluation,
  JoinPath,
  Linkability,
  Overview,
  Page,
  ReviewSummary,
  Scan,
  Source,
  SourceDetail,
  SourceIn,
  SourceKind,
  SourcePatch,
  TableDetail,
  TableQuality,
  TableSummary,
  Taxonomy,
} from './types';

/** TanStack Query hooks for /api/m/discovery (docs/modules/discovery.md, "API"). */
const BASE = '/m/discovery';
const enc = encodeURIComponent;

export const discoveryKeys = {
  all: ['discovery'] as const,
  overview: (sourceId?: string) => ['discovery', 'overview', sourceId ?? null] as const,
  taxonomy: ['discovery', 'taxonomy'] as const,
  sources: ['discovery', 'sources'] as const,
  source: (id: string) => ['discovery', 'sources', id] as const,
  scans: (sourceId: string) => ['discovery', 'sources', sourceId, 'scans'] as const,
  scan: (id: string) => ['discovery', 'scans', id] as const,
  tables: (sourceId: string) => ['discovery', 'sources', sourceId, 'tables'] as const,
  table: (id: string) => ['discovery', 'tables', id] as const,
  columns: (params: QueryParams) => ['discovery', 'columns', params] as const,
  column: (id: string) => ['discovery', 'column', id] as const,
  review: (params: QueryParams) => ['discovery', 'review', params] as const,
  reviewSummary: (sourceId?: string) => ['discovery', 'review-summary', sourceId ?? null] as const,
  domains: (sourceId?: string) => ['discovery', 'domains', sourceId ?? null] as const,
  quality: (sourceId?: string) => ['discovery', 'quality', sourceId ?? null] as const,
  report: (sourceId?: string) => ['discovery', 'report', sourceId ?? null] as const,
  aiStatus: ['discovery', 'ai-status'] as const,
  evaluation: ['discovery', 'evaluation'] as const,
  map: (sourceId?: string) => ['discovery', 'map', sourceId ?? null] as const,
  mapPath: (from: string, to: string) => ['discovery', 'map-path', from, to] as const,
  mapLinkability: (columnId: string, sourceId?: string) => ['discovery', 'map-linkability', columnId, sourceId ?? null] as const,
  connection: (sourceId: string) => ['discovery', 'connection', sourceId] as const,
};

const ACTIVE_SCAN: ReadonlySet<string> = new Set(['queued', 'running', 'retrying']);

export function isScanActive(scan: Scan | null | undefined): boolean {
  return !!scan && ACTIVE_SCAN.has(scan.status);
}

/** Download links (served by the API with a Content-Disposition header). */
export function exportUrl(format: 'csv' | 'json', sourceId?: string): string {
  const qs = sourceId ? `?source_id=${enc(sourceId)}` : '';
  return `/api${BASE}/export.${format}${qs}`;
}

// Overview & taxonomy -------------------------------------------------------

export function useOverview(sourceId?: string) {
  return useQuery({
    queryKey: discoveryKeys.overview(sourceId),
    queryFn: () => apiClient.get<Overview>(`${BASE}/overview`, { query: { source_id: sourceId } }),
    refetchInterval: (q) => (q.state.data?.recent_scans.some(isScanActive) ? 3000 : false),
  });
}

export function useTaxonomy() {
  return useQuery({
    queryKey: discoveryKeys.taxonomy,
    queryFn: () => apiClient.get<Taxonomy>(`${BASE}/taxonomy`),
    staleTime: 10 * 60_000,
  });
}

// Sources -------------------------------------------------------------------

export function useSources() {
  return useQuery({
    queryKey: discoveryKeys.sources,
    queryFn: () => apiClient.get<Source[]>(`${BASE}/sources`),
    refetchInterval: (q) => (q.state.data?.some((s) => isScanActive(s.last_scan)) ? 3000 : false),
  });
}

export function useSource(id: string | undefined) {
  return useQuery({
    queryKey: discoveryKeys.source(id ?? ''),
    queryFn: () => apiClient.get<SourceDetail>(`${BASE}/sources/${enc(id ?? '')}`),
    enabled: !!id,
    refetchInterval: (q) => (q.state.data?.scans.some(isScanActive) ? 2500 : false),
  });
}

export function useScan(id: string | undefined) {
  return useQuery({
    queryKey: discoveryKeys.scan(id ?? ''),
    queryFn: () => apiClient.get<Scan>(`${BASE}/scans/${enc(id ?? '')}`),
    enabled: !!id,
    refetchInterval: (q) => (isScanActive(q.state.data) ? 2000 : false),
  });
}

export function useCreateSource() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: SourceIn) => apiClient.post<Source>(`${BASE}/sources`, body),
    meta: { silentError: true },
    onSuccess: () => qc.invalidateQueries({ queryKey: discoveryKeys.all }),
  });
}

export function useUpdateSource(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: SourcePatch) => apiClient.patch<Source>(`${BASE}/sources/${enc(id)}`, body),
    meta: { silentError: true },
    onSuccess: () => qc.invalidateQueries({ queryKey: discoveryKeys.all }),
  });
}

export function useDeleteSource() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => apiClient.delete<undefined>(`${BASE}/sources/${enc(id)}`),
    meta: { silentError: true },
    onSuccess: () => qc.invalidateQueries({ queryKey: discoveryKeys.all }),
  });
}

export function useTestConnection() {
  return useMutation({
    mutationFn: (body: { kind: SourceKind; connection: ConnectionIn }) =>
      apiClient.post<ConnectionCheck>(`${BASE}/sources/test-connection`, body),
    meta: { silentError: true },
  });
}

export function useTestSource(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiClient.post<ConnectionCheck>(`${BASE}/sources/${enc(id)}/test`),
    meta: { silentError: true },
    onSuccess: () => qc.invalidateQueries({ queryKey: discoveryKeys.sources }),
  });
}

/** Reads a File as base64 (without the data: prefix). */
export function readFileBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(reader.error ?? new Error('read_failed'));
    reader.onload = () => {
      const result = typeof reader.result === 'string' ? reader.result : '';
      const comma = result.indexOf(',');
      resolve(comma >= 0 ? result.slice(comma + 1) : result);
    };
    reader.readAsDataURL(file);
  });
}

export const MAX_UPLOAD_BYTES = 20 * 1024 * 1024;

export function useUploadFile(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (file: File) => {
      const content_base64 = await readFileBase64(file);
      return apiClient.post<Source>(`${BASE}/sources/${enc(id)}/upload`, { filename: file.name, content_base64 });
    },
    meta: { silentError: true },
    onSuccess: () => qc.invalidateQueries({ queryKey: discoveryKeys.sources }),
  });
}

export function useStartScan(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiClient.post<Scan>(`${BASE}/sources/${enc(id)}/scans`),
    meta: { silentError: true },
    onSuccess: () => qc.invalidateQueries({ queryKey: discoveryKeys.all }),
  });
}

// Catalog -------------------------------------------------------------------

export function useTables(sourceId: string | undefined) {
  return useQuery({
    queryKey: discoveryKeys.tables(sourceId ?? ''),
    queryFn: () => apiClient.get<TableSummary[]>(`${BASE}/sources/${enc(sourceId ?? '')}/tables`),
    enabled: !!sourceId,
  });
}

export function useTable(id: string | undefined) {
  return useQuery({
    queryKey: discoveryKeys.table(id ?? ''),
    queryFn: () => apiClient.get<TableDetail>(`${BASE}/tables/${enc(id ?? '')}`),
    enabled: !!id,
  });
}

function columnQuery(filters: ColumnFilters): QueryParams {
  return {
    source_id: filters.source_id,
    table_id: filters.table_id,
    q: filters.q,
    pdpl: filters.pdpl,
    flag: filters.flag,
    ndmo: filters.ndmo,
    status: filters.status,
    band: filters.band,
    domain: filters.domain,
    type: filters.type,
    certainty_min: filters.certainty_min,
    certainty_max: filters.certainty_max,
    needs_review: filters.needs_review,
    sort: filters.sort,
    page: filters.page ?? 1,
    page_size: filters.page_size ?? 25,
  };
}

export function useColumns(filters: ColumnFilters, enabled = true) {
  const query = columnQuery(filters);
  return useQuery({
    queryKey: discoveryKeys.columns(query),
    queryFn: () => apiClient.get<Page<ColumnSummary>>(`${BASE}/columns`, { query }),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export function useColumn(id: string | undefined) {
  return useQuery({
    queryKey: discoveryKeys.column(id ?? ''),
    queryFn: () => apiClient.get<ColumnDetail>(`${BASE}/columns/${enc(id ?? '')}`),
    enabled: !!id,
  });
}

function invalidateReview(qc: ReturnType<typeof useQueryClient>) {
  return qc.invalidateQueries({ queryKey: discoveryKeys.all });
}

export function useConfirmColumn() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, reason }: { id: string; reason?: string }) =>
      apiClient.post<ColumnDetail>(`${BASE}/columns/${enc(id)}/confirm`, { reason: reason || null }),
    meta: { silentError: true },
    onSuccess: (detail) => {
      qc.setQueryData(discoveryKeys.column(detail.id), detail);
      return invalidateReview(qc);
    },
  });
}

export function useCorrectColumn() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: CorrectIn }) =>
      apiClient.post<ColumnDetail>(`${BASE}/columns/${enc(id)}/correct`, body),
    meta: { silentError: true },
    onSuccess: (detail) => {
      qc.setQueryData(discoveryKeys.column(detail.id), detail);
      return invalidateReview(qc);
    },
  });
}

export function useBulkConfirm() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (ids: string[]) => apiClient.post<BulkConfirmOut>(`${BASE}/columns/bulk-confirm`, { ids }),
    meta: { silentError: true },
    onSuccess: () => invalidateReview(qc),
  });
}

// Review --------------------------------------------------------------------

export function useReview(params: { source_id?: string; band?: string[]; page: number; page_size: number }) {
  const query: QueryParams = { source_id: params.source_id, band: params.band, page: params.page, page_size: params.page_size };
  return useQuery({
    queryKey: discoveryKeys.review(query),
    queryFn: () => apiClient.get<Page<ColumnSummary>>(`${BASE}/review`, { query }),
    placeholderData: keepPreviousData,
  });
}

export function useReviewSummary(sourceId?: string) {
  return useQuery({
    queryKey: discoveryKeys.reviewSummary(sourceId),
    queryFn: () => apiClient.get<ReviewSummary>(`${BASE}/review/summary`, { query: { source_id: sourceId } }),
  });
}

// Domains, value & quality, report -------------------------------------------

export function useDomains(sourceId?: string) {
  return useQuery({
    queryKey: discoveryKeys.domains(sourceId),
    queryFn: () => apiClient.get<Domain[]>(`${BASE}/domains`, { query: { source_id: sourceId } }),
  });
}

export function useUpdateDomain() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: DomainPatch }) => apiClient.patch<Domain>(`${BASE}/domains/${enc(id)}`, body),
    meta: { silentError: true },
    onSuccess: () => qc.invalidateQueries({ queryKey: ['discovery', 'domains'] }),
  });
}

export function useQuality(sourceId?: string) {
  return useQuery({
    queryKey: discoveryKeys.quality(sourceId),
    queryFn: () => apiClient.get<TableQuality[]>(`${BASE}/quality`, { query: { source_id: sourceId } }),
  });
}

export function useReport(sourceId?: string) {
  return useQuery({
    queryKey: discoveryKeys.report(sourceId),
    queryFn: () => apiClient.get<CatalogReport>(`${BASE}/report`, { query: { source_id: sourceId } }),
  });
}

// AI layer & model evaluation ---------------------------------------------------

export function useAiStatus() {
  return useQuery({
    queryKey: discoveryKeys.aiStatus,
    queryFn: () => apiClient.get<AiStatus>(`${BASE}/ai/status`),
    staleTime: 30_000,
  });
}

export function useUpdateAiSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: AiSettings) => apiClient.put<AiStatus>(`${BASE}/ai/settings`, body),
    onSuccess: (data) => qc.setQueryData(discoveryKeys.aiStatus, data),
  });
}

export function useEvaluation() {
  return useQuery({
    queryKey: discoveryKeys.evaluation,
    queryFn: () => apiClient.get<Evaluation>(`${BASE}/evaluation`),
    staleTime: 10 * 60_000,
  });
}

// Data map & connection view ------------------------------------------------------

export function useDataMap(sourceId?: string) {
  return useQuery({
    queryKey: discoveryKeys.map(sourceId),
    queryFn: () => apiClient.get<DataMap>(`${BASE}/map`, { query: { source_id: sourceId } }),
    staleTime: 60_000,
  });
}

export function useJoinPath(fromTableId?: string, toTableId?: string) {
  return useQuery({
    queryKey: discoveryKeys.mapPath(fromTableId ?? '', toTableId ?? ''),
    queryFn: () =>
      apiClient.get<JoinPath>(`${BASE}/map/path`, { query: { from_table_id: fromTableId, to_table_id: toTableId } }),
    enabled: !!fromTableId && !!toTableId && fromTableId !== toTableId,
    staleTime: 60_000,
  });
}

export function useLinkability(columnId?: string, sourceId?: string) {
  return useQuery({
    queryKey: discoveryKeys.mapLinkability(columnId ?? '', sourceId),
    queryFn: () => apiClient.get<Linkability>(`${BASE}/map/linkability`, { query: { column_id: columnId, source_id: sourceId } }),
    enabled: !!columnId,
    staleTime: 60_000,
  });
}

export function useConnectionFacts(sourceId: string | undefined) {
  return useQuery({
    queryKey: discoveryKeys.connection(sourceId ?? ''),
    queryFn: () => apiClient.get<ConnectionFacts>(`${BASE}/sources/${enc(sourceId ?? '')}/connection`),
    enabled: !!sourceId,
  });
}

export function useDraftDomains() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { source_id: string; domain_ids?: string[] }) =>
      apiClient.post<{ job_id: string; kind: string }>(`${BASE}/domains/draft`, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['discovery', 'domains'] }),
  });
}
