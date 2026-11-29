// Fails when Arabic and English translations differ in keys, or when classification labels
// drift from the canonical taxonomy (data/taxonomy/classification-taxonomy.json, when present).
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const PLURAL = /_(zero|one|two|few|many|other)$/;
const problems = [];

function flatten(obj, prefix = '', out = new Map()) {
  for (const [k, v] of Object.entries(obj)) {
    const key = prefix ? `${prefix}.${k}` : k;
    if (v && typeof v === 'object' && !Array.isArray(v)) flatten(v, key, out);
    else out.set(key, v);
  }
  return out;
}

const readJson = (p) => JSON.parse(readFileSync(p, 'utf8'));

function compare(label, arObj, enObj) {
  const ar = flatten(arObj);
  const en = flatten(enObj);
  const base = (keys) => new Set([...keys].map((k) => k.replace(PLURAL, '')));
  const arBase = base(ar.keys());
  const enBase = base(en.keys());
  for (const k of enBase) if (!arBase.has(k)) problems.push(`${label}: "${k}" missing in ar`);
  for (const k of arBase) if (!enBase.has(k)) problems.push(`${label}: "${k}" missing in en`);
  for (const [k, v] of [...ar, ...en]) {
    if (typeof v === 'string' && v.trim() === '') problems.push(`${label}: "${k}" is empty`);
    if (Array.isArray(v) && v.length === 0) problems.push(`${label}: "${k}" is an empty list`);
  }
  // Arrays must have the same length in both languages.
  for (const [k, v] of en) {
    if (Array.isArray(v) && Array.isArray(ar.get(k)) && ar.get(k).length !== v.length) {
      problems.push(`${label}: "${k}" has ${ar.get(k).length} items in ar but ${v.length} in en`);
    }
  }
  return { ar, en };
}

// Core namespaces
const coreDir = join(root, 'src', 'i18n');
const namespaces = new Set([...readdirSync(join(coreDir, 'ar')), ...readdirSync(join(coreDir, 'en'))]);
const core = {};
for (const file of namespaces) {
  const arPath = join(coreDir, 'ar', file);
  const enPath = join(coreDir, 'en', file);
  if (!existsSync(arPath) || !existsSync(enPath)) {
    problems.push(`core: ${file} exists in only one language`);
    continue;
  }
  core[file.replace(/\.json$/, '')] = compare(`core/${file}`, readJson(arPath), readJson(enPath));
}

// Module namespaces
const modulesDir = join(root, 'src', 'modules');
for (const mod of readdirSync(modulesDir, { withFileTypes: true }).filter((d) => d.isDirectory())) {
  const dir = join(modulesDir, mod.name, 'i18n');
  if (!existsSync(dir)) continue;
  const arPath = join(dir, 'ar.json');
  const enPath = join(dir, 'en.json');
  if (!existsSync(arPath) || !existsSync(enPath)) {
    problems.push(`modules/${mod.name}: needs both i18n/ar.json and i18n/en.json`);
    continue;
  }
  compare(`modules/${mod.name}`, readJson(arPath), readJson(enPath));
}

// Taxonomy labels must match the canonical file word for word.
const taxonomyPath = join(root, '..', 'data', 'taxonomy', 'classification-taxonomy.json');
if (existsSync(taxonomyPath) && core.labels) {
  const taxonomy = readJson(taxonomyPath);
  const groups = { pdpl: taxonomy.pdpl_categories, ndmo: taxonomy.ndmo_levels };
  for (const [group, items] of Object.entries(groups)) {
    for (const item of items ?? []) {
      for (const lang of ['ar', 'en']) {
        const ours = core.labels[lang].get(`${group}.${item.key}`);
        if (ours !== item[lang]) problems.push(`labels.${group}.${item.key} (${lang}) is "${ours}" but the taxonomy says "${item[lang]}"`);
      }
    }
  }
}

if (problems.length) {
  console.error(`i18n check failed (${problems.length}):\n  ${problems.join('\n  ')}`);
  process.exit(1);
}
console.log('i18n check passed: ar and en are in step.');
