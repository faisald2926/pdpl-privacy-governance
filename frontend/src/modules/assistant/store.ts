import { useSyncExternalStore } from 'react';
import { isApiError } from '@/app/apiClient';
import { queryClient } from '@/app/queryClient';
import { assistantKeys, streamChat, type ConversationDetail, type Message, type PageContext, type Step } from './api';

/**
 * One active conversation shared by the drawer (every page) and the full assistant page, so a
 * question asked in one place is there in the other. Kept in memory only; the server keeps the
 * history (masked) for the retention period.
 */

export interface LiveTurn {
  question: string;
  masked: string[];
  steps: Step[];
  text: string;
  fallbackReason: string | null;
  error: string | null;
  stopped: boolean;
  streaming: boolean;
}

export interface ChatState {
  open: boolean;
  conversationId: string | null;
  messages: Message[];
  live: LiveTurn | null;
  /** A question to put in the input when the drawer opens (from a suggestion elsewhere). */
  draft: string;
}

let state: ChatState = { open: false, conversationId: null, messages: [], live: null, draft: '' };
const listeners = new Set<() => void>();
let controller: AbortController | null = null;

function set(next: Partial<ChatState>): void {
  state = { ...state, ...next };
  for (const listener of listeners) listener();
}

function setLive(update: Partial<LiveTurn>): void {
  if (!state.live) return;
  set({ live: { ...state.live, ...update } });
}

/** The current state, outside React (tests and debugging). */
export function chatSnapshot(): ChatState {
  return state;
}

export function useChatState(): ChatState {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => state,
    () => state,
  );
}

export const chat = {
  openDrawer(draft?: string) {
    set({ open: true, draft: draft ?? state.draft });
  },
  setOpen(open: boolean) {
    set({ open });
  },
  setDraft(draft: string) {
    set({ draft });
  },
  newConversation() {
    controller?.abort();
    set({ conversationId: null, messages: [], live: null, draft: '' });
  },
  load(detail: ConversationDetail) {
    if (state.live?.streaming) return;
    set({ conversationId: detail.id, messages: detail.messages, live: null });
  },
  forget(conversationId: string) {
    if (state.conversationId === conversationId) set({ conversationId: null, messages: [], live: null });
  },
  rated(message: Message) {
    set({ messages: state.messages.map((m) => (m.id === message.id ? { ...m, rating: message.rating } : m)) });
  },
  stop() {
    controller?.abort();
  },
  async send(question: string, options: { locale: 'ar' | 'en'; page: PageContext | null; mode?: 'auto' | 'fallback' }) {
    const text = question.trim();
    if (!text || state.live?.streaming) return;
    controller = new AbortController();
    const signal = controller.signal;
    set({
      draft: '',
      live: { question: text, masked: [], steps: [], text: '', fallbackReason: null, error: null, stopped: false, streaming: true },
    });
    try {
      await streamChat(
        { message: text, conversation_id: state.conversationId, locale: options.locale, page: options.page, mode: options.mode ?? 'auto' },
        (event) => {
          switch (event.event) {
            case 'meta': {
              const user: Message = {
                id: event.data.user_message_id,
                role: 'user',
                content: event.data.question,
                created_at: new Date().toISOString(),
                engine: null,
                model: null,
                fallback_reason: null,
                citations: [],
                steps: [],
                flags: event.data.masked.map((k) => `masked:${k}`),
                latency_ms: null,
                rating: null,
              };
              set({ conversationId: event.data.conversation_id, messages: [...state.messages, user] });
              setLive({ question: event.data.question, masked: event.data.masked });
              break;
            }
            case 'step': {
              const steps = [...(state.live?.steps ?? [])];
              steps[event.data.index] = { tool: event.data.tool, step: event.data.step, status: event.data.status };
              setLive({ steps });
              break;
            }
            case 'delta':
              setLive({ text: (state.live?.text ?? '') + event.data.text });
              break;
            case 'reset':
              setLive({ text: '' });
              break;
            case 'fallback':
              setLive({ text: '', fallbackReason: event.data.reason });
              break;
            case 'done':
              set({ messages: [...state.messages, event.data.message], live: null });
              break;
            case 'error':
              setLive({ error: event.data.code, streaming: false });
              break;
          }
        },
        signal,
      );
      if (state.live?.streaming) setLive({ streaming: false });
    } catch (error) {
      if (error instanceof DOMException && error.name === 'AbortError') {
        setLive({ stopped: true, streaming: false });
      } else {
        setLive({ error: isApiError(error) ? error.code : 'network_error', streaming: false });
      }
    } finally {
      controller = null;
      void queryClient.invalidateQueries({ queryKey: assistantKeys.conversations });
      void queryClient.invalidateQueries({ queryKey: ['assistant', 'conversation'] });
    }
  },
};
