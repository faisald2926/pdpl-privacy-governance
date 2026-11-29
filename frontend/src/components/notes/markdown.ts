/*
 * Light markdown for notes, parsed into plain data (never HTML), so rendering is always safe:
 * paragraphs, line breaks, "- " / "* " and "1. " lists, a line that is only **bold** (a heading),
 * "---" (a rule, also the break between the Arabic and English halves of an AI draft),
 * and inline **bold**, *italic* and `code`. Underscores are left alone (identifiers such as
 * national_id are common in notes). Links and HTML are shown as text.
 */

export type Inline = { type: 'text' | 'strong' | 'em' | 'code'; text: string };

export type Block =
  | { type: 'paragraph'; lines: Inline[][] }
  | { type: 'heading'; content: Inline[] }
  | { type: 'list'; ordered: boolean; items: Inline[][] }
  | { type: 'rule' };

const INLINE = /(\*\*[^*\n]+\*\*|`[^`\n]+`|\*[^*\s][^*\n]*\*)/g;

export function parseInline(text: string): Inline[] {
  const out: Inline[] = [];
  let last = 0;
  for (const match of text.matchAll(INLINE)) {
    const index = match.index ?? 0;
    if (index > last) out.push({ type: 'text', text: text.slice(last, index) });
    const token = match[0];
    if (token.startsWith('**')) out.push({ type: 'strong', text: token.slice(2, -2) });
    else if (token.startsWith('`')) out.push({ type: 'code', text: token.slice(1, -1) });
    else out.push({ type: 'em', text: token.slice(1, -1) });
    last = index + token.length;
  }
  if (last < text.length) out.push({ type: 'text', text: text.slice(last) });
  return out;
}

const BULLET = /^\s*[-*•]\s+(.*)$/;
const NUMBERED = /^\s*\d+[.)]\s+(.*)$/;
const HEADING = /^\s*\*\*([^*]+)\*\*\s*:?\s*$/;
const RULE = /^\s*(?:-{3,}|_{3,}|\*{3,})\s*$/;

export function parseBlocks(body: string): Block[] {
  const blocks: Block[] = [];
  let paragraph: Inline[][] = [];
  let list: { ordered: boolean; items: Inline[][] } | null = null;
  const flush = () => {
    if (paragraph.length) blocks.push({ type: 'paragraph', lines: paragraph });
    if (list) blocks.push({ type: 'list', ...list });
    paragraph = [];
    list = null;
  };
  for (const raw of body.replace(/\r\n?/g, '\n').split('\n')) {
    const line = raw.trimEnd();
    if (!line.trim()) {
      flush();
      continue;
    }
    if (RULE.test(line)) {
      flush();
      blocks.push({ type: 'rule' });
      continue;
    }
    const heading = HEADING.exec(line);
    if (heading) {
      flush();
      blocks.push({ type: 'heading', content: parseInline(heading[1] ?? '') });
      continue;
    }
    const bullet = BULLET.exec(line);
    const numbered = bullet ? null : NUMBERED.exec(line);
    if (bullet || numbered) {
      const ordered = !!numbered;
      if (paragraph.length) {
        blocks.push({ type: 'paragraph', lines: paragraph });
        paragraph = [];
      }
      if (list && list.ordered !== ordered) {
        blocks.push({ type: 'list', ...list });
        list = null;
      }
      list ??= { ordered, items: [] };
      list.items.push(parseInline(((bullet ?? numbered)?.[1] ?? '').trim()));
      continue;
    }
    if (list) {
      blocks.push({ type: 'list', ...list });
      list = null;
    }
    paragraph.push(parseInline(line));
  }
  flush();
  return blocks;
}

const ARABIC = /[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]/g;
const LATIN = /[A-Za-z]/g;

/** "ar" when Arabic letters outnumber Latin ones (identifiers are Latin in both languages). */
export function scriptOf(text: string): 'ar' | 'en' {
  const arabic = text.match(ARABIC)?.length ?? 0;
  const latin = text.match(LATIN)?.length ?? 0;
  return arabic >= latin * 0.6 && arabic > 0 ? 'ar' : 'en';
}

/**
 * A bilingual AI draft is "<Arabic>\n---\n<English>". Returns the two halves (by script), or null
 * when the body is not split that way.
 */
export function splitBilingual(body: string): { ar: string; en: string } | null {
  const parts = body.split(/\n\s*-{3,}\s*\n/);
  if (parts.length !== 2) return null;
  const [first = '', second = ''] = parts.map((p) => p.trim());
  const a = scriptOf(first);
  const b = scriptOf(second);
  if (a === b) return null;
  return a === 'ar' ? { ar: first, en: second } : { ar: second, en: first };
}

/** Plain text of a body (for one-line previews). */
export function plainText(body: string): string {
  return body
    .replace(/^\s*\*\*[^*\n]+\*\*\s*:?\s*$/gm, '') // heading-only lines
    .replace(/\*\*|`/g, '')
    .replace(/^\s*(?:[-*•]|\d+[.)])\s+/gm, '· ')
    .replace(/^\s*-{3,}\s*$/gm, '')
    .replace(/\s+/g, ' ')
    .trim();
}
