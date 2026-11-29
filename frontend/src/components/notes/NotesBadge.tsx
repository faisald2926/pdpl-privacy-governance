import { useState } from 'react';
import { MessageSquareText, Sparkles } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { Drawer, Tooltip, cn } from '@/components/ui';
import { useNoteCount } from './api';
import { NotesPanel } from './NotesPanel';

export interface NotesBadgeProps {
  /** `<module>:<kind>:<id>`. */
  objectRef: string;
  /** Show "0" instead of nothing when there are no notes. */
  showZero?: boolean;
  /** Makes the badge a button (e.g. to open a panel). */
  onClick?: () => void;
  className?: string;
}

/**
 * Note count for a list row or a graph node: a speech bubble with the number, plus a dashed
 * sparkle when AI suggestions wait for review. Requests are batched across the page.
 *
 *   <NotesBadge objectRef={`discovery:table:${row.id}`} />
 */
export function NotesBadge({ objectRef, showZero = false, onClick, className }: NotesBadgeProps) {
  const { t } = useTranslation('notes');
  const f = useFormat();
  const count = useNoteCount(objectRef);
  const counts = count.data;
  if (!counts || (counts.total === 0 && !showZero)) return null;

  const label = [
    t('badge.label', { count: counts.total, formatted: f.number(counts.total) }),
    counts.unconfirmed ? t('badge.unconfirmed', { count: counts.unconfirmed, formatted: f.number(counts.unconfirmed) }) : null,
  ]
    .filter(Boolean)
    .join(' · ');
  const content = (
    <>
      <MessageSquareText aria-hidden className="size-3.5" />
      <span className="num">{f.number(counts.total)}</span>
      {counts.unconfirmed > 0 && (
        <span aria-hidden className="ms-0.5 inline-flex items-center rounded-full border border-dashed border-ai-line px-1 text-ai-strong">
          <Sparkles className="size-2.5" />
          <span className="num ms-0.5 text-[10px]">{f.number(counts.unconfirmed)}</span>
        </span>
      )}
      <span className="sr-only">{label}</span>
    </>
  );
  const classes = cn(
    'inline-flex h-5 shrink-0 items-center gap-1 rounded-sm border px-1.5 text-2xs font-medium',
    counts.unconfirmed ? 'border-dashed border-line-strong bg-surface-2 text-fg-muted' : 'border-line bg-surface text-fg-muted',
    onClick && 'cursor-pointer hover:border-primary-line hover:text-primary-strong',
    className,
  );
  return (
    <Tooltip content={label}>
      {onClick ? (
        <button type="button" onClick={onClick} className={classes} aria-label={`${t('badge.open')}: ${label}`}>
          {content}
        </button>
      ) : (
        <span tabIndex={0} className={classes}>
          {content}
        </span>
      )}
    </Tooltip>
  );
}

export interface NotesButtonProps {
  objectRef: string;
  /** Drawer title, e.g. the table name. */
  title?: string;
  className?: string;
}

/**
 * A badge that opens the object's notes in a side drawer (always shown, also at zero):
 *
 *   <NotesButton objectRef={`risk:activity:${a.id}`} title={a.name} />
 */
export function NotesButton({ objectRef, title, className }: NotesButtonProps) {
  const { t } = useTranslation('notes');
  const [open, setOpen] = useState(false);
  return (
    <>
      <NotesBadge objectRef={objectRef} showZero onClick={() => setOpen(true)} className={className} />
      <Drawer open={open} onOpenChange={setOpen} title={title ? t('page.thread_title', { name: title }) : t('panel.title')} size="lg">
        {open && <NotesPanel objectRef={objectRef} bare />}
      </Drawer>
    </>
  );
}
