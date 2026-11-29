/**
 * Discovery's exploration screens on the seeded demo (Rawabi Retail): the data map's deep links
 * (focus on a table or a column, join path, linkability trace), a read-only viewer on the map, and
 * the source's "How Athar reads it" view (no secret on the page).
 *
 *   npx playwright test --project=ui tests/explore-ui.spec.ts
 */
import { expect, test, type Locator, type Page } from '@playwright/test';
import { api, resetPreferences, settle, signedIn } from './session';
import { envValue, escapeRegExp, rawabiIds, tableLabel, tr, trackErrors, type RawabiIds } from './support';

interface PathHop {
  edge_id: string;
  start_table_id: string;
  end_table_id: string;
  key_table_id: string;
  key_columns: string[];
  ref_table_id: string;
  ref_columns: string[];
  declared: boolean;
  forward: boolean;
}
type Tier = 'direct' | 'value_match' | 'indirect';
interface Linkability {
  matched_by_value: boolean;
  direct: { table_id: string }[];
  value_match: { table_id: string }[];
  indirect: { table_id: string }[];
  totals: Record<Tier, { tables: number; personal: number; sensitive: number }>;
}

let ids: RawabiIds;

test.beforeAll(async ({ browser }) => {
  const { context } = await signedIn(browser, 'privacy_officer', 'en');
  ids = await rawabiIds(context);
  await context.close();
});

test.afterAll(async ({ browser }) => {
  await resetPreferences(browser);
});

function nameOf(id: string): string {
  const node = ids.map.nodes.find((n) => n.id === id);
  return node ? tableLabel(node) : '—';
}

/** The value next to a label in a description list (`<dt>label</dt><dd>value</dd>`). */
function dd(scope: Locator, label: string): Locator {
  return scope.locator(`xpath=.//dt[normalize-space(.)=${JSON.stringify(label)}]/following-sibling::dd[1]`);
}

/** The map's side panel for a table: its heading is the table name (h2, monospace). */
function tableHeading(page: Page, label: string): Locator {
  return page.getByRole('heading', { level: 2, name: new RegExp(`^${escapeRegExp(label)}`) });
}

async function waitForMap(page: Page): Promise<void> {
  await settle(page);
  // The canvas is laid out in a worker; the side panel renders once the map has loaded.
  await expect(page.locator('.graph-canvas .react-flow').first()).toBeVisible();
}

test.describe('data map', () => {
  test('?focus=<table> opens the crm.customers panel with its notes', async ({ browser }) => {
    const { context, page } = await signedIn(browser, 'privacy_officer', 'en');
    const errors = trackErrors(page);
    const thread = await api<{ notes: unknown[] }>(context, `/notes/thread?ref=${encodeURIComponent(`discovery:table:${ids.customers}`)}`);
    await page.goto(`/m/discovery/map?focus=${ids.customers}`);
    await waitForMap(page);

    await expect(tableHeading(page, 'crm.customers')).toBeVisible();
    // The table's card on the canvas is drawn and selected.
    await expect(page.locator(`.react-flow__node[data-id="${ids.customers}"]`)).toBeVisible();
    // Facts from the map payload and a link to the catalog's table view.
    const node = ids.map.nodes.find((n) => n.id === ids.customers)!;
    await expect(dd(page.locator('main'), tr('en', 'discovery', 'map.stat_columns'))).toHaveText(String(node.column_count));
    await expect(page.getByRole('link', { name: tr('en', 'discovery', 'map.open_catalog') })).toHaveAttribute(
      'href',
      new RegExp(`table_id=${ids.customers}`),
    );

    // The notes section of the panel, with the thread's count.
    const notes = page.locator(`#map-notes-${ids.customers}`);
    await expect(notes.getByRole('heading', { level: 3, name: tr('en', 'notes', 'panel.title'), exact: true })).toBeVisible();
    const count = thread.notes.length;
    await expect(notes.getByText(tr('en', 'notes', 'panel.count', { count, formatted: count }), { exact: true })).toBeVisible();
    await expect(notes.locator('article')).toHaveCount(count);
    // A privacy officer may write here.
    await expect(notes.getByRole('textbox', { name: tr('en', 'notes', 'composer.label') })).toBeVisible();

    expect(errors, 'uncaught page errors').toEqual([]);
    await context.close();
  });

  test('?focus=<column> focuses the column\'s table and highlights the column', async ({ browser }) => {
    const { context, page } = await signedIn(browser, 'privacy_officer', 'en');
    const errors = trackErrors(page);
    await page.goto(`/m/discovery/map?focus=${ids.nationalId}`);
    await waitForMap(page);

    await expect(page).toHaveURL(new RegExp(`[?&]focus=${ids.customers}(&|$)`));
    await expect(tableHeading(page, 'crm.customers')).toBeVisible();
    const highlighted = page.locator('li.bg-info-soft');
    await expect(highlighted).toHaveCount(1);
    await expect(highlighted).toContainText('national_id');

    expect(errors, 'uncaught page errors').toEqual([]);
    await context.close();
  });

  test('?path=<customers>,<orders> shows the join path with its hops', async ({ browser }) => {
    const { context, page } = await signedIn(browser, 'privacy_officer', 'en');
    const errors = trackErrors(page);
    const path = await api<{ found: boolean; hops: PathHop[] }>(
      context,
      `/m/discovery/map/path?from_table_id=${ids.customers}&to_table_id=${ids.orders}`,
    );
    expect(path.found, 'the API finds a path between crm.customers and sales.orders').toBe(true);
    await page.goto(`/m/discovery/map?path=${ids.customers},${ids.orders}`);
    await waitForMap(page);

    await expect(page.getByRole('heading', { level: 2, name: tr('en', 'discovery', 'map.path_title') })).toBeVisible();
    await expect(page.getByRole('radio', { name: tr('en', 'discovery', 'map.mode_path') })).toBeChecked();
    await expect(page.locator('label').filter({ hasText: /^\s*From/ }).locator('select')).toHaveValue(ids.customers);
    await expect(page.locator('label').filter({ hasText: /^\s*To/ }).locator('select')).toHaveValue(ids.orders);

    const n = path.hops.length;
    await expect(page.getByText(tr('en', 'discovery', 'map.path_summary', { count: n, formatted: n }), { exact: true })).toBeVisible();
    const hops = page.locator('ol').filter({ has: page.locator('code') }).locator(':scope > li');
    await expect(hops).toHaveCount(n);
    for (const [i, hop] of path.hops.entries()) {
      const row = hops.nth(i);
      await expect(row).toContainText(`${nameOf(hop.start_table_id)} → ${nameOf(hop.end_table_id)}`);
      await expect(row.locator('code')).toContainText(`${nameOf(hop.key_table_id)}.${hop.key_columns.join(', ')}`);
      await expect(row.locator('code')).toContainText(`→ ${nameOf(hop.ref_table_id)}.${hop.ref_columns.join(', ')}`);
      if (hop.declared) await expect(row).toContainText(tr('en', 'discovery', 'map.edge_declared'));
      await expect(row).toContainText(tr('en', 'discovery', hop.forward ? 'map.hop_forward' : 'map.hop_reverse'));
    }

    expect(errors, 'uncaught page errors').toEqual([]);
    await context.close();
  });

  test('?trace=<national_id> shows the three linkability tiers with the API totals', async ({ browser }) => {
    const { context, page } = await signedIn(browser, 'privacy_officer', 'en');
    const errors = trackErrors(page);
    const trace = await api<Linkability>(context, `/m/discovery/map/linkability?column_id=${ids.nationalId}`);
    await page.goto(`/m/discovery/map?trace=${ids.nationalId}`);
    await waitForMap(page);

    await expect(page.getByRole('heading', { level: 2, name: tr('en', 'discovery', 'map.trace_title') })).toBeVisible();
    await expect(page.getByRole('radio', { name: tr('en', 'discovery', 'map.mode_trace') })).toBeChecked();
    await expect(page.getByText(/crm\.customers\.national_id/).first()).toBeVisible();

    for (const tier of ['direct', 'value_match', 'indirect'] as Tier[]) {
      const totals = trace.totals[tier];
      const title = tr('en', 'discovery', `map.tier_${tier}_title`, { count: totals.tables, formatted: totals.tables });
      const card = page.locator('li').filter({ has: page.getByText(title, { exact: true }) });
      await expect(card).toHaveCount(1);
      await expect(card).toContainText(
        tr('en', 'discovery', 'map.tier_columns', { personal: totals.personal, sensitive: totals.sensitive }),
      );
      // Each non-empty tier lists its tables as buttons that focus them on the map.
      if (trace[tier].length) {
        const list = page.locator('section').filter({ has: page.getByRole('heading', { name: tr('en', 'discovery', `map.tier_${tier}_list`) }) });
        await expect(list.getByRole('button')).toHaveCount(trace[tier].length);
      }
    }
    const reach = {
      tables: trace.totals.direct.tables + trace.totals.value_match.tables,
      personal: trace.totals.direct.personal + trace.totals.value_match.personal,
    };
    await expect(page.getByText(tr('en', 'discovery', 'map.trace_meaning_title'), { exact: true })).toBeVisible();
    await expect(page.getByText(tr('en', 'discovery', 'map.trace_meaning_body', reach), { exact: true })).toBeVisible();

    expect(errors, 'uncaught page errors').toEqual([]);
    await context.close();
  });

  test('a viewer (auditor) opens the map in Arabic: right to left, canvas left to right, notes read-only', async ({ browser }) => {
    const { context, page } = await signedIn(browser, 'auditor', 'ar');
    const errors = trackErrors(page);
    await page.goto(`/m/discovery/map?focus=${ids.customers}`);
    await waitForMap(page);

    await expect(page.locator('html')).toHaveAttribute('dir', 'rtl');
    await expect(page.getByRole('heading', { level: 1, name: tr('ar', 'discovery', 'map.title') })).toBeVisible();
    await expect(page.locator('.graph-canvas').first()).toHaveAttribute('dir', 'ltr');
    await expect(tableHeading(page, 'crm.customers')).toBeVisible();
    const notes = page.locator(`#map-notes-${ids.customers}`);
    await expect(notes.getByRole('heading', { level: 3, name: tr('ar', 'notes', 'panel.title'), exact: true })).toBeVisible();
    await expect(notes.getByRole('textbox')).toHaveCount(0);
    await expect(notes.getByRole('button', { name: tr('ar', 'notes', 'ai.draft') })).toHaveCount(0);

    // The join path, in Arabic.
    const path = await api<{ hops: PathHop[] }>(context, `/m/discovery/map/path?from_table_id=${ids.customers}&to_table_id=${ids.orders}`);
    await page.goto(`/m/discovery/map?path=${ids.customers},${ids.orders}`);
    await waitForMap(page);
    await expect(page.getByRole('heading', { level: 2, name: tr('ar', 'discovery', 'map.path_title') })).toBeVisible();
    const n = path.hops.length;
    await expect(page.getByText(tr('ar', 'discovery', 'map.path_summary', { count: n, formatted: n }), { exact: true })).toBeVisible();

    expect(errors, 'uncaught page errors').toEqual([]);
    await context.close();
  });
});

test.describe('connection view', () => {
  const POSTGRES_URL_WITH_CREDENTIALS = /postgres(?:ql)?(?:\+\w+)?:\/\/[^\s"'<>/@]+:[^\s"'<>/@]+@/i;

  test('the Rawabi source shows the read-only pipeline and never a secret', async ({ browser }) => {
    const { context, page } = await signedIn(browser, 'data_steward', 'en');
    const errors = trackErrors(page);
    type Facts = { connector: { role: string | null; check_ok: boolean; read_only_verified: boolean; can_write: boolean; read_only_session: boolean } };
    const facts = await api<Facts>(context, `/m/discovery/sources/${ids.source}/connection`);
    expect(facts.connector.check_ok && facts.connector.read_only_verified && !facts.connector.can_write, 'seeded connection is verified read-only').toBe(true);

    await page.goto(`/m/discovery/sources/${ids.source}?tab=connection`);
    await settle(page);
    await expect(page.getByRole('tab', { name: tr('en', 'discovery', 'detail.tab_connection') })).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByRole('heading', { name: tr('en', 'discovery', 'conn.title') })).toBeVisible();

    // Six stages, from the database to Risk, the connector selected by default.
    const stages = page.getByRole('tablist', { name: tr('en', 'discovery', 'conn.pipeline_label') }).getByRole('tab');
    const titles = ['source', 'connector', 'read', 'classify', 'catalog', 'risk'].map((k) => tr('en', 'discovery', `conn.stage_${k}`));
    await expect(stages).toHaveCount(titles.length);
    for (const [i, title] of titles.entries()) await expect(stages.nth(i)).toContainText(title);
    const connector = stages.nth(1);
    await expect(connector).toHaveAttribute('aria-selected', 'true');
    await expect(connector).toContainText(tr('en', 'discovery', 'conn.status_read_only'));
    if (facts.connector.role) await expect(connector).toContainText(tr('en', 'discovery', 'conn.stage_connector_caption', { role: facts.connector.role }));

    // The connector's facts: read-only verified and forced read-only sessions.
    const panel = page.locator('#conn-panel');
    await expect(dd(panel, tr('en', 'discovery', 'conn.f_verified'))).toHaveText(tr('en', 'discovery', 'conn.yes'));
    await expect(dd(panel, tr('en', 'discovery', 'conn.f_session_ro'))).toHaveText(tr('en', 'discovery', facts.connector.read_only_session ? 'conn.yes' : 'conn.no'));

    // Every stage opens its own explanation.
    for (const [i, title] of titles.entries()) {
      await stages.nth(i).click();
      await expect(stages.nth(i)).toHaveAttribute('aria-selected', 'true');
      await expect(panel.getByRole('heading', { level: 3 }).first()).toHaveText(title);
    }

    // No secret anywhere: no password field, no "password=", no URL with credentials, not the reader's password.
    const html = await page.content();
    await expect(page.locator('input[type="password"]')).toHaveCount(0);
    expect(html).not.toMatch(/password\s*=/i);
    expect(html).not.toMatch(POSTGRES_URL_WITH_CREDENTIALS);
    const factsText = JSON.stringify(facts);
    expect(factsText).not.toMatch(/"password"\s*:/i);
    const reader = envValue('TARGET_DB_READER_PASSWORD');
    if (reader) {
      expect(html.includes(reader), 'the reader password is rendered on the page').toBe(false);
      expect(factsText.includes(reader), 'the reader password is in the connection facts').toBe(false);
    }

    expect(errors, 'uncaught page errors').toEqual([]);
    await context.close();
  });

  test('in Arabic the view reads right to left with the read-only status', async ({ browser }) => {
    const { context, page } = await signedIn(browser, 'data_steward', 'ar');
    const errors = trackErrors(page);
    await page.goto(`/m/discovery/sources/${ids.source}?tab=connection`);
    await settle(page);
    await expect(page.locator('html')).toHaveAttribute('dir', 'rtl');
    await expect(page.getByRole('tab', { name: tr('ar', 'discovery', 'detail.tab_connection') })).toHaveAttribute('aria-selected', 'true');
    const stages = page.getByRole('tablist', { name: tr('ar', 'discovery', 'conn.pipeline_label') }).getByRole('tab');
    await expect(stages).toHaveCount(6);
    await expect(stages.nth(1)).toContainText(tr('ar', 'discovery', 'conn.stage_connector'));
    await expect(stages.nth(1)).toContainText(tr('ar', 'discovery', 'conn.status_read_only'));
    await expect(page.locator('input[type="password"]')).toHaveCount(0);
    expect(errors, 'uncaught page errors').toEqual([]);
    await context.close();
  });
});
