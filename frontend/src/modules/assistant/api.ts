import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError, apiClient } from '@/app/apiClient';
import type { L10n } from '@/app/api/types';

/* Types mirror backend/app/modules/assistant/schemas.py (docs/modules/assistant.md). */

export type Engine = 'ai' | 'fallback';
export type CitationKind =
  | 'source'
  | 'table'
  | 'column'
  | 'join_path'
  | 'linkability'
  | 'domain'
  | 'review_queue'
  | 'value'
  | 'activity'
  | 'assessment'
  | 'help'
  | 'map'
  | 'connection'
  | 'actions';

export interface Citation {
  kind: CitationKind;
  id: string;
  label: string;
  link: string | null;
  module: string;
}

export interface Step {
  tool: string;
  step: string;
  status: 'running' | 'done' | 'error' | string;
  ms?: number | null;
}

export interface Message {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  created_at: string;
  engine: Engine | null;
  model: string | null;
  fallback_reason: string | null;
  citations: Citation[];
  steps: Step[];
  flags: string[];
  latency_ms: number | null;
  rating: 'up' | 'down' | null;
}

export interface Conversation {
  id: string;
  title: string;
  locale: string;
  created_at: string;
  last_message_at: string;
  message_count: number;
  expires_at: string;
}

export interface ConversationDetail extends Conversation {
  messages: Message[];
}

export interface Availability {
  available: boolean;
  reason: 'module_off' | 'no_permission' | 'explore_missing' | null;
}

export interface Meta {
  engine: Engine;
  ai_reason: string | null;
  model: string;
  prompt_version: string;
  discovery: Availability;
  risk: Availability;
  retention_days: number;
  max_steps: number;
  time_budget_s: number;
  can_manage: boolean;
}

export interface PageContext {
  kind: 'map' | 'table' | 'column' | 'source' | 'activity' | 'assessment' | 'other';
  id?: string | null;
  path?: string | null;
}

export interface Suggestions {
  context: string;
  questions: string[];
}

export interface HelpTopic {
  key: string;
  title: L10n;
  body: L10n;
}

export interface EvaluationOut {
  available: boolean;
  results: Record<string, unknown> | null;
}

export interface AssistantSettings {
  /** null = the platform's samples retention period. */
  retention_days: number | null;
  effective_retention_days: number;
  max_steps: number;
  time_budget_s: number;
}

export interface FeedbackSummary {
  total: number;
  up: number;
  down: number;
  by_engine: { engine: string | null; model: string | null; up: number; down: number }[];
}

const BASE = '/m/assistant';

export const assistantKeys = {
  all: ['assistant'] as const,
  meta: ['assistant', 'meta'] as const,
  conversations: ['assistant', 'conversations'] as const,
  conversation: (id: string) => ['assistant', 'conversation', id] as const,
  suggestions: (kind: string, id: string, locale: string) => ['assistant', 'suggestions', kind, id, locale] as const,
  help: ['assistant', 'help'] as const,
  evaluation: ['assistant', 'evaluation'] as const,
  settings: ['assistant', 'settings'] as const,
  feedbackSummary: ['assistant', 'feedback-summary'] as const,
};

export function useAssistantMeta(enabled = true) {
  return useQuery({
    queryKey: assistantKeys.meta,
    queryFn: () => apiClient.get<Meta>(`${BASE}/meta`),
    enabled,
    staleTime: 30_000,
    meta: { silentError: true },
  });
}

export function useConversations(enabled = true) {
  return useQuery({
    queryKey: assistantKeys.conversations,
    queryFn: () => apiClient.get<Conversation[]>(`${BASE}/conversations`),
    enabled,
  });
}

export function useConversation(id: string | null) {
  return useQuery({
    queryKey: assistantKeys.conversation(id ?? ''),
    queryFn: () => apiClient.get<ConversationDetail>(`${BASE}/conversations/${id}`),
    enabled: !!id,
    meta: { silentError: true },
  });
}

export function useSuggestions(page: PageContext | null, locale: string, enabled = true) {
  const kind = page?.kind ?? '';
  const id = page?.id ?? '';
  return useQuery({
    queryKey: assistantKeys.suggestions(kind, id, locale),
    queryFn: () =>
      apiClient.get<Suggestions>(`${BASE}/suggestions`, { query: { kind: kind || undefined, id: id || undefined, locale } }),
    enabled,
    staleTime: 60_000,
    meta: { silentError: true },
  });
}

export function useHelpTopics() {
  return useQuery({ queryKey: assistantKeys.help, queryFn: () => apiClient.get<HelpTopic[]>(`${BASE}/help`), staleTime: 300_000 });
}

export function useEvaluation() {
  return useQuery({
    queryKey: assistantKeys.evaluation,
    queryFn: () => apiClient.get<EvaluationOut>(`${BASE}/evaluation`),
    staleTime: 300_000,
    meta: { silentError: true },
  });
}

export function useAssistantSettings(enabled = true) {
  return useQuery({ queryKey: assistantKeys.settings, queryFn: () => apiClient.get<AssistantSettings>(`${BASE}/settings`), enabled });
}

export function useUpdateAssistantSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Pick<AssistantSettings, 'retention_days' | 'max_steps' | 'time_budget_s'>) =>
      apiClient.put<AssistantSettings>(`${BASE}/settings`, body),
    onSuccess: (data) => {
      qc.setQueryData(assistantKeys.settings, data);
      void qc.invalidateQueries({ queryKey: assistantKeys.meta });
      void qc.invalidateQueries({ queryKey: assistantKeys.conversations });
    },
  });
}

export function useFeedbackSummary(enabled = true) {
  return useQuery({ queryKey: assistantKeys.feedbackSummary, queryFn: () => apiClient.get<FeedbackSummary>(`${BASE}/feedback/summary`), enabled });
}

export function useFeedback() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ messageId, rating }: { messageId: string; rating: 'up' | 'down' }) =>
      apiClient.post<Message>(`${BASE}/messages/${messageId}/feedback`, { rating }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['assistant', 'conversation'] });
    },
  });
}

export function useDeleteConversation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => apiClient.delete<unknown>(`${BASE}/conversations/${id}`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: assistantKeys.all }),
  });
}

export function useDeleteHistory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiClient.delete<{ deleted: number }>(`${BASE}/conversations`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: assistantKeys.all }),
  });
}

/* ------------------------------------------------------------------ streaming */

export type StreamEvent =
  | { event: 'meta'; data: { conversation_id: string; user_message_id: string; question: string; masked: string[]; lang: 'ar' | 'en'; new_conversation: boolean } }
  | { event: 'step'; data: { index: number; tool: string; step: string; status: string } }
  | { event: 'delta'; data: { text: string } }
  | { event: 'reset'; data: Record<string, never> }
  | { event: 'fallback'; data: { reason: string } }
  | { event: 'done'; data: { message: Message } }
  | { event: 'error'; data: { code: string } };

export interface ChatRequest {
  message: string;
  conversation_id?: string | null;
  locale: 'ar' | 'en';
  page?: PageContext | null;
  mode?: 'auto' | 'fallback';
}

function parseBlock(block: string): StreamEvent | null {
  let event = '';
  const data: string[] = [];
  for (const line of block.split('\n')) {
    if (line.startsWith('event:')) event = line.slice(6).trim();
    else if (line.startsWith('data:')) data.push(line.slice(5).trimStart());
  }
  if (!event || data.length === 0) return null;
  try {
    return { event, data: JSON.parse(data.join('\n')) } as StreamEvent;
  } catch {
    return null;
  }
}

/**
 * POST /chat and read the Server-Sent Events as they arrive. Same cookie and CSRF header as
 * `apiClient`. Abort the signal to stop: the server closes the model stream.
 */
export async function streamChat(body: ChatRequest, onEvent: (event: StreamEvent) => void, signal: AbortSignal): Promise<void> {
  const response = await fetch(`/api${BASE}/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream', 'X-Requested-With': 'mizan' },
    body: JSON.stringify(body),
    credentials: 'include',
    signal,
  });
  if (!response.ok || !response.body) {
    let code = 'request_failed';
    try {
      const envelope = (await response.json()) as { error?: { code?: string } };
      code = envelope.error?.code ?? code;
    } catch {
      /* not an envelope */
    }
    // A 401 is handled by the next regular query (session-expired redirect).
    throw new ApiError({ status: response.status, code });
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n');
    let split = buffer.indexOf('\n\n');
    while (split >= 0) {
      const parsed = parseBlock(buffer.slice(0, split));
      buffer = buffer.slice(split + 2);
      if (parsed) onEvent(parsed);
      split = buffer.indexOf('\n\n');
    }
  }
  const tail = parseBlock(buffer);
  if (tail) onEvent(tail);
}
