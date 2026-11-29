import { Fragment, type ReactNode } from 'react';
import { cn } from '@/components/ui';

/**
 * A deliberately small markdown renderer for assistant answers: paragraphs, bullet and numbered
 * lists, headings, **bold**, _italic_ and `code`. It builds React elements only (no raw HTML,
 * no links from the model's text), so nothing the model writes can inject markup. Citations are
 * rendered separately as chips.
 */

// Italic only at word edges, so identifiers such as national_id or cust_nid stay intact.
const INLINE = /(\*\*[^*]+\*\*|`[^`]+`|(?<![\p{L}\p{N}_])_[^_\s][^_\n]*_(?![\p{L}\p{N}_])|(?<![\p{L}\p{N}*])\*[^*\s][^*\n]*\*(?![\p{L}\p{N}*]))/gu;

function inline(text: string, keyPrefix: string): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  let i = 0;
  for (const match of text.matchAll(INLINE)) {
    const token = match[0];
    const start = match.index ?? 0;
    if (start > last) out.push(text.slice(last, start));
    const key = `${keyPrefix}-${i++}`;
    if (token.startsWith('**')) {
      out.push(<strong key={key} className="font-semibold text-fg">{token.slice(2, -2)}</strong>);
    } else if (token.startsWith('`')) {
      out.push(
        <code key={key} dir="ltr" className="rounded bg-surface-3 px-1 py-px font-mono text-[0.85em] text-fg [unicode-bidi:isolate]">
          {token.slice(1, -1)}
        </code>,
      );
    } else {
      out.push(<em key={key}>{token.slice(1, -1)}</em>);
    }
    last = start + token.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

type Block =
  | { kind: 'p'; lines: string[] }
  | { kind: 'ul'; items: string[] }
  | { kind: 'ol'; items: string[] }
  | { kind: 'h'; text: string };

function blocks(source: string): Block[] {
  const out: Block[] = [];
  for (const raw of source.replace(/\r\n/g, '\n').split('\n')) {
    const line = raw.trimEnd();
    const last = out[out.length - 1];
    if (!line.trim()) {
      out.push({ kind: 'p', lines: [] });
      continue;
    }
    const bullet = /^\s*[-*•]\s+(.*)$/.exec(line)?.[1];
    const numbered = /^\s*\d+[.)]\s+(.*)$/.exec(line)?.[1];
    const heading = /^#{1,6}\s+(.*)$/.exec(line)?.[1];
    if (bullet !== undefined) {
      if (last?.kind === 'ul') last.items.push(bullet);
      else out.push({ kind: 'ul', items: [bullet] });
    } else if (numbered !== undefined) {
      if (last?.kind === 'ol') last.items.push(numbered);
      else out.push({ kind: 'ol', items: [numbered] });
    } else if (heading !== undefined) {
      out.push({ kind: 'h', text: heading });
    } else if (last?.kind === 'p') {
      last.lines.push(line);
    } else {
      out.push({ kind: 'p', lines: [line] });
    }
  }
  return out.filter((b) => b.kind !== 'p' || b.lines.length > 0);
}

export function Markdown({ text, className }: { text: string; className?: string }) {
  return (
    <div dir="auto" className={cn('flex flex-col gap-2 text-base leading-relaxed text-fg', className)}>
      {blocks(text).map((block, index) => {
        const key = `b${index}`;
        if (block.kind === 'h') return <p key={key} className="font-semibold text-fg">{inline(block.text, key)}</p>;
        if (block.kind === 'ul' || block.kind === 'ol') {
          const List = block.kind === 'ul' ? 'ul' : 'ol';
          return (
            <List key={key} className={cn('flex flex-col gap-1 ps-5', block.kind === 'ul' ? 'list-disc' : 'list-decimal')}>
              {block.items.map((item, j) => (
                <li key={`${key}-${j}`} className="ps-0.5 marker:text-fg-subtle">
                  {inline(item, `${key}-${j}`)}
                </li>
              ))}
            </List>
          );
        }
        return (
          <p key={key}>
            {block.lines.map((line, j) => (
              <Fragment key={`${key}-${j}`}>
                {j > 0 && <br />}
                {inline(line, `${key}-${j}`)}
              </Fragment>
            ))}
          </p>
        );
      })}
    </div>
  );
}
