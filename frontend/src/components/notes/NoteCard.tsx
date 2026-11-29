import { useState, type ReactNode } from 'react';
import { BadgeCheck, Check, FileText, History, MoreHorizontal, Pencil, Pin, PinOff, Sparkles, Trash2, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import {
  Avatar,
  Badge,
  Button,
  ConfirmDialog,
  Dialog,
  DropdownItem,
  DropdownMenu,
  DropdownSeparator,
  IconButton,
  Skeleton,
  Textarea,
  Timeline,
  Tooltip,
  cn,
  toast,
} from '@/components/ui';
import { useConfirmNote, useDeleteNote, useEditNote, useNoteHistory, usePinNote, type Note } from './api';
import { useNoteLabels } from './labels';
import { plainText, splitBilingual } from './markdown';
import { NoteBody } from './NoteBody';

const MAX_BODY = 8000;

function preview(body: string, lang: 'ar' | 'en'): string {
  return plainText(splitBilingual(body)?.[lang] ?? body);
}

/** "AI suggestion · <model>" (or "Template draft") with the reason a template was used. */
export function DraftBadge({ note }: { note: Note }) {
  const { t } = useTranslation('notes');
  const labels = useNoteLabels();
  if (note.kind !== 'ai_note') return null;
  if (note.basis === 'confirmed') {
    return (
      <Badge tone="accent" icon={<BadgeCheck aria-hidden />}>
        {t('note.confirmed_ai', { name: note.confirmed_by?.name ?? '' })}
      </Badge>
    );
  }
  if (note.generator === 'template') {
    return (
      <Tooltip content={t('note.template_reason', { reason: labels.fallback(note.fallback_reason) })}>
        <span tabIndex={0} className="inline-flex rounded-sm">
          <Badge tone="neutral" variant="provisional" icon={<FileText aria-hidden />}>
            {t('note.template_draft')}
          </Badge>
        </span>
      </Tooltip>
    );
  }
  return (
    <Badge tone="ai" variant="provisional" icon={<Sparkles aria-hidden />}>
      <span dir="auto">{note.model ? t('note.ai_suggestion', { model: note.model }) : t('note.ai_suggestion_short')}</span>
    </Badge>
  );
}

function HistoryDialog({ note, open, onOpenChange }: { note: Note; open: boolean; onOpenChange: (v: boolean) => void }) {
  const { t } = useTranslation('notes');
  const f = useFormat();
  const history = useNoteHistory(note.id, open);
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title={t('history.title')} size="lg">
      {history.isPending ? (
        <Skeleton className="h-32" />
      ) : !history.data?.length ? (
        <p className="text-base text-fg-muted">{t('history.empty')}</p>
      ) : (
        <Timeline
          items={history.data.map((rev, i) => ({
            id: `${rev.at}-${i}`,
            tone: rev.action === 'confirmed' ? 'accent' : rev.action === 'deleted' || rev.action === 'discarded' ? 'danger' : 'neutral',
            title: t(`history.actions.${rev.action}`, { defaultValue: rev.action }),
            meta: [f.dateTime(rev.at), rev.actor?.name ? t('history.by', { name: rev.actor.name }) : null].filter(Boolean).join(' · '),
            description: rev.body ? (
              <details className="mt-1">
                <summary className="cursor-pointer text-sm text-primary">{t('history.show_text')}</summary>
                <NoteBody body={rev.body} compact className="mt-2 rounded-md border border-line bg-surface-2 p-3" />
              </details>
            ) : undefined,
          }))}
        />
      )}
    </Dialog>
  );
}

export interface NoteCardProps {
  note: Note;
  /** Extra content under the header (e.g. the target on the notes page). */
  context?: ReactNode;
  /** One-line, read-only preview (lists). */
  compact?: boolean;
}

/** One note. AI drafts are dashed (provisional) and offer confirm, edit and discard. */
export function NoteCard({ note, context, compact = false }: NoteCardProps) {
  const { t, i18n } = useTranslation('notes');
  const lang = i18n.language === 'en' ? 'en' : 'ar';
  const f = useFormat();
  const labels = useNoteLabels();
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(note.body);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const edit = useEditNote();
  const confirm = useConfirmNote();
  const pin = usePinNote();
  const remove = useDeleteNote();

  const draft = note.basis === 'ai_suggested';
  const readOnly = note.target.state === 'read_only';
  const restricted = note.target.restricted;
  const { rights } = note;

  const startEdit = () => {
    setText(note.body);
    setEditing(true);
  };
  const save = () =>
    edit.mutate(
      { id: note.id, body: text },
      {
        onSuccess: () => {
          setEditing(false);
          toast.success(draft ? t('actions.confirmed') : t('actions.saved'));
        },
      },
    );
  const togglePin = () =>
    pin.mutate({ id: note.id, pinned: !note.pinned }, { onSuccess: () => toast.success(note.pinned ? t('actions.unpinned') : t('actions.pinned')) });

  return (
    <article
      aria-label={draft ? t('note.ai_suggestion_short') : undefined}
      className={cn(
        'relative rounded-lg border px-4 py-3 transition-colors',
        draft ? 'border-dashed border-ai-line bg-surface-2' : 'border-line bg-surface',
        note.pinned && !draft && 'border-primary-line',
        readOnly && 'opacity-75',
      )}
    >
      {draft && <span aria-hidden className="hatch pointer-events-none absolute inset-x-0 top-0 h-1 rounded-t-lg text-ai" />}
      <header className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
        {note.kind === 'ai_note' && draft ? (
          <span aria-hidden className="grid size-7 shrink-0 place-items-center rounded-full border border-dashed border-ai-line bg-surface text-ai">
            <Sparkles className="size-3.5" />
          </span>
        ) : (
          <Avatar name={labels.author(note)} size="sm" />
        )}
        {/* At least 8rem for the author and time: on a narrow panel the badges wrap below instead. */}
        <div className="flex min-w-[8rem] flex-1 flex-wrap items-baseline gap-x-2 gap-y-0.5">
          <span className="truncate text-sm font-medium text-fg">
            {draft ? t('note.requested_by', { name: labels.author(note) }) : labels.author(note)}
          </span>
          <time dateTime={note.created_at} title={f.dateTime(note.created_at)} className="text-xs text-fg-subtle">
            {f.relative(note.created_at)}
          </time>
          {note.edited_at && (
            <span className="text-xs text-fg-subtle" title={t('note.edited_at', { when: f.dateTime(note.edited_at) })}>
              · {t('note.edited')}
            </span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {note.pinned && (
            <Badge tone="primary" variant="outline" size="sm" icon={<Pin aria-hidden />}>
              {t('note.pinned')}
            </Badge>
          )}
          <DraftBadge note={note} />
          {readOnly && (
            <Badge tone="neutral" size="sm">
              {t('note.read_only')}
            </Badge>
          )}
          {!compact && !editing && !restricted && (
            <DropdownMenu
              trigger={<IconButton size="sm" label={t('actions.menu')} icon={<MoreHorizontal aria-hidden />} />}
            >
              {rights.edit && (
                <DropdownItem icon={<Pencil aria-hidden />} onSelect={startEdit}>
                  {t('actions.edit')}
                </DropdownItem>
              )}
              {rights.pin && (
                <DropdownItem icon={note.pinned ? <PinOff aria-hidden /> : <Pin aria-hidden />} onSelect={togglePin}>
                  {note.pinned ? t('actions.unpin') : t('actions.pin')}
                </DropdownItem>
              )}
              <DropdownItem icon={<History aria-hidden />} onSelect={() => setHistoryOpen(true)}>
                {t('actions.history')}
              </DropdownItem>
              {rights.delete && (
                <>
                  <DropdownSeparator />
                  <DropdownItem tone="danger" icon={<Trash2 aria-hidden />} onSelect={() => setConfirmRemove(true)}>
                    {draft ? t('actions.discard') : t('actions.delete')}
                  </DropdownItem>
                </>
              )}
            </DropdownMenu>
          )}
        </div>
      </header>

      {context && <div className="mt-2">{context}</div>}

      <div className="mt-2.5">
        {restricted ? (
          <p className="text-sm text-fg-subtle italic">{t('note.restricted')}</p>
        ) : editing ? (
          <div className="flex flex-col gap-2">
            <Textarea
              aria-label={t('actions.edit')}
              value={text}
              onChange={(e) => setText(e.target.value)}
              rows={Math.min(14, Math.max(4, text.split('\n').length + 1))}
              maxLength={MAX_BODY}
              dir="auto"
              onKeyDown={(e) => {
                if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && text.trim()) save();
                if (e.key === 'Escape') setEditing(false);
              }}
            />
            <div className="flex flex-wrap justify-end gap-2">
              <Button size="sm" variant="secondary" icon={<X aria-hidden className="size-4" />} onClick={() => setEditing(false)}>
                {t('actions.cancel')}
              </Button>
              <Button size="sm" icon={<Check aria-hidden className="size-4" />} loading={edit.isPending} disabled={!text.trim()} onClick={save}>
                {draft ? t('actions.edit_and_confirm') : t('actions.save')}
              </Button>
            </div>
          </div>
        ) : compact ? (
          <p dir="auto" className="line-clamp-3 text-base text-fg-muted">
            {preview(note.body, lang)}
          </p>
        ) : (
          <NoteBody body={note.body} />
        )}
      </div>

      {draft && !compact && !editing && (rights.confirm || rights.edit || rights.delete) && (
        <footer className="mt-3 flex flex-wrap items-center gap-2 border-t border-dashed border-line pt-3">
          {rights.confirm && (
            <Tooltip content={t('actions.confirm_help')}>
              <Button
                size="sm"
                icon={<BadgeCheck aria-hidden className="size-4" />}
                loading={confirm.isPending}
                onClick={() => confirm.mutate({ id: note.id }, { onSuccess: () => toast.success(t('actions.confirmed')) })}
              >
                {t('actions.confirm')}
              </Button>
            </Tooltip>
          )}
          {rights.edit && (
            <Button size="sm" variant="secondary" icon={<Pencil aria-hidden className="size-4" />} onClick={startEdit}>
              {t('actions.edit')}
            </Button>
          )}
          {rights.delete && (
            <Button size="sm" variant="ghost" icon={<Trash2 aria-hidden className="size-4" />} onClick={() => setConfirmRemove(true)}>
              {t('actions.discard')}
            </Button>
          )}
        </footer>
      )}

      <ConfirmDialog
        open={confirmRemove}
        onOpenChange={setConfirmRemove}
        tone="danger"
        title={draft ? t('actions.discard_title') : t('actions.delete_title')}
        description={draft ? t('actions.discard_body') : t('actions.delete_body')}
        confirmLabel={draft ? t('actions.discard') : t('actions.delete')}
        onConfirm={() =>
          remove.mutateAsync({ id: note.id }).then(() => toast.success(draft ? t('actions.discarded') : t('actions.deleted')))
        }
      />
      {historyOpen && <HistoryDialog note={note} open={historyOpen} onOpenChange={setHistoryOpen} />}
    </article>
  );
}
