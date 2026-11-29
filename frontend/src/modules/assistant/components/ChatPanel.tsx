import { useEffect, useRef, useState, type KeyboardEvent } from 'react';
import { Link } from 'react-router-dom';
import { CircleStop, Lightbulb, Maximize2, MessageSquareText, SendHorizontal, SquarePen, ThumbsDown, ThumbsUp, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Banner, Button, CopyButton, IconButton, Textarea, Tooltip, cn } from '@/components/ui';
import { useFeedback, useSuggestions, type Message, type Meta, type PageContext } from '../api';
import { chat, useChatState, type LiveTurn } from '../store';
import { CitationChips, EngineBadge, StepList } from './parts';
import { Markdown } from './Markdown';

type Variant = 'drawer' | 'page';

function maskedKinds(flags: string[]): string[] {
  return flags.filter((f) => f.startsWith('masked:')).map((f) => f.slice(7));
}

function UserBubble({ message }: { message: Message }) {
  const { t } = useTranslation('assistant');
  const kinds = maskedKinds(message.flags);
  return (
    <div className="flex flex-col items-end gap-1">
      <div dir="auto" className="max-w-[85%] whitespace-pre-wrap rounded-lg rounded-se-sm bg-primary-soft px-3.5 py-2 text-base text-fg">
        {message.content}
      </div>
      {kinds.length > 0 && (
        <span className="text-xs text-fg-subtle">
          {t('message.masked', { kinds: kinds.map((k) => t(`masked.${k}`, { defaultValue: k })).join(t('list_separator')) })}
        </span>
      )}
    </div>
  );
}

function AssistantAnswer({ message, onNavigate }: { message: Message; onNavigate?: () => void }) {
  const { t } = useTranslation('assistant');
  const feedback = useFeedback();
  const [rating, setRating] = useState(message.rating);
  const stopped = message.flags.includes('stopped');

  const rate = (value: 'up' | 'down') => {
    setRating(value);
    feedback.mutate(
      { messageId: message.id, rating: value },
      { onSuccess: (saved) => chat.rated(saved), onError: () => setRating(message.rating) },
    );
  };

  return (
    <article
      className={cn(
        'flex flex-col gap-3 rounded-lg border bg-surface px-4 py-3',
        message.engine === 'ai' ? 'border-dashed border-ai-line' : 'border-line',
      )}
      aria-label={t('message.answer')}
    >
      <div className="flex flex-wrap items-center gap-2">
        <EngineBadge engine={message.engine} model={message.model} reason={message.fallback_reason} />
        {stopped && <span className="text-xs text-fg-subtle">{t('message.stopped')}</span>}
      </div>
      <Markdown text={message.content || t('message.empty')} />
      {message.flags.includes('ungrounded') && (
        <p className="flex items-start gap-1.5 text-xs text-warning-strong">
          <Lightbulb aria-hidden className="mt-px size-3.5 shrink-0" />
          {t('message.ungrounded')}
        </p>
      )}
      {message.flags.includes('grounding_dropped') && (
        <p className="flex items-start gap-1.5 text-xs text-fg-subtle">
          <Lightbulb aria-hidden className="mt-px size-3.5 shrink-0" />
          {t('message.grounding')}
        </p>
      )}
      {message.citations.length > 0 ? (
        <CitationChips citations={message.citations} onNavigate={onNavigate} />
      ) : (
        <p className="text-xs text-fg-subtle">{t('message.no_sources')}</p>
      )}
      <div className="-mb-1 flex items-center justify-between gap-2 border-t border-line pt-2">
        <span className="truncate text-xs text-fg-subtle">
          {message.steps.length > 0 &&
            t('message.looked_up', {
              steps: message.steps.map((s) => t(`steps_done.${s.step}`, { defaultValue: s.tool })).join(t('list_separator')),
            })}
        </span>
        <div className="flex shrink-0 items-center gap-0.5">
          <CopyButton value={message.content} />
          <IconButton
            size="sm"
            variant="ghost"
            label={t('message.helpful')}
            aria-pressed={rating === 'up'}
            className={cn(rating === 'up' && 'text-success')}
            icon={<ThumbsUp aria-hidden />}
            onClick={() => rate('up')}
          />
          <IconButton
            size="sm"
            variant="ghost"
            label={t('message.not_helpful')}
            aria-pressed={rating === 'down'}
            className={cn(rating === 'down' && 'text-danger')}
            icon={<ThumbsDown aria-hidden />}
            onClick={() => rate('down')}
          />
        </div>
      </div>
    </article>
  );
}

function LiveAnswer({ live }: { live: LiveTurn }) {
  const { t } = useTranslation('assistant');
  return (
    <article className="flex flex-col gap-3 rounded-lg border border-dashed border-line bg-surface px-4 py-3" aria-busy={live.streaming}>
      {live.fallbackReason && (
        <div className="flex flex-wrap items-center gap-2">
          <EngineBadge engine="fallback" model={null} reason={live.fallbackReason} />
        </div>
      )}
      <StepList steps={live.steps} writing={live.streaming && !live.error} />
      {live.text && <Markdown text={live.text} />}
      {live.stopped && <p className="text-xs text-fg-subtle">{t('message.stopped')}</p>}
      {live.error && (
        <p className="text-sm text-danger-strong" role="alert">
          {t('message.error')}
        </p>
      )}
    </article>
  );
}

function Suggestions({ page, locale, onPick }: { page: PageContext | null; locale: string; onPick: (q: string) => void }) {
  const { t } = useTranslation('assistant');
  const suggestions = useSuggestions(page, locale);
  const questions = suggestions.data?.questions ?? [];
  if (questions.length === 0) return null;
  return (
    <section className="flex flex-col gap-2">
      <h3 className="text-sm font-semibold text-fg">
        {suggestions.data?.context ? (
          <>
            {t('suggestions.about')} <bdi dir="auto">{suggestions.data.context}</bdi>
          </>
        ) : (
          t('suggestions.title')
        )}
      </h3>
      <ul className="flex flex-col gap-1.5">
        {questions.map((q) => (
          <li key={q}>
            <button
              type="button"
              dir="auto"
              onClick={() => onPick(q)}
              className="w-full rounded-md border border-line bg-surface px-3 py-2 text-start text-sm text-fg transition-colors hover:border-primary-line hover:bg-primary-soft"
            >
              {q}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Availability({ meta }: { meta: Meta | undefined }) {
  const { t } = useTranslation('assistant');
  if (!meta) return null;
  const missing = (['discovery', 'risk'] as const).filter((m) => !meta[m].available);
  if (meta.engine === 'ai' && missing.length === 0) return null;
  return (
    <Banner tone="degraded" title={meta.engine === 'ai' ? t('unavailable.title_partial') : t('unavailable.title_no_ai')}>
      {meta.engine !== 'ai' && <p>{t('unavailable.no_ai', { reason: t(`reasons.${meta.ai_reason ?? 'unknown'}`, { defaultValue: t('reasons.unknown') }) })}</p>}
      {missing.map((m) => (
        <p key={m} className="mt-1">
          {t(`unavailable.${m}`, { reason: t(`unavailable_reasons.${meta[m].reason ?? 'module_off'}`) })}
        </p>
      ))}
    </Banner>
  );
}

export interface ChatPanelProps {
  variant: Variant;
  meta: Meta | undefined;
  page: PageContext | null;
  onClose?: () => void;
  /** Called when a citation chip navigates away (the drawer closes). */
  onNavigate?: () => void;
}

export function ChatPanel({ variant, meta, page, onClose, onNavigate }: ChatPanelProps) {
  const { t, i18n } = useTranslation('assistant');
  const state = useChatState();
  const locale = i18n.language === 'en' ? 'en' : 'ar';
  const scroller = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const streaming = !!state.live?.streaming;
  const empty = state.messages.length === 0 && !state.live;

  useEffect(() => {
    const el = scroller.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [state.messages.length, state.live?.text, state.live?.steps.length]);

  useEffect(() => {
    if (state.draft) input.current?.focus();
  }, [state.draft]);

  const send = (text?: string) => {
    const question = (text ?? state.draft).trim();
    if (!question) return;
    void chat.send(question, { locale, page });
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      send();
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className={cn('flex items-center gap-2 border-b border-line px-4 py-3', variant === 'page' && 'rounded-t-lg')}>
        <span className="grid size-8 shrink-0 place-items-center rounded-md border border-ai-line bg-ai-soft text-ai">
          <MessageSquareText aria-hidden className="size-4" />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-md font-semibold text-fg">{t('panel.title')}</h2>
          <p className="truncate text-xs text-fg-muted">
            {meta?.engine === 'ai' ? (
              <>
                {t('panel.engine_ai')} <bdi dir="ltr">{meta.model}</bdi>
              </>
            ) : meta ? (
              t('panel.engine_fallback')
            ) : (
              t('panel.subtitle')
            )}
          </p>
        </div>
        <IconButton size="sm" variant="ghost" label={t('panel.new')} icon={<SquarePen aria-hidden />} onClick={() => chat.newConversation()} disabled={streaming} />
        {variant === 'drawer' && (
          <Tooltip content={t('panel.open_page')}>
            <Link
              to={state.conversationId ? `/m/assistant?c=${state.conversationId}` : '/m/assistant'}
              onClick={onNavigate}
              aria-label={t('panel.open_page')}
              className="grid size-8 place-items-center rounded-md text-fg-muted transition-colors hover:bg-surface-3 hover:text-fg"
            >
              <Maximize2 aria-hidden className="size-4" />
            </Link>
          </Tooltip>
        )}
        {onClose && <IconButton size="sm" variant="ghost" label={t('panel.close')} icon={<X aria-hidden />} onClick={onClose} />}
      </header>

      <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
        <div className="flex flex-col gap-4">
          {/* On the full page the module's own status banner already says this. */}
          {variant === 'drawer' && <Availability meta={meta} />}
          {empty && (
            <div className="flex flex-col gap-4">
              <div className="rounded-lg border border-line bg-surface-2 px-4 py-3">
                <p className="font-semibold text-fg">{t('empty.title')}</p>
                <p className="mt-1 text-sm text-fg-muted">{t('empty.body')}</p>
              </div>
              <Suggestions page={page} locale={locale} onPick={(q) => send(q)} />
            </div>
          )}
          {state.messages.map((message) =>
            message.role === 'user' ? (
              <UserBubble key={message.id} message={message} />
            ) : (
              <AssistantAnswer key={message.id} message={message} onNavigate={onNavigate} />
            ),
          )}
          {state.live && !state.messages.some((m) => m.role === 'user' && m.content === state.live?.question) && (
            <UserBubble
              message={{
                id: 'pending',
                role: 'user',
                content: state.live.question,
                created_at: '',
                engine: null,
                model: null,
                fallback_reason: null,
                citations: [],
                steps: [],
                flags: [],
                latency_ms: null,
                rating: null,
              }}
            />
          )}
          {state.live && <LiveAnswer live={state.live} />}
        </div>
      </div>

      <footer className="border-t border-line px-4 py-3">
        <div className="flex items-end gap-2">
          <label htmlFor={`assistant-input-${variant}`} className="sr-only">
            {t('composer.label')}
          </label>
          <Textarea
            id={`assistant-input-${variant}`}
            ref={input}
            rows={2}
            dir="auto"
            maxLength={2000}
            value={state.draft}
            onChange={(e) => chat.setDraft(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder={t('composer.placeholder')}
            className="max-h-40 min-h-[2.75rem] flex-1 resize-none"
          />
          {streaming ? (
            <Button variant="secondary" icon={<CircleStop aria-hidden />} onClick={() => chat.stop()}>
              {t('composer.stop')}
            </Button>
          ) : (
            <Button icon={<SendHorizontal aria-hidden className="flip-rtl" />} onClick={() => send()} disabled={!state.draft.trim()}>
              {t('composer.send')}
            </Button>
          )}
        </div>
        <p className="mt-2 text-xs text-fg-subtle">{t('composer.hint')}</p>
      </footer>
    </div>
  );
}
