import { useId, useState, type FormEvent } from 'react';
import { Lock, MessageSquarePlus, MessageSquareText, Plus } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { isApiError } from '@/app/apiClient';
import { useFormat } from '@/app/i18n/format';
import { Banner, Button, Card, CardBody, CardHeader, Checkbox, EmptyState, Skeleton, Textarea, cn, toast } from '@/components/ui';
import { useCreateNote, useNoteThread, type Note } from './api';
import { AiNoteButton } from './AiNoteButton';
import { useNoteLabels } from './labels';
import { NoteCard } from './NoteCard';

const MAX_BODY = 8000;

function Section({ title, notes }: { title: string; notes: Note[] }) {
  const id = useId();
  if (!notes.length) return null;
  return (
    <section aria-labelledby={id} className="flex flex-col gap-2.5">
      <h4 id={id} className="text-xs font-medium text-fg-subtle">
        {title}
      </h4>
      {notes.map((note) => (
        <NoteCard key={note.id} note={note} />
      ))}
    </section>
  );
}

function Composer({ objectRef }: { objectRef: string }) {
  const { t } = useTranslation('notes');
  const f = useFormat();
  const create = useCreateNote();
  const [body, setBody] = useState('');
  const [pinned, setPinned] = useState(false);
  const inputId = useId();
  const helpId = useId();
  const tooLong = body.length > MAX_BODY;

  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    if (!body.trim() || tooLong) return;
    create.mutate(
      { ref: objectRef, body, pinned },
      {
        onSuccess: () => {
          setBody('');
          setPinned(false);
          toast.success(t('composer.added'));
        },
      },
    );
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-2">
      <label htmlFor={inputId} className="sr-only">
        {t('composer.label')}
      </label>
      <Textarea
        id={inputId}
        aria-describedby={helpId}
        value={body}
        onChange={(e) => setBody(e.target.value)}
        placeholder={t('composer.placeholder')}
        rows={3}
        dir="auto"
        invalid={tooLong}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) submit();
        }}
      />
      <p id={helpId} className={cn('text-xs', tooLong ? 'text-danger-strong' : 'text-fg-subtle')}>
        {tooLong ? t('composer.too_long', { max: f.number(MAX_BODY) }) : t('composer.help')}
      </p>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Checkbox checked={pinned} onCheckedChange={(v) => setPinned(v === true)} label={t('composer.pin')} />
        <Button type="submit" size="sm" icon={<Plus aria-hidden className="size-4" />} loading={create.isPending} disabled={!body.trim() || tooLong}>
          {t('composer.submit')}
        </Button>
      </div>
    </form>
  );
}

export interface NotesPanelProps {
  /** `<module>:<kind>:<id>`, e.g. "discovery:table:6f1c…". */
  objectRef: string;
  /** Heading override (default "Notes"). */
  title?: string;
  /** Render without the card frame (inside a drawer or another card). */
  bare?: boolean;
  className?: string;
}

/**
 * The notes thread of one object: add, edit and pin notes; review AI drafts (confirm, edit,
 * discard). Read-only and greyed, with the reason, when the object's module is disabled or gone.
 *
 *   <NotesPanel objectRef={`discovery:table:${table.id}`} />
 */
export function NotesPanel({ objectRef, title, bare = false, className }: NotesPanelProps) {
  const { t } = useTranslation('notes');
  const f = useFormat();
  const labels = useNoteLabels();
  const thread = useNoteThread(objectRef);
  const headingId = useId();

  let content;
  if (thread.isPending) {
    content = (
      <div className="flex flex-col gap-3">
        <Skeleton className="h-20" />
        <Skeleton className="h-16" />
      </div>
    );
  } else if (thread.isError) {
    const status = isApiError(thread.error) ? thread.error.status : 0;
    content =
      status === 403 ? (
        <EmptyState compact icon={<Lock />} title={t('panel.no_access')} />
      ) : status === 404 ? (
        <EmptyState compact icon={<Lock />} title={t('panel.not_found')} />
      ) : (
        <Banner tone="danger" action={<Button size="sm" variant="secondary" onClick={() => void thread.refetch()}>{t('panel.retry')}</Button>}>
          {t('panel.load_error')}
        </Banner>
      );
  } else {
    const data = thread.data;
    const readOnly = data.target.state === 'read_only';
    const suggestions = data.notes.filter((n) => n.basis === 'ai_suggested');
    const pinned = data.notes.filter((n) => n.basis !== 'ai_suggested' && n.pinned);
    const others = data.notes.filter((n) => n.basis !== 'ai_suggested' && !n.pinned);
    content = (
      <div className="flex flex-col gap-4">
        {readOnly && (
          <Banner tone="degraded" title={t('note.read_only')}>
            {labels.reason(data.target.reason)}
          </Banner>
        )}
        {data.can_write && <Composer objectRef={objectRef} />}
        {data.notes.length === 0 ? (
          <EmptyState
            compact
            icon={<MessageSquarePlus />}
            title={data.can_write ? t('panel.empty_title') : t('panel.empty_read_only')}
            description={data.can_write ? t('panel.empty_body') : undefined}
            className="py-6"
          />
        ) : (
          <>
            <Section title={t('panel.suggestions')} notes={suggestions} />
            <Section title={t('panel.pinned')} notes={pinned} />
            <Section title={t('panel.others')} notes={others} />
          </>
        )}
      </div>
    );
  }

  const count = thread.data?.notes.length ?? 0;
  const header = (
    <CardHeader
      icon={<MessageSquareText />}
      title={<span id={headingId}>{title ?? t('panel.title')}</span>}
      description={thread.data ? t('panel.count', { count, formatted: f.number(count) }) : undefined}
      actions={thread.data?.can_draft ? <AiNoteButton objectRef={objectRef} /> : undefined}
      className={bare ? 'px-0 pt-0' : undefined}
    />
  );

  if (bare) {
    return (
      <section aria-labelledby={headingId} className={cn('flex flex-col', className)}>
        {header}
        {content}
      </section>
    );
  }
  return (
    <Card as="section" aria-labelledby={headingId} tone={thread.data?.target.state === 'read_only' ? 'muted' : 'default'} className={className}>
      {header}
      <CardBody>{content}</CardBody>
    </Card>
  );
}
