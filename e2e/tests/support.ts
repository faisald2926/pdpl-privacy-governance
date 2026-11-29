/**
 * Shared helpers for the feature specs (*-ui.spec.ts): the app's own translations (so the checks
 * use the strings a user reads, in both languages), the Rawabi ids resolved through the API, and
 * an uncaught-error collector.
 */
import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import type { BrowserContext, Page } from '@playwright/test';
import { api, type Locale } from './session';

const FRONTEND = resolve(import.meta.dirname, '..', '..', 'frontend', 'src');
const CORE = new Set(['account', 'admin', 'auth', 'common', 'dashboard', 'errors', 'labels', 'notes']);
const cache = new Map<string, Record<string, unknown>>();

function bundle(locale: Locale, ns: string): Record<string, unknown> {
  const id = `${locale}:${ns}`;
  let data = cache.get(id);
  if (!data) {
    const file = CORE.has(ns) ? resolve(FRONTEND, 'i18n', locale, `${ns}.json`) : resolve(FRONTEND, 'modules', ns, 'i18n', `${locale}.json`);
    data = JSON.parse(readFileSync(file, 'utf-8')) as Record<string, unknown>;
    cache.set(id, data);
  }
  return data;
}

function lookup(data: Record<string, unknown>, key: string): string | undefined {
  const value = key.split('.').reduce<unknown>((node, part) => (node && typeof node === 'object' ? (node as Record<string, unknown>)[part] : undefined), data);
  return typeof value === 'string' ? value : undefined;
}

/**
 * A translated string as i18next renders it: `ns` is the namespace (a module key or a core file),
 * `count` picks the plural form with the language's rules, `{{x}}` is interpolated.
 */
export function tr(locale: Locale, ns: string, key: string, params: Record<string, string | number> = {}): string {
  const data = bundle(locale, ns);
  let text: string | undefined;
  if (typeof params.count === 'number') {
    const category = new Intl.PluralRules(locale).select(params.count);
    text = lookup(data, `${key}_${category}`) ?? lookup(data, `${key}_other`);
  }
  text ??= lookup(data, key);
  if (text === undefined) throw new Error(`missing translation ${locale}:${ns}:${key}`);
  return text.replace(/\{\{\s*(\w+)\s*\}\}/g, (_, name: string) => String(params[name] ?? ''));
}

export function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/** Collects uncaught page errors; assert `errors` is empty at the end of a test. */
export function trackErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));
  return errors;
}

/** A value of the repository's .env (never printed by the specs). */
export function envValue(name: string): string | undefined {
  if (process.env[name]) return process.env[name];
  const path = resolve(import.meta.dirname, '..', '..', '.env');
  if (!existsSync(path)) return undefined;
  for (const line of readFileSync(path, 'utf-8').split(/\r?\n/)) {
    const match = /^([A-Z_]+)=(.*)$/.exec(line.trim());
    if (match && match[1] === name) return match[2].trim() || undefined;
  }
  return undefined;
}

/** Tests that call the local model (shared GPU) are skipped with MIZAN_SKIP_AI=1. */
export const SKIP_AI = process.env.MIZAN_SKIP_AI === '1';

export const HEADERS = { 'X-Requested-With': 'mizan' };

export interface MapNode {
  id: string;
  source_id: string;
  schema_name: string | null;
  table_name: string;
  column_count: number;
}
export interface MapColumn {
  id: string;
  table_id: string;
  name: string;
}
export interface DataMap {
  nodes: MapNode[];
  columns: MapColumn[];
}

export interface RawabiIds {
  source: string;
  customers: string;
  orders: string;
  nationalId: string;
  map: DataMap;
}

export function tableLabel(n: Pick<MapNode, 'schema_name' | 'table_name'>): string {
  return n.schema_name ? `${n.schema_name}.${n.table_name}` : n.table_name;
}

/** Rawabi Retail's source id, the crm.customers and sales.orders tables and crm.customers.national_id. */
export async function rawabiIds(context: BrowserContext): Promise<RawabiIds> {
  const sources = await api<{ id: string; name: string }[]>(context, '/m/discovery/sources');
  const rawabi = sources.find((s) => s.name === 'Rawabi Retail');
  if (!rawabi) throw new Error('Seed the demo first: docker compose exec api python -m app.cli seed-demo');
  const map = await api<DataMap>(context, `/m/discovery/map?source_id=${rawabi.id}`);
  const table = (schema: string, name: string) => {
    const node = map.nodes.find((n) => n.schema_name === schema && n.table_name === name);
    if (!node) throw new Error(`${schema}.${name} is not on the data map`);
    return node.id;
  };
  const customers = table('crm', 'customers');
  const nationalId = map.columns.find((c) => c.table_id === customers && c.name === 'national_id');
  if (!nationalId) throw new Error('crm.customers.national_id is not on the data map');
  return { source: rawabi.id, customers, orders: table('sales', 'orders'), nationalId: nationalId.id, map };
}
