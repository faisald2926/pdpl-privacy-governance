/**
 * Risk's visuals on the seeded demo: an activity's data-flow map (stage columns, selecting a node,
 * the link from a catalog element to Discovery's data map), the before/after step walk of App
 * personalisation, and the mitigation action board (board and list).
 *
 *   npx playwright test --project=ui tests/risk-visuals-ui.spec.ts
 */
import { expect, test, type Page } from '@playwright/test';
import { api, resetPreferences, settle, signedIn, type Locale } from './session';
import { SKIP_AI, escapeRegExp, tr, trackErrors } from './support';

type L10n = { en: string; ar: string };
type Level = 'low' | 'medium' | 'high' | 'very_high';

interface Activity {
  id: string;
  key: string;
  name: L10n;
  assessment: { id: string };
}
interface FlowElement {
  id: string;
  table: string | null;
  column: string | null;
  catalog_element_id: string | null;
}
interface Flow {
  name: L10n;
  nodes: { id: string; stage: string; kind: string; elements: FlowElement[] }[];
}
interface Step {
  kind: 'inherent' | 'evidenced' | 'residual' | 'planned' | 'projected';
  level: Level;
  title: L10n | null;
  rule_id: string | null;
}
interface Steps {
  steps: Step[];
  inherent_level: Level;
  residual_level: Level;
  consistent: boolean;
}
type MitigationState = 'planned' | 'in_progress' | 'implemented';
interface Board {
  items: { id: string; title: L10n; status: MitigationState; activity_name: L10n }[];
  uncovered: { risk_title: L10n; activity_name: L10n }[];
  counts: Record<MitigationState | 'overdue' | 'unevidenced' | 'uncovered', number>;
}

const STAGES = ['subjects', 'sources', 'data', 'systems', 'purpose', 'recipients', 'countries', 'retention'];
const STATES: MitigationState[] = ['planned', 'in_progress', 'implemented'];

let activities: Activity[];

test.beforeAll(async ({ browser }) => {
  const { context } = await signedIn(browser, 'privacy_officer', 'en');
  activities = (await api<{ items: Activity[] }>(context, '/m/risk/activities?page_size=100')).items;
  await context.close();
});

test.afterAll(async ({ browser }) => {
  await resetPreferences(browser);
});

function activity(key: string): Activity {
  const found = activities.find((a) => a.key === key);
  if (!found) throw new Error(`seeded activity ${key} not found`);
  return found;
}

/** The flow canvas has been laid out: one header per stage column. */
async function waitForFlow(page: Page, stages: number): Promise<void> {
  await settle(page);
  await expect(page.locator('.risk-flow .react-flow__node[data-id^="stage:"]')).toHaveCount(stages, { timeout: 30_000 });
}

test.describe('data-flow map', () => {
  test('stage columns, a selected node in the side panel and its "Show on the data map" link', async ({ browser }) => {
    const { context, page } = await signedIn(browser, 'privacy_officer', 'en');
    const errors = trackErrors(page);
    const app = activity('rawabi-app-personalisation');
    const flow = await api<Flow>(context, `/m/risk/activities/${app.id}/flow`);
    const stages = STAGES.filter((s) => flow.nodes.some((n) => n.stage === s));
    const target = flow.nodes.find((n) => n.elements.some((e) => e.catalog_element_id));
    expect(target, 'a flow node with a catalog element').toBeTruthy();
    const element = target!.elements.find((e) => e.catalog_element_id)!;

    await page.goto(`/m/risk/activities/${app.id}?tab=flow`);
    await waitForFlow(page, stages.length);
    await expect(page.getByRole('tab', { name: tr('en', 'risk', 'activity.tabs.flow') })).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByLabel(tr('en', 'risk', 'flow.canvas_label', { name: flow.name.en })).first()).toBeVisible();
    for (const stage of stages) {
      await expect(page.locator('.risk-flow .react-flow__node[data-id="stage:' + stage + '"]')).toHaveText(
        new RegExp(`${escapeRegExp(tr('en', 'risk', `flow.stage.${stage}`))}$`),
      );
    }
    await expect(page.locator('.risk-flow .react-flow__node:not([data-id^="stage:"])')).toHaveCount(flow.nodes.length);
    await expect(page.getByText(tr('en', 'risk', 'flow.details_hint'))).toBeVisible();

    // Select the node: click its header (the card's rows hold links), then move the pointer away.
    const card = page.locator(`.risk-flow .react-flow__node[data-id="${target!.id}"]`);
    await card.click({ position: { x: 14, y: 10 } });
    await page.mouse.move(2, 2);
    await expect(page).toHaveURL(new RegExp(`[?&]focus=${escapeRegExp(encodeURIComponent(target!.id))}(&|$)`));
    const details = page.getByRole('region', { name: tr('en', 'risk', 'flow.details_pinned') });
    await expect(details).toBeVisible();
    await expect(details).toContainText(`${element.table}.${element.column}`);
    const mapLink = details.getByRole('link', { name: tr('en', 'risk', 'catalog_link.show_on_map') }).first();
    await expect(mapLink).toHaveAttribute('href', `/m/discovery/map?focus=${element.catalog_element_id}`);
    expect((await mapLink.getAttribute('href'))!.startsWith('/m/discovery/map?focus=')).toBe(true);
    // The card on the canvas carries the same link.
    await expect(card.getByRole('link', { name: tr('en', 'risk', 'catalog_link.show_on_map') }).first()).toHaveAttribute(
      'href',
      /^\/m\/discovery\/map\?focus=/,
    );

    expect(errors, 'uncaught page errors').toEqual([]);
    await context.close();
  });

  test('following "Show on the data map" from a deep-linked node opens the map on the element\'s table', async ({ browser }) => {
    const { context, page } = await signedIn(browser, 'privacy_officer', 'en');
    const errors = trackErrors(page);
    const app = activity('rawabi-app-personalisation');
    const flow = await api<Flow>(context, `/m/risk/activities/${app.id}/flow`);
    const stages = STAGES.filter((s) => flow.nodes.some((n) => n.stage === s));
    const target = flow.nodes.find((n) => n.elements.some((e) => e.catalog_element_id))!;
    const element = target.elements.find((e) => e.catalog_element_id)!;

    await page.goto(`/m/risk/activities/${app.id}?tab=flow&focus=${encodeURIComponent(target.id)}`);
    await waitForFlow(page, stages.length);
    const details = page.getByRole('region', { name: tr('en', 'risk', 'flow.details_pinned') });
    await details.getByRole('link', { name: tr('en', 'risk', 'catalog_link.show_on_map') }).first().click();
    await expect(page).toHaveURL(/\/m\/discovery\/map\?focus=[0-9a-f-]{36}$/);
    await settle(page);
    await expect(page.getByRole('heading', { level: 2, name: new RegExp(`^${escapeRegExp(element.table ?? '')}`) })).toBeVisible();

    expect(errors, 'uncaught page errors').toEqual([]);
    await context.close();
  });

  test('after a node is clicked on the canvas, its links still open their own target', async ({ browser }) => {
    // Regression: clicking a flow node and then following "Show on the data map" used to open
    // /m/discovery/map?tab=flow&focus=data%3Acontact, because the activity page wrote its focus onto
    // the page the link had just opened.
    const { context, page } = await signedIn(browser, 'privacy_officer', 'en');
    const app = activity('rawabi-app-personalisation');
    const flow = await api<Flow>(context, `/m/risk/activities/${app.id}/flow`);
    const stages = STAGES.filter((s) => flow.nodes.some((n) => n.stage === s));
    const target = flow.nodes.find((n) => n.elements.some((e) => e.catalog_element_id))!;
    const element = target.elements.find((e) => e.catalog_element_id)!;

    await page.goto(`/m/risk/activities/${app.id}?tab=flow`);
    await waitForFlow(page, stages.length);
    await page.locator(`.risk-flow .react-flow__node[data-id="${target.id}"]`).click({ position: { x: 14, y: 10 } });
    await page.mouse.move(2, 2);
    const details = page.getByRole('region', { name: tr('en', 'risk', 'flow.details_pinned') });
    await details.getByRole('link', { name: tr('en', 'risk', 'catalog_link.show_on_map') }).first().click();
    await expect(page).toHaveURL(/\/m\/discovery\/map\?/);
    await page.waitForTimeout(1500);
    // The map resolves the column (focus=<column id>) to its table; the activity's own query is gone.
    expect(element.catalog_element_id).toBeTruthy();
    expect(new URL(page.url()).search, 'the map keeps the link\'s own query').toMatch(/^\?focus=[0-9a-f-]{36}$/);

    // The same link inside the node's card (a click there also selects the node).
    await page.goto(`/m/risk/activities/${app.id}?tab=flow`);
    await waitForFlow(page, stages.length);
    await page.locator(`.risk-flow .react-flow__node[data-id="${target.id}"] a[href^="/m/discovery/map"]`).first().click();
    await expect(page).toHaveURL(/\/m\/discovery\/map\?/);
    await page.waitForTimeout(1500);
    expect(new URL(page.url()).search, 'the card link keeps its own query').toMatch(/^\?focus=[0-9a-f-]{36}$/);
    await context.close();
  });

  test('a deep-linked node in Arabic: the canvas stays left to right, the panel reads right to left', async ({ browser }) => {
    const { context, page } = await signedIn(browser, 'privacy_officer', 'ar');
    const errors = trackErrors(page);
    const app = activity('rawabi-app-personalisation');
    const flow = await api<Flow>(context, `/m/risk/activities/${app.id}/flow`);
    const stages = STAGES.filter((s) => flow.nodes.some((n) => n.stage === s));
    const target = flow.nodes.find((n) => n.elements.some((e) => e.catalog_element_id))!;

    await page.goto(`/m/risk/activities/${app.id}?tab=flow&focus=${encodeURIComponent(target.id)}`);
    await waitForFlow(page, stages.length);
    await expect(page.locator('html')).toHaveAttribute('dir', 'rtl');
    await expect(page.locator('.risk-flow')).toHaveAttribute('dir', 'ltr');
    await expect(page.locator('.risk-flow .react-flow__node[data-id="stage:subjects"]')).toContainText(tr('ar', 'risk', 'flow.stage.subjects'));
    const details = page.getByRole('region', { name: tr('ar', 'risk', 'flow.details_pinned') });
    await expect(details).toBeVisible();
    await expect(details).toHaveAttribute('dir', 'rtl');
    await expect(details.getByRole('link', { name: tr('ar', 'risk', 'catalog_link.show_on_map') }).first()).toHaveAttribute(
      'href',
      /^\/m\/discovery\/map\?focus=/,
    );
    expect(errors, 'uncaught page errors').toEqual([]);
    await context.close();
  });
});

test.describe('before / after', () => {
  function title(step: Step, locale: Locale): string {
    if (step.kind === 'inherent' || step.kind === 'residual' || step.kind === 'projected') return tr(locale, 'risk', `steps.kind.${step.kind}`);
    return step.title?.[locale] || step.rule_id || '';
  }

  for (const locale of ['en', 'ar'] as Locale[]) {
    test(`App personalisation walks from inherent through evidenced safeguards to the stored residual (${locale})`, async ({ browser }) => {
      const { context, page } = await signedIn(browser, 'privacy_officer', locale);
      const errors = trackErrors(page);
      // The assessment page also asks for its explanation (risk.explain, a local model call);
      // MIZAN_SKIP_AI=1 keeps the shared GPU out of it. The steps tab does not use it.
      if (SKIP_AI) await page.route('**/api/m/risk/assessments/*/explain', (route) => route.abort());
      const assessment = activity('rawabi-app-personalisation').assessment.id;
      const walk = await api<Steps>(context, `/m/risk/assessments/${assessment}/steps`);
      const detail = await api<{ summary: { residual_level: Level; inherent_level: Level } }>(context, `/m/risk/assessments/${assessment}`);

      // The API walk itself: inherent first, residual after the evidenced steps, at the stored level.
      const kinds = walk.steps.map((s) => s.kind);
      const residualAt = kinds.indexOf('residual');
      expect(kinds[0]).toBe('inherent');
      expect(residualAt).toBeGreaterThan(0);
      expect(kinds.slice(1, residualAt).every((k) => k === 'evidenced'), 'only evidenced steps before the residual').toBe(true);
      expect(residualAt, 'App personalisation has evidenced safeguards').toBeGreaterThan(1);
      expect(walk.consistent).toBe(true);
      expect(walk.steps[0].level).toBe(detail.summary.inherent_level);
      expect(walk.steps[residualAt].level).toBe(detail.summary.residual_level);
      expect(walk.steps[residualAt - 1].level, 'the last evidenced step ends at the residual level').toBe(detail.summary.residual_level);

      await page.goto(`/m/risk/assessments/${assessment}?tab=steps`);
      await settle(page);
      if (locale === 'ar') await expect(page.locator('html')).toHaveAttribute('dir', 'rtl');
      await expect(page.getByRole('tab', { name: new RegExp(`^${escapeRegExp(tr(locale, 'risk', 'assessment.tabs.compare'))}`) })).toHaveAttribute(
        'aria-selected',
        'true',
      );
      await expect(page.getByRole('heading', { name: tr(locale, 'risk', 'steps.title') })).toBeVisible();

      // The chart names every step and its level, in order.
      const summary = walk.steps.map((s) => `${title(s, locale)}: ${tr(locale, 'risk', `level.${s.level}`)}`).join('; ');
      await expect(page.getByRole('img', { name: tr(locale, 'risk', 'steps.chart_label', { summary }) })).toBeVisible();

      // The step list: same order, titles and levels; the residual row at the stored level.
      const rows = page.locator('ol').filter({ has: page.getByText(tr(locale, 'risk', 'steps.kind.inherent'), { exact: true }) }).locator(':scope > li');
      await expect(rows).toHaveCount(walk.steps.length);
      for (const [i, step] of walk.steps.entries()) {
        await expect(rows.nth(i)).toContainText(title(step, locale));
        await expect(rows.nth(i)).toContainText(tr(locale, 'labels', `risk.${step.level}`));
      }
      await expect(rows.nth(residualAt)).toContainText(tr(locale, 'labels', `risk.${detail.summary.residual_level}`));
      await expect(page.getByText(tr(locale, 'risk', 'steps.inconsistent'))).toHaveCount(0);

      expect(errors, 'uncaught page errors').toEqual([]);
      await context.close();
    });
  }
});

test.describe('action board', () => {
  test('safeguards by status, the "no action yet" column, and the list view', async ({ browser }) => {
    const { context, page } = await signedIn(browser, 'privacy_officer', 'en');
    const errors = trackErrors(page);
    const board = await api<Board>(context, '/m/risk/actions');

    await page.goto('/m/risk/actions');
    await settle(page);
    await expect(page.getByRole('heading', { level: 1, name: tr('en', 'risk', 'actions.title') })).toBeVisible();
    await expect(page.getByRole('radio', { name: tr('en', 'risk', 'actions.board') })).toBeChecked();

    // Risks without an action.
    const uncovered = page.locator('section[aria-labelledby="col-uncovered"]');
    await expect(uncovered.getByRole('heading', { level: 2 })).toContainText(tr('en', 'risk', 'actions.col.uncovered'));
    await expect(uncovered.getByRole('heading', { level: 2 })).toContainText(String(board.uncovered.length));
    await expect(uncovered.locator(':scope > ul > li')).toHaveCount(board.uncovered.length);
    for (const risk of board.uncovered) await expect(uncovered).toContainText(risk.risk_title.en);

    // One column per status with its safeguards.
    for (const state of STATES) {
      const items = board.items.filter((i) => i.status === state);
      expect(items.length, `API count for ${state}`).toBe(board.counts[state]);
      const column = page.locator(`section[aria-labelledby="col-${state}"]`);
      const heading = column.getByRole('heading', { level: 2 });
      await expect(heading).toContainText(tr('en', 'risk', `mitigation_status.${state}`));
      await expect(heading).toContainText(String(items.length));
      await expect(column.locator(':scope > ul > li')).toHaveCount(items.length);
      for (const item of items) await expect(column).toContainText(item.title.en);
    }

    // The list view, by the switch and by the URL.
    await page.getByRole('radio', { name: tr('en', 'risk', 'actions.list') }).click();
    await expect(page).toHaveURL(/[?&]view=list(&|$)/);
    const table = page.getByRole('table', { name: tr('en', 'risk', 'actions.title') });
    await expect(table.locator('tbody tr')).toHaveCount(board.items.length);
    await page.goto('/m/risk/actions?view=list');
    await settle(page);
    await expect(page.getByRole('radio', { name: tr('en', 'risk', 'actions.list') })).toBeChecked();
    await expect(page.getByRole('table', { name: tr('en', 'risk', 'actions.title') }).locator('tbody tr')).toHaveCount(board.items.length);
    await expect(page.locator('section[aria-labelledby="col-uncovered"]')).toHaveCount(0);

    expect(errors, 'uncaught page errors').toEqual([]);
    await context.close();
  });

  test('in Arabic the board reads right to left with translated columns', async ({ browser }) => {
    const { context, page } = await signedIn(browser, 'privacy_officer', 'ar');
    const errors = trackErrors(page);
    const board = await api<Board>(context, '/m/risk/actions');
    await page.goto('/m/risk/actions');
    await settle(page);
    await expect(page.locator('html')).toHaveAttribute('dir', 'rtl');
    await expect(page.locator('section[aria-labelledby="col-uncovered"]').getByRole('heading', { level: 2 })).toContainText(
      tr('ar', 'risk', 'actions.col.uncovered'),
    );
    for (const state of STATES) {
      await expect(page.locator(`section[aria-labelledby="col-${state}"]`).getByRole('heading', { level: 2 })).toContainText(
        tr('ar', 'risk', `mitigation_status.${state}`),
      );
    }
    if (board.items[0]) await expect(page.locator('main')).toContainText(board.items[0].title.ar);
    expect(errors, 'uncaught page errors').toEqual([]);
    await context.close();
  });
});
