/**
 * Signs in a demo user through the API (no password is typed in the page or printed) and opens a
 * browser context with that user's language and theme.
 *
 * Passwords come from MIZAN_ADMIN_PASSWORD / MIZAN_DEMO_PASSWORD, or from the repository's .env
 * that scripts/setup generated.
 */
import { readFileSync, existsSync } from 'node:fs';
import { resolve } from 'node:path';
import type { Browser, BrowserContext, Page } from '@playwright/test';

export type Role = 'admin' | 'privacy_officer' | 'data_steward' | 'product_manager' | 'auditor';
export type Locale = 'ar' | 'en';
export type Theme = 'light' | 'dark';

const HEADERS = { 'X-Requested-With': 'mizan' };

function dotenv(): Record<string, string> {
  const path = resolve(import.meta.dirname, '..', '..', '.env');
  if (!existsSync(path)) return {};
  const values: Record<string, string> = {};
  for (const line of readFileSync(path, 'utf-8').split(/\r?\n/)) {
    const match = /^([A-Z_]+)=(.*)$/.exec(line.trim());
    if (match) values[match[1]] = match[2].trim();
  }
  return values;
}

const ENV = dotenv();
const ADMIN = process.env.MIZAN_ADMIN_USERNAME ?? ENV.ADMIN_USERNAME ?? 'admin';

function password(role: Role): string {
  const secret =
    role === 'admin'
      ? (process.env.MIZAN_ADMIN_PASSWORD ?? ENV.ADMIN_PASSWORD)
      : (process.env.MIZAN_DEMO_PASSWORD ?? ENV.DEMO_PASSWORD);
  if (!secret) throw new Error('Set MIZAN_ADMIN_PASSWORD / MIZAN_DEMO_PASSWORD or run scripts/setup first.');
  return secret;
}

export async function signedIn(
  browser: Browser,
  role: Role,
  locale: Locale = 'ar',
  theme: Theme = 'light',
): Promise<{ context: BrowserContext; page: Page }> {
  const context = await browser.newContext({
    locale: locale === 'ar' ? 'ar-SA' : 'en-US',
    colorScheme: theme,
    timezoneId: 'Asia/Riyadh',
  });
  const username = role === 'admin' ? ADMIN : role;
  const login = await context.request.post('/api/auth/login', {
    data: { username, password: password(role) },
    headers: HEADERS,
  });
  if (!login.ok()) throw new Error(`login failed for ${role}: HTTP ${login.status()}`);
  // The profile's language and theme win over the browser's after sign-in (changed only when
  // they differ, so the audit log is not filled with profile updates).
  const me = (await (await context.request.get('/api/auth/me')).json()) as { locale: string; theme: string };
  if (me.locale !== locale || me.theme !== theme) {
    await context.request.patch('/api/auth/me', { data: { locale, theme }, headers: HEADERS });
  }
  await context.addInitScript(
    ([l, t]) => {
      localStorage.setItem('mizan.locale', l);
      localStorage.setItem('mizan.theme', t);
    },
    [locale, theme],
  );
  const page = await context.newPage();
  return { context, page };
}

/** GET a platform API path as the context's user. */
export async function api<T>(context: BrowserContext, path: string): Promise<T> {
  const response = await context.request.get(`/api${path}`, { headers: HEADERS });
  if (!response.ok()) throw new Error(`GET ${path}: HTTP ${response.status()}`);
  return (await response.json()) as T;
}

/** Wait until the page has settled: no pending requests, no loading skeletons, fonts ready. */
export async function settle(page: Page): Promise<void> {
  await page.waitForLoadState('networkidle');
  await page.evaluate(async () => {
    await document.fonts.ready;
  });
  await page
    .waitForFunction(() => document.querySelectorAll('[aria-busy="true"], .animate-pulse').length === 0, null, {
      timeout: 10_000,
    })
    .catch(() => undefined);
  await page.waitForTimeout(400); // charts finish their entry animation
}

/** Leave every demo user on the defaults (Arabic, system theme) after a run. */
export async function resetPreferences(browser: Browser): Promise<void> {
  for (const role of ['admin', 'privacy_officer', 'data_steward', 'product_manager', 'auditor'] as Role[]) {
    const { context } = await signedIn(browser, role, 'ar', 'light');
    await context.request.patch('/api/auth/me', { data: { locale: 'ar', theme: 'system' }, headers: HEADERS });
    await context.close();
  }
}
