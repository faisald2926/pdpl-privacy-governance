import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiClient } from '@/app/apiClient';
import type { L10n } from '@/app/api/types';

/* Notes API (docs/api-platform.md, "Notes"). Query keys live under ['notes', ...]; every change
 * invalidates the whole tree, so threads, lists, badges and the page stay in step. */

export type NoteKind = 'note' | 'ai_note';
export type NoteBasis = 'ai_suggested' | 'confirmed';

export interface NotePerson {
  id: string | null;
  name: string | null;
}

export interface NoteTarget {
  ref: string;
  module: string;
  kind: string;
  id: string;
  label: L10n | null;
  href: string | null;
  state: 'active' | 'read_only';
  /** i18n key such as "notes.target.module_disabled" when read-only. */
  reason: string | null;
  /** The viewer may not see the object: the body is withheld. */
  restricted: boolean;
}

export interface Note {
  id: string;
  ref: string;
  target: NoteTarget;
  kind: NoteKind;
  body: string;
  basis: NoteBasis | null;
  generator: 'model' | 'template' | null;
  model: string | null;
  fallback_reason: string | null;
  author: NotePerson | null;
  created_at: string;
  edited_at: string | null;
  confirmed_at: string | null;
  confirmed_by: NotePerson | null;
  pinned: boolean;
  rights: { edit: boolean; delete: boolean; confirm: boolean; pin: boolean };
}

export interface NoteThread {
  ref: string;
  target: NoteTarget;
  can_write: boolean;
  can_draft: boolean;
  notes: Note[];
}

export interface NoteCounts {
  total: number;
  unconfirmed: number;
  pinned: number;
}

export interface NotesSummary {
  total: number;
  unconfirmed: number;
  pinned: number;
  mine: number;
  by_module: { module: string; count: number }[];
}

export interface NoteTargetKind {
  module: string;
  kind: string;
  state: 'active' | 'read_only';
  reason: string | null;
  can_read: boolean;
  can_write: boolean;
  can_draft: boolean;
}

export interface NoteRevision {
  at: string;
  actor: NotePerson | null;
  action: string;
  body: string | null;
  basis: string | null;
}

export interface DraftResponse {
  note: Note;
  draft: {
    generator: 'model' | 'template';
    model: string | null;
    fallback_reason: string | null;
    guard: { checked: number; dropped: Record<string, number> };
    latency_ms: number;
  };
}

export interface NotesPage {
  items: Note[];
  total: number;
  page: number;
  page_size: number;
}

export interface NotesFilters {
  ref?: string;
  module?: string;
  target_kind?: string;
  author?: 'me';
  kind?: NoteKind;
  unconfirmed?: boolean;
  pinned?: boolean;
  q?: string;
  page?: number;
  page_size?: number;
}

export const notesKeys = {
  all: ['notes'] as const,
  thread: (ref: string) => ['notes', 'thread', ref] as const,
  list: (filters: NotesFilters) => ['notes', 'list', filters] as const,
  count: (ref: string) => ['notes', 'count', ref] as const,
  summary: ['notes', 'summary'] as const,
  targets: ['notes', 'targets'] as const,
  history: (id: string) => ['notes', 'history', id] as const,
};

/** `<module>:<kind>:<id>`, the reference every notes component takes. */
export function noteRef(module: string, kind: string, id: string): string {
  return `${module}:${kind}:${id}`;
}

export function parseNoteRef(ref: string): { module: string; kind: string; id: string } | null {
  const first = ref.indexOf(':');
  const second = ref.indexOf(':', first + 1);
  if (first <= 0 || second <= first + 1) return null;
  return { module: ref.slice(0, first), kind: ref.slice(first + 1, second), id: ref.slice(second + 1) };
}

// ------------------------------------------------------------------ queries

export function useNoteThread(ref: string, enabled = true) {
  return useQuery({
    queryKey: notesKeys.thread(ref),
    queryFn: () => apiClient.get<NoteThread>('/notes/thread', { query: { ref } }),
    enabled: enabled && !!ref,
    meta: { silentError: true },
  });
}

export function useNotesList(filters: NotesFilters) {
  return useQuery({
    queryKey: notesKeys.list(filters),
    queryFn: () => apiClient.get<NotesPage>('/notes', { query: { ...filters } }),
    placeholderData: (previous) => previous,
    meta: { silentError: true },
  });
}

export function useNotesSummary() {
  return useQuery({
    queryKey: notesKeys.summary,
    queryFn: () => apiClient.get<NotesSummary>('/notes/summary'),
    meta: { silentError: true },
  });
}

export function useNoteTargets() {
  return useQuery({
    queryKey: notesKeys.targets,
    queryFn: () => apiClient.get<NoteTargetKind[]>('/notes/targets'),
    staleTime: 60_000,
    meta: { silentError: true },
  });
}

export function useNoteHistory(id: string, enabled: boolean) {
  return useQuery({
    queryKey: notesKeys.history(id),
    queryFn: () => apiClient.get<NoteRevision[]>(`/notes/${id}/history`),
    enabled,
  });
}

// Badge counts: every badge on screen asks for its ref; one POST answers them all.
const MAX_BATCH = 500;
let queue = new Map<string, { resolve: (c: NoteCounts | null) => void; reject: (e: unknown) => void }[]>();
let timer: ReturnType<typeof setTimeout> | null = null;

async function flushCounts(): Promise<void> {
  const batch = queue;
  queue = new Map();
  timer = null;
  const refs = [...batch.keys()];
  for (let i = 0; i < refs.length; i += MAX_BATCH) {
    const chunk = refs.slice(i, i + MAX_BATCH);
    try {
      const { counts } = await apiClient.post<{ counts: Record<string, NoteCounts> }>('/notes/counts', { refs: chunk });
      for (const ref of chunk) for (const waiter of batch.get(ref) ?? []) waiter.resolve(counts[ref] ?? null);
    } catch (error) {
      for (const ref of chunk) for (const waiter of batch.get(ref) ?? []) waiter.reject(error);
    }
  }
}

function loadCount(ref: string): Promise<NoteCounts | null> {
  return new Promise((resolve, reject) => {
    const waiters = queue.get(ref) ?? [];
    waiters.push({ resolve, reject });
    queue.set(ref, waiters);
    if (timer === null) timer = setTimeout(() => void flushCounts(), 16);
  });
}

/** Live-note counts for one object (batched with every other badge on the page). null = no access. */
export function useNoteCount(ref: string, enabled = true) {
  return useQuery({
    queryKey: notesKeys.count(ref),
    queryFn: () => loadCount(ref),
    enabled: enabled && !!ref,
    staleTime: 60_000,
    meta: { silentError: true },
  });
}

// ------------------------------------------------------------------ changes

function useNotesMutation<V, R>(fn: (vars: V) => Promise<R>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () => qc.invalidateQueries({ queryKey: notesKeys.all }),
  });
}

export function useCreateNote() {
  return useNotesMutation((v: { ref: string; body: string; pinned?: boolean }) => apiClient.post<Note>('/notes', v));
}

export function useEditNote() {
  return useNotesMutation((v: { id: string; body: string }) => apiClient.patch<Note>(`/notes/${v.id}`, { body: v.body }));
}

export function useConfirmNote() {
  return useNotesMutation((v: { id: string; body?: string }) => apiClient.post<Note>(`/notes/${v.id}/confirm`, { body: v.body ?? null }));
}

export function usePinNote() {
  return useNotesMutation((v: { id: string; pinned: boolean }) => apiClient.post<Note>(`/notes/${v.id}/pin`, { pinned: v.pinned }));
}

export function useDeleteNote() {
  return useNotesMutation((v: { id: string }) => apiClient.delete<unknown>(`/notes/${v.id}`));
}

export function useDraftNote() {
  return useNotesMutation((v: { ref: string }) => apiClient.post<DraftResponse>('/notes/draft', v));
}

export function useBulkDraft() {
  return useMutation({
    mutationFn: (v: { ref: string }) => apiClient.post<{ job_id: string }>('/notes/draft-bulk', v),
  });
}

export interface JobState {
  id: string;
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'retrying';
  progress: number | null;
  result: Record<string, unknown> | null;
  error: string | null;
}

/** Polls a background job until it finishes. */
export function useJob(id: string | null) {
  return useQuery({
    queryKey: ['jobs', id],
    queryFn: () => apiClient.get<JobState>(`/jobs/${id}`),
    enabled: !!id,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === 'succeeded' || status === 'failed' ? false : 1500;
    },
    meta: { silentError: true },
  });
}
