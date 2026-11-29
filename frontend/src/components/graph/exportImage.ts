import { floatingPath, type Rect } from './floating';

/*
 * Picture export for graph canvases: a clean, standalone SVG drawn from the laid-out scene (boxes and floating
 * edges, the same geometry as on screen), and a PNG rendered from that SVG at 2x. Colours are resolved from the
 * design tokens at export time, so the file matches the active theme and has no CSS variables left in it.
 */

export interface SceneBox extends Rect {
  kind: 'group' | 'node';
  title: string;
  subtitle?: string;
  /** Extra short lines (cards only). */
  lines?: string[];
  /** Left stripe colour (cards) or header tint (groups). */
  accent?: string;
  dim?: boolean;
  highlight?: boolean;
}

export interface SceneEdge {
  source: Rect;
  target: Rect;
  dashed?: boolean;
  color?: string;
  width?: number;
  dim?: boolean;
  label?: string;
}

export interface Scene {
  boxes: SceneBox[];
  edges: SceneEdge[];
  title?: string;
  subtitle?: string;
  legend?: { label: string; color: string; dashed?: boolean; line?: boolean }[];
}

/** The computed value of a design token, e.g. tokenColor('--c-info'). */
export function tokenColor(name: string, fallback = '#888888'): string {
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return value || fallback;
}

function esc(text: string): string {
  return text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

const ARABIC = /[؀-ۿ]/;

function fit(text: string, width: number, size: number): string {
  const max = Math.max(4, Math.floor(width / (size * 0.58)));
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}

function textAt(text: string, x: number, right: number, y: number, size: number, color: string, weight = 400, mono = false): string {
  const rtl = ARABIC.test(text);
  const family = mono ? "ui-monospace, 'Cascadia Mono', Consolas, monospace" : "'IBM Plex Sans Arabic', 'Segoe UI', Tahoma, sans-serif";
  const value = esc(fit(text, right - x, size));
  return rtl
    ? `<text x="${right}" y="${y}" direction="rtl" text-anchor="start" font-size="${size}" font-weight="${weight}" font-family="${family}" fill="${color}">${value}</text>`
    : `<text x="${x}" y="${y}" font-size="${size}" font-weight="${weight}" font-family="${family}" fill="${color}">${value}</text>`;
}

/** Serialises a scene to a standalone SVG document (no external references). */
export function sceneToSvg(scene: Scene): { svg: string; width: number; height: number } {
  const pad = 32;
  const head = scene.title ? 56 : 0;
  const legendH = scene.legend?.length ? 36 : 0;
  const minX = Math.min(0, ...scene.boxes.map((b) => b.x));
  const minY = Math.min(0, ...scene.boxes.map((b) => b.y));
  const maxX = Math.max(320, ...scene.boxes.map((b) => b.x + b.width));
  const maxY = Math.max(200, ...scene.boxes.map((b) => b.y + b.height));
  const width = Math.ceil(maxX - minX + pad * 2);
  const height = Math.ceil(maxY - minY + pad * 2 + head + legendH);
  const dx = pad - minX;
  const dy = pad + head - minY;
  const bg = tokenColor('--c-surface', '#ffffff');
  const fg = tokenColor('--c-fg', '#13202e');
  const muted = tokenColor('--c-fg-muted', '#4b5967');
  const line = tokenColor('--c-line', '#e2e7eb');
  const lineStrong = tokenColor('--c-line-strong', '#c9d2d9');
  const groupFill = tokenColor('--c-surface-2', '#f7f9fa');
  const parts: string[] = [];
  parts.push(`<rect x="0" y="0" width="${width}" height="${height}" fill="${bg}"/>`);
  if (scene.title) {
    parts.push(textAt(scene.title, pad, width - pad, pad + 4, 18, fg, 600));
    if (scene.subtitle) parts.push(textAt(scene.subtitle, pad, width - pad, pad + 26, 12, muted));
  }
  for (const b of scene.boxes.filter((x) => x.kind === 'group')) {
    const x = b.x + dx;
    const y = b.y + dy;
    parts.push(`<rect x="${x}" y="${y}" width="${b.width}" height="${b.height}" rx="10" fill="${groupFill}" stroke="${lineStrong}" stroke-width="1"/>`);
    if (b.accent) parts.push(`<rect x="${x}" y="${y}" width="${b.width}" height="4" rx="2" fill="${b.accent}"/>`);
    parts.push(textAt(b.title, x + 12, x + b.width - 12, y + 22, 12, fg, 600));
    if (b.subtitle) parts.push(textAt(b.subtitle, x + 12, x + b.width - 12, y + 36, 10, muted));
  }
  for (const e of scene.edges) {
    const s = { ...e.source, x: e.source.x + dx, y: e.source.y + dy };
    const t = { ...e.target, x: e.target.x + dx, y: e.target.y + dy };
    const { path, labelX, labelY } = floatingPath(s, e.source === e.target ? s : t);
    const color = e.color ?? muted;
    const opacity = e.dim ? 0.15 : 1;
    parts.push(
      `<path d="${path}" fill="none" stroke="${color}" stroke-width="${e.width ?? 1.4}" opacity="${opacity}"${e.dashed ? ' stroke-dasharray="6 4"' : ''} marker-end="url(#arrow)"/>`,
    );
    if (e.label && !e.dim) {
      const w = e.label.length * 6 + 8;
      parts.push(`<rect x="${labelX - w / 2}" y="${labelY - 7}" width="${w}" height="14" rx="3" fill="${bg}" stroke="${line}"/>`);
      parts.push(`<text x="${labelX}" y="${labelY + 3.5}" text-anchor="middle" font-size="9.5" font-family="'Segoe UI', Tahoma, sans-serif" fill="${muted}">${esc(e.label)}</text>`);
    }
  }
  for (const b of scene.boxes.filter((x) => x.kind === 'node')) {
    const x = b.x + dx;
    const y = b.y + dy;
    const opacity = b.dim ? 0.25 : 1;
    parts.push(`<g opacity="${opacity}">`);
    parts.push(`<rect x="${x}" y="${y}" width="${b.width}" height="${b.height}" rx="8" fill="${bg}" stroke="${b.highlight ? tokenColor('--c-primary') : lineStrong}" stroke-width="${b.highlight ? 2 : 1}"/>`);
    if (b.accent) parts.push(`<rect x="${x}" y="${y}" width="5" height="${b.height}" rx="2" fill="${b.accent}"/>`);
    parts.push(textAt(b.title, x + 14, x + b.width - 10, y + 22, 12, fg, 600, true));
    let cursor = y + 38;
    if (b.subtitle) {
      parts.push(textAt(b.subtitle, x + 14, x + b.width - 10, cursor, 10, muted));
      cursor += 15;
    }
    for (const l of b.lines ?? []) {
      parts.push(textAt(l, x + 14, x + b.width - 10, cursor, 10, muted));
      cursor += 15;
    }
    parts.push('</g>');
  }
  if (scene.legend?.length) {
    let lx = pad;
    const ly = height - pad + 4;
    for (const item of scene.legend) {
      parts.push(
        item.line
          ? `<line x1="${lx}" y1="${ly - 4}" x2="${lx + 22}" y2="${ly - 4}" stroke="${item.color}" stroke-width="2"${item.dashed ? ' stroke-dasharray="5 3"' : ''}/>`
          : `<rect x="${lx}" y="${ly - 10}" width="12" height="12" rx="2" fill="${item.color}"/>`,
      );
      const start = lx + (item.line ? 28 : 18);
      parts.push(textAt(item.label, start, start + 260, ly, 11, muted));
      lx = start + Math.min(260, item.label.length * 6.6) + 22;
    }
  }
  const defs = `<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 1 L 9 5 L 0 9 z" fill="${muted}"/></marker></defs>`;
  const svg = `<?xml version="1.0" encoding="UTF-8"?>\n<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">${defs}${parts.join('')}</svg>`;
  return { svg, width, height };
}

/** Renders an SVG document to a PNG blob (2x by default, capped to keep the canvas within browser limits). */
export async function svgToPng(svg: string, width: number, height: number, scale = 2): Promise<Blob> {
  const factor = Math.min(scale, 16000 / Math.max(width, height));
  const url = URL.createObjectURL(new Blob([svg], { type: 'image/svg+xml;charset=utf-8' }));
  try {
    const image = new Image();
    image.decoding = 'async';
    await new Promise<void>((resolve, reject) => {
      image.onload = () => resolve();
      image.onerror = () => reject(new Error('svg_render_failed'));
      image.src = url;
    });
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(width * factor);
    canvas.height = Math.round(height * factor);
    const context = canvas.getContext('2d');
    if (!context) throw new Error('canvas_unavailable');
    context.scale(factor, factor);
    context.drawImage(image, 0, 0, width, height);
    return await new Promise<Blob>((resolve, reject) => canvas.toBlob((b) => (b ? resolve(b) : reject(new Error('png_failed'))), 'image/png'));
  } finally {
    URL.revokeObjectURL(url);
  }
}

/** Saves a blob as a file (the browser's download prompt). */
export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
