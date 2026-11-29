import { useMemo, useState, type ReactNode } from 'react';
import { Languages } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { cn } from '@/components/ui';
import { parseBlocks, splitBilingual, type Block, type Inline } from './markdown';

function InlineText({ parts }: { parts: Inline[] }) {
  return (
    <>
      {parts.map((part, i) => {
        if (part.type === 'strong') return <strong key={i} className="font-semibold text-fg">{part.text}</strong>;
        if (part.type === 'em') return <em key={i}>{part.text}</em>;
        if (part.type === 'code')
          return (
            <code key={i} dir="ltr" className="rounded-sm bg-surface-3 px-1 py-px font-mono text-[0.9em]">
              {part.text}
            </code>
          );
        return <span key={i}>{part.text}</span>;
      })}
    </>
  );
}

function BlockView({ block }: { block: Block }): ReactNode {
  switch (block.type) {
    case 'rule':
      return <hr className="my-1 border-line" />;
    case 'heading':
      return (
        <p dir="auto" className="text-sm font-semibold text-fg">
          <InlineText parts={block.content} />
        </p>
      );
    case 'list': {
      const List = block.ordered ? 'ol' : 'ul';
      return (
        <List dir="auto" className={cn('flex flex-col gap-1 ps-5', block.ordered ? 'list-decimal' : 'list-disc')}>
          {block.items.map((item, i) => (
            <li key={i} dir="auto" className="ps-0.5 marker:text-fg-subtle">
              <InlineText parts={item} />
            </li>
          ))}
        </List>
      );
    }
    default:
      return (
        <p dir="auto">
          {block.lines.map((line, i) => (
            <span key={i}>
              {i > 0 && <br />}
              <InlineText parts={line} />
            </span>
          ))}
        </p>
      );
  }
}

function Markdown({ text, className }: { text: string; className?: string }) {
  const blocks = useMemo(() => parseBlocks(text), [text]);
  return (
    <div className={cn('flex flex-col gap-2 text-base leading-relaxed break-words text-fg-muted', className)}>
      {blocks.map((block, i) => (
        <BlockView key={i} block={block} />
      ))}
    </div>
  );
}

export interface NoteBodyProps {
  body: string;
  className?: string;
  /** Show only the half in the UI language (bilingual drafts), without the toggle. */
  compact?: boolean;
}

/**
 * Safe rendering of a note's light markdown (no HTML is ever injected). A bilingual AI draft
 * ("<Arabic> --- <English>") shows the half in the UI language first; the other is one click away.
 */
export function NoteBody({ body, className, compact = false }: NoteBodyProps) {
  const { t, i18n } = useTranslation('notes');
  const [showOther, setShowOther] = useState(false);
  const halves = useMemo(() => splitBilingual(body), [body]);
  if (!halves) return <Markdown text={body} className={className} />;
  const lang = i18n.language === 'en' ? 'en' : 'ar';
  const other = lang === 'ar' ? 'en' : 'ar';
  return (
    <div className={cn('flex flex-col gap-2', className)}>
      <div lang={lang}>
        <Markdown text={halves[lang]} />
      </div>
      {!compact && (
        <>
          <button
            type="button"
            onClick={() => setShowOther((v) => !v)}
            aria-expanded={showOther}
            className="inline-flex w-fit items-center gap-1.5 rounded-sm text-sm text-primary hover:underline"
          >
            <Languages aria-hidden className="size-3.5" />
            {showOther ? t('note.hide_other_language') : t(other === 'en' ? 'note.show_other_language' : 'note.show_other_language_ar')}
          </button>
          {showOther && (
            <div lang={other} dir={other === 'ar' ? 'rtl' : 'ltr'} className="rounded-md border border-line bg-surface-2 px-3 py-2">
              <Markdown text={halves[other]} />
            </div>
          )}
        </>
      )}
    </div>
  );
}
