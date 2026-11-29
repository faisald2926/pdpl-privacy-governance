/**
 * Screenshots of the key screens for the README, the design file and the screenshot list
 * (docs/images), at 1440x900: Arabic (RTL, the default) and English (LTR), light and dark. Run on a
 * freshly seeded demo:
 *
 *   npm run screenshots          # then scripts/optimise-images.mjs shrinks the PNGs
 *
 * Every shot signs in as the role that would use the screen. The names are the screens' names in
 * docs/images/README.md.
 *
 * Three shots create records and remove them again, so the demo stays as seeded: an assistant
 * answer with AI, one answered without AI, and an AI note draft. They run last. The two AI shots
 * call the local model (skip them with MIZAN_SKIP_AI=1); the answer without AI asks the API for
 * the deterministic engine (`mode: fallback`), which the product supports for this purpose.
 */
import { mkdirSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import { api, resetPreferences, settle, signedIn, type Locale, type Role, type Theme } from './session';
import { HEADERS, SKIP_AI, tr } from './support';

const OUT = resolve(import.meta.dirname, '..', process.env.SHOTS_DIR ?? '../docs/images');
mkdirSync(OUT, { recursive: true });

interface Ids {
  rawabi: string;
  tables: Record<string, string>;
  columns: Record<string, string>;
  activities: Record<string, string>;
  assessments: Record<string, string>;
}

interface Shot {
  name: string;
  role: Role;
  locale: Locale;
  theme: Theme;
  path: (ids: Ids) => string;
  /** Optional interaction before the capture (scroll to a section, open a tab). */
  prepare?: (page: Page, context: BrowserContext) => Promise<void>;
  /** Optional clean-up after the capture (records the shot created). */
  cleanup?: (context: BrowserContext) => Promise<void>;
  fullPage?: boolean;
  ai?: boolean;
}

async function resolveIds(context: BrowserContext): Promise<Ids> {
  type Source = { id: string; name: string };
  type Page<T> = { items: T[] };
  type Column = { id: string; column_name: string; schema_name: string; table_name: string };
  type MapNode = { id: string; schema_name: string | null; table_name: string };
  const sources = await api<Source[]>(context, '/m/discovery/sources');
  const rawabi = sources.find((s) => s.name === 'Rawabi Retail');
  if (!rawabi) throw new Error('Seed the demo first: docker compose exec api python -m app.cli seed-demo');
  const map = await api<{ nodes: MapNode[] }>(context, `/m/discovery/map?source_id=${rawabi.id}`);
  const tables = Object.fromEntries(map.nodes.map((n) => [`${n.schema_name}.${n.table_name}`, n.id]));
  const columns: Record<string, string> = {};
  for (const [table, column] of [
    ['sales.returns', 'ref_code'],
    ['legacy.tmp_import_2019', 'col_04'],
    ['legacy.pos_card_log', 'fld_a7'],
    ['support.tickets', 'body'],
    ['crm.customers', 'national_id'],
  ]) {
    const page = await api<Page<Column>>(context, `/m/discovery/columns?source_id=${rawabi.id}&q=${column}&page_size=50`);
    const hit = page.items.find((c) => c.column_name === column && `${c.schema_name}.${c.table_name}` === table);
    if (!hit) throw new Error(`${table}.${column} is not in the catalog`);
    columns[`${table}.${column}`] = hit.id;
  }
  type Activity = { id: string; key: string; assessment: { id: string } };
  const list = await api<Page<Activity>>(context, '/m/risk/activities?page_size=100');
  const activities = Object.fromEntries(list.items.map((a) => [a.key, a.id]));
  const assessments = Object.fromEntries(list.items.map((a) => [a.key, a.assessment.id]));
  return { rawabi: rawabi.id, tables, columns, activities, assessments };
}

/** Graph pages: wait until the layout has placed the cards, then until it stops moving. */
async function graphReady(page: Page): Promise<void> {
  await expect(page.locator('.react-flow__node').first()).toBeVisible({ timeout: 30_000 });
  await page.waitForTimeout(1500);
}

/** Scroll so that `el` starts `offset` pixels below the top of the window (under the top bar). */
async function scrollToElement(page: Page, locator: ReturnType<Page['locator']>, offset: number): Promise<void> {
  await locator.evaluate((el, off) => {
    const top = el.getBoundingClientRect().top + window.scrollY - off;
    window.scrollTo({ top: Math.max(0, top), behavior: 'instant' });
  }, offset);
  await page.waitForTimeout(500);
}

/** Bring the graph canvas, with its toolbar, to the top of the window, so the map fills the shot. */
async function scrollToCanvas(page: Page): Promise<void> {
  await graphReady(page);
  await scrollToElement(page, page.locator('.react-flow').first(), 210);
}

/** A data-flow map: fit every stage into the canvas, then bring it into view. */
async function fitFlow(page: Page): Promise<void> {
  await graphReady(page);
  await page.getByRole('button', { name: /^(Fit to view|ملاءمة العرض)$/ }).first().click();
  await page.waitForTimeout(1000);
  await scrollToElement(page, page.locator('.react-flow').first(), 150);
}

/** The before/after step chart, scrolled so the whole chart shows. */
async function stepChart(page: Page): Promise<void> {
  const heading = page.getByText(/^(From inherent to residual risk|من المخاطر الأصلية إلى المتبقية)$/).first();
  await expect(heading).toBeVisible();
  await scrollToElement(page, heading, 110);
}

/** Leave no assistant conversation behind: delete those created since `known`. */
async function deleteNewConversations(context: BrowserContext, known: Set<string>): Promise<void> {
  const now = await api<{ id: string }[]>(context, '/m/assistant/conversations');
  for (const c of now.filter((x) => !known.has(x.id))) {
    await context.request.delete(`/api/m/assistant/conversations/${c.id}`, { headers: HEADERS });
  }
}

const knownConversations = new Set<string>();
let draftedNote: string | null = null;

/** Ask the assistant page a question and wait for the stored answer. */
function ask(locale: Locale, question: string): (page: Page, context: BrowserContext) => Promise<void> {
  return async (page, context) => {
    for (const c of await api<{ id: string }[]>(context, '/m/assistant/conversations')) knownConversations.add(c.id);
    const input = page.getByRole('textbox', { name: tr(locale, 'assistant', 'composer.label') });
    await input.fill(question);
    await page.getByRole('button', { name: tr(locale, 'assistant', 'composer.send'), exact: true }).click();
    const answer = page.getByRole('article', { name: tr(locale, 'assistant', 'message.answer') }).last();
    await expect(answer).toBeVisible({ timeout: 180_000 });
    await expect(answer.getByText(tr(locale, 'assistant', 'message.sources'), { exact: true })).toBeVisible();
    await page.mouse.move(0, 0);
    await page.waitForTimeout(800);
  };
}

const SHOTS: Shot[] = [
  // Platform
  // The sign-in hero draws its trace once (about 1.5 s); capture it complete.
  { name: 'login-ar-light', role: 'admin', locale: 'ar', theme: 'light', path: () => '/login', prepare: (page) => page.waitForTimeout(1800) },
  { name: 'home-ar-light', role: 'admin', locale: 'ar', theme: 'light', path: () => '/' },
  { name: 'home-en-light', role: 'admin', locale: 'en', theme: 'light', path: () => '/' },
  { name: 'home-ar-dark', role: 'admin', locale: 'ar', theme: 'dark', path: () => '/' },
  // Discovery
  { name: 'discovery-overview-ar-light', role: 'data_steward', locale: 'ar', theme: 'light', path: () => '/m/discovery' },
  {
    name: 'discovery-source-ar-light',
    role: 'data_steward',
    locale: 'ar',
    theme: 'light',
    path: (ids) => `/m/discovery/sources/${ids.rawabi}`,
  },
  {
    name: 'discovery-source-connection-ar-light',
    role: 'data_steward',
    locale: 'ar',
    theme: 'light',
    path: (ids) => `/m/discovery/sources/${ids.rawabi}?tab=connection`,
  },
  {
    name: 'discovery-source-access-en-light',
    role: 'data_steward',
    locale: 'en',
    theme: 'light',
    path: (ids) => `/m/discovery/sources/${ids.rawabi}?tab=access`,
  },
  {
    name: 'discovery-map-ar-light',
    role: 'privacy_officer',
    locale: 'ar',
    theme: 'light',
    path: (ids) => `/m/discovery/map?source=${ids.rawabi}`,
    prepare: graphReady,
  },
  {
    name: 'discovery-map-en-dark',
    role: 'privacy_officer',
    locale: 'en',
    theme: 'dark',
    path: (ids) => `/m/discovery/map?source=${ids.rawabi}`,
    prepare: scrollToCanvas,
  },
  {
    name: 'discovery-map-focus-en-light',
    role: 'privacy_officer',
    locale: 'en',
    theme: 'light',
    path: (ids) => `/m/discovery/map?source=${ids.rawabi}&focus=${ids.tables['crm.customers']}`,
    prepare: scrollToCanvas,
  },
  {
    name: 'discovery-map-trace-en-light',
    role: 'privacy_officer',
    locale: 'en',
    theme: 'light',
    path: (ids) => `/m/discovery/map?source=${ids.rawabi}&trace=${ids.columns['crm.customers.national_id']}`,
    prepare: scrollToCanvas,
  },
  {
    name: 'discovery-map-path-ar-light',
    role: 'privacy_officer',
    locale: 'ar',
    theme: 'light',
    path: (ids) =>
      `/m/discovery/map?source=${ids.rawabi}&path=${ids.tables['support.ticket_messages']},${ids.tables['hr.employees']}`,
    prepare: scrollToCanvas,
  },
  {
    name: 'discovery-column-misleading-ar-light',
    role: 'privacy_officer',
    locale: 'ar',
    theme: 'light',
    path: (ids) => `/m/discovery/catalog?source_id=${ids.rawabi}&q=ref_code&column_id=${ids.columns['sales.returns.ref_code']}`,
  },
  {
    name: 'discovery-column-cryptic-en-light',
    role: 'privacy_officer',
    locale: 'en',
    theme: 'light',
    path: (ids) => `/m/discovery/catalog?source_id=${ids.rawabi}&q=col_0&column_id=${ids.columns['legacy.tmp_import_2019.col_04']}`,
  },
  {
    name: 'discovery-column-uncertain-ar-light',
    role: 'data_steward',
    locale: 'ar',
    theme: 'light',
    path: (ids) => `/m/discovery/catalog?source_id=${ids.rawabi}&q=fld_a7&column_id=${ids.columns['legacy.pos_card_log.fld_a7']}`,
  },
  { name: 'discovery-catalog-ar-dark', role: 'data_steward', locale: 'ar', theme: 'dark', path: (ids) => `/m/discovery/catalog?source_id=${ids.rawabi}` },
  { name: 'discovery-review-ar-light', role: 'data_steward', locale: 'ar', theme: 'light', path: () => '/m/discovery/review' },
  { name: 'discovery-value-ar-light', role: 'data_steward', locale: 'ar', theme: 'light', path: () => '/m/discovery/value' },
  { name: 'discovery-value-en-light', role: 'data_steward', locale: 'en', theme: 'light', path: () => '/m/discovery/value' },
  { name: 'discovery-domains-ar-light', role: 'data_steward', locale: 'ar', theme: 'light', path: () => '/m/discovery/domains' },
  { name: 'discovery-evaluation-en-light', role: 'data_steward', locale: 'en', theme: 'light', path: () => '/m/discovery/evaluation' },
  // Risk
  { name: 'risk-overview-ar-light', role: 'privacy_officer', locale: 'ar', theme: 'light', path: () => '/m/risk' },
  { name: 'risk-overview-en-dark', role: 'privacy_officer', locale: 'en', theme: 'dark', path: () => '/m/risk' },
  {
    name: 'risk-flow-missing-facts-ar-light',
    role: 'privacy_officer',
    locale: 'ar',
    theme: 'light',
    path: (ids) => `/m/risk/activities/${ids.activities['rawabi-loyalty-analytics']}?tab=flow`,
    prepare: fitFlow,
  },
  {
    name: 'risk-flow-transfers-en-light',
    role: 'privacy_officer',
    locale: 'en',
    theme: 'light',
    path: (ids) => `/m/risk/activities/${ids.activities['rawabi-app-personalisation']}?tab=flow`,
    prepare: fitFlow,
  },
  {
    name: 'risk-stale-after-reclassification-ar-light',
    role: 'privacy_officer',
    locale: 'ar',
    theme: 'light',
    path: (ids) => `/m/risk/assessments/${ids.assessments['rawabi-support-tickets']}`,
  },
  {
    name: 'risk-blocked-missing-facts-ar-light',
    role: 'product_manager',
    locale: 'ar',
    theme: 'light',
    path: (ids) => `/m/risk/assessments/${ids.assessments['rawabi-loyalty-analytics']}?tab=completeness`,
  },
  {
    name: 'risk-before-after-safeguards-en-light',
    role: 'privacy_officer',
    locale: 'en',
    theme: 'light',
    path: (ids) => `/m/risk/assessments/${ids.assessments['rawabi-app-personalisation']}?tab=steps`,
    prepare: stepChart,
  },
  {
    name: 'risk-steps-ar-light',
    role: 'privacy_officer',
    locale: 'ar',
    theme: 'light',
    path: (ids) => `/m/risk/assessments/${ids.assessments['rawabi-app-personalisation']}?tab=steps`,
    prepare: stepChart,
  },
  { name: 'risk-actions-ar-light', role: 'privacy_officer', locale: 'ar', theme: 'light', path: () => '/m/risk/actions' },
  // Notes and the assistant (read-only shots)
  { name: 'notes-ar-light', role: 'privacy_officer', locale: 'ar', theme: 'light', path: () => '/notes' },
  { name: 'assistant-help-en-light', role: 'privacy_officer', locale: 'en', theme: 'light', path: () => '/m/assistant/help' },
  // Platform administration and audit
  {
    name: 'audit-ar-light',
    role: 'auditor',
    locale: 'ar',
    theme: 'light',
    path: () => '/admin/audit',
    prepare: async (page) => {
      await page.locator('select').first().selectOption('risk');
      await page.getByRole('button', { name: /تطبيق التصفية|Apply filters/ }).click();
      await settle(page);
    },
  },
  { name: 'settings-en-light', role: 'admin', locale: 'en', theme: 'light', path: () => '/admin/settings' },
  // Shots that create records and remove them afterwards (last, so no other shot shows them)
  {
    name: 'assistant-fallback-en-light',
    role: 'privacy_officer',
    locale: 'en',
    theme: 'light',
    path: () => '/m/assistant',
    prepare: async (page, context) => {
      // The deterministic engine, as the API offers it (`mode: fallback`): no model is called.
      await page.route('**/api/m/assistant/chat', async (route) => {
        const body = JSON.parse(route.request().postData() ?? '{}') as Record<string, unknown>;
        await route.continue({ postData: JSON.stringify({ ...body, mode: 'fallback' }) });
      });
      await ask('en', 'Why is loyalty analytics high risk, and what is missing before approval?')(page, context);
    },
    cleanup: (context) => deleteNewConversations(context, knownConversations),
  },
  {
    name: 'assistant-answer-ar-light',
    role: 'privacy_officer',
    locale: 'ar',
    theme: 'light',
    ai: true,
    path: () => '/m/assistant',
    prepare: ask('ar', 'أين نحتفظ بأرقام الهوية الوطنية؟'),
    cleanup: (context) => deleteNewConversations(context, knownConversations),
  },
  {
    name: 'notes-ai-draft-en-light',
    role: 'privacy_officer',
    locale: 'en',
    theme: 'light',
    ai: true,
    path: (ids) => `/m/discovery/catalog?table_id=${ids.tables['crm.customers']}`,
    prepare: async (page) => {
      const notes = page.getByRole('region', { name: tr('en', 'notes', 'panel.title'), exact: true }).first();
      await notes.scrollIntoViewIfNeeded();
      const response = page.waitForResponse((r) => r.url().endsWith('/api/notes/draft') && r.request().method() === 'POST', {
        timeout: 180_000,
      });
      await notes.getByRole('button', { name: tr('en', 'notes', 'ai.draft') }).click();
      const answer = await response;
      expect(answer.status()).toBe(201);
      draftedNote = ((await answer.json()) as { note: { id: string } }).note.id;
      const card = notes.getByRole('article', { name: tr('en', 'notes', 'note.ai_suggestion_short') });
      await expect(card).toBeVisible();
      // Let the "drafted" toast go, so it does not cover the thread.
      await page
        .getByText(tr('en', 'notes', 'ai.drafted'))
        .waitFor({ state: 'hidden', timeout: 20_000 })
        .catch(() => undefined);
      await card.evaluate((el) => {
        const top = el.getBoundingClientRect().top + window.scrollY - 220;
        window.scrollTo({ top: Math.max(0, top), behavior: 'instant' });
      });
      await page.mouse.move(0, 0);
      await page.waitForTimeout(800);
    },
    cleanup: async (context) => {
      if (draftedNote) await context.request.delete(`/api/notes/${draftedNote}`, { headers: HEADERS });
      draftedNote = null;
    },
  },
];

let ids: Ids;

test.beforeAll(async ({ browser }) => {
  const { context } = await signedIn(browser, 'admin');
  ids = await resolveIds(context);
  await context.close();
});

test.afterAll(async ({ browser }) => {
  await resetPreferences(browser);
});

for (const shot of SHOTS) {
  test(shot.name, async ({ browser }) => {
    test.skip(!!shot.ai && SKIP_AI, 'MIZAN_SKIP_AI=1: the local model is not called');
    test.setTimeout(shot.ai || shot.cleanup ? 300_000 : 90_000);
    const { context, page } = await signedIn(browser, shot.role, shot.locale, shot.theme);
    try {
      if (shot.path(ids) === '/login') {
        await context.clearCookies();
      }
      await page.goto(shot.path(ids));
      await settle(page);
      if (shot.prepare) await shot.prepare(page, context);
      await page.screenshot({ path: resolve(OUT, `${shot.name}.png`), fullPage: shot.fullPage ?? false });
    } finally {
      if (shot.cleanup) await shot.cleanup(context);
      await context.close();
    }
  });
}
