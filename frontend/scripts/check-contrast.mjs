// WCAG 2.x contrast check of the design tokens (src/styles/tokens.css), light and dark.
// Text pairs need 4.5:1 (AA, normal text); icons, indicators, chart marks and focus rings need 3:1.
//   node scripts/check-contrast.mjs          prints every pair; exits 1 if one fails
import { readFileSync } from 'node:fs';

const css = readFileSync(new URL('../src/styles/tokens.css', import.meta.url), 'utf8');
function block(selector) {
  const start = css.indexOf(`${selector} {`);
  const body = css.slice(start, css.indexOf('\n}', start));
  return Object.fromEntries([...body.matchAll(/--c-([\w-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]));
}
const light = block(':root');
const dark = { ...light, ...block('html.dark') };

function rgba(value) {
  const hex = value.match(/^#([0-9a-f]{6})$/i);
  if (hex) return [0, 2, 4].map((i) => parseInt(hex[1].slice(i, i + 2), 16)).concat(1);
  const fn = value.match(/^rgb\((\d+) (\d+) (\d+)(?: \/ ([\d.]+))?\)$/);
  if (fn) return [+fn[1], +fn[2], +fn[3], fn[4] === undefined ? 1 : +fn[4]];
  throw new Error(`unsupported colour ${value}`);
}
const over = (fg, bg) => fg.slice(0, 3).map((c, i) => c * fg[3] + bg[i] * (1 - fg[3])).concat(1);
const lum = ([r, g, b]) =>
  [r, g, b].map((c) => ((c /= 255) <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)).reduce((s, c, i) => s + c * [0.2126, 0.7152, 0.0722][i], 0);
function ratio(tokens, fgName, bgName) {
  const bg = rgba(tokens[bgName]);
  const fg = over(rgba(tokens[fgName]), bg);
  const [a, b] = [lum(fg), lum(bg)].sort((x, y) => y - x);
  return (a + 0.05) / (b + 0.05);
}

const surfaces = ['canvas', 'surface', 'surface-2', 'surface-3'];
const text = [];
const graphic = [];
for (const s of surfaces) for (const f of ['fg', 'fg-muted', 'fg-subtle', 'primary', 'primary-strong', 'accent-strong', 'ai-strong', 'info-strong', 'danger-strong', 'success-strong', 'warning-strong']) text.push([f, s]);
for (const t of ['primary', 'accent', 'ai', 'info', 'success', 'warning', 'danger', 'sev0', 'sev1', 'sev2', 'sev3']) {
  const strong = t.startsWith('sev') ? `${t}-strong` : `${t}-strong`;
  text.push([strong, t.startsWith('sev') ? `${t}-soft` : `${t}-soft`]);
}
text.push(['on-primary', 'primary'], ['on-primary', 'primary-hover'], ['on-primary', 'primary-active'], ['fg', 'primary-soft'], ['fg', 'accent-soft']);
text.push(['brand-fg', 'brand'], ['brand-muted', 'brand'], ['brand-accent-fg', 'brand']);
graphic.push(['accent', 'surface'], ['accent-strong', 'accent-soft']);
for (const s of ['surface', 'canvas', 'surface-2']) for (const g of ['primary', 'ai', 'info', 'success', 'warning', 'danger', 'focus', 'sev2-dot', 'sev3-dot']) graphic.push([g, s]);
graphic.push(['brand-accent', 'brand']);
for (let i = 1; i <= 8; i++) graphic.push([`chart-${i}`, 'surface']);

let failed = 0;
for (const [mode, tokens] of [['light', light], ['dark', dark]]) {
  console.log(`\n${mode}`);
  for (const [list, min, kind] of [[text, 4.5, 'text'], [graphic, 3, 'graphic']]) {
    for (const [f, b] of list) {
      const r = ratio(tokens, f, b);
      const ok = r >= min;
      if (!ok) failed++;
      console.log(`${ok ? '  ok ' : 'FAIL '} ${kind.padEnd(7)} ${f.padEnd(16)} on ${b.padEnd(14)} ${r.toFixed(2)}`);
    }
  }
}
console.log(failed ? `\n${failed} pair(s) below AA` : '\nall pairs meet WCAG AA');
process.exit(failed ? 1 : 0);
