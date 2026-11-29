/**
 * Browser checks on the running stack (seeded demo): direction and language, no raw translation
 * keys, no horizontal overflow, and regressions for the visual fixes made in Phase 6.
 *
 *   npm test
 */
import { expect, test, type Page } from '@playwright/test';
import { api, resetPreferences, settle, signedIn, type Locale, type Role } from './session';

interface Screen {
  path: string;
  role: Role;
}

const SCREENS: Screen[] = [
  { path: '/', role: 'admin' },
  { path: '/m/discovery', role: 'data_steward' },
  { path: '/m/discovery/catalog', role: 'data_steward' },
  { path: '/m/discovery/review', role: 'data_steward' },
  { path: '/m/discovery/value', role: 'data_steward' },
  { path: '/m/discovery/domains', role: 'data_steward' },
  { path: '/m/discovery/evaluation', role: 'data_steward' },
  { path: '/m/risk', role: 'privacy_officer' },
  { path: '/m/risk/activities', role: 'privacy_officer' },
  { path: '/admin/audit', role: 'admin' },
  { path: '/admin/settings', role: 'admin' },
];

test.afterAll(async ({ browser }) => {
  await resetPreferences(browser);
});

/** Visible text that looks like an untranslated i18next key (`section.sub_key`), outside code. */
async function rawKeys(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const found = new Set<string>();
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const key = /^[a-z]+(?:_[a-z]+)*(?:\.[a-z]+(?:_[a-z]+)*){1,4}$/;
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const text = (node.textContent ?? '').trim();
      const parent = node.parentElement;
      if (!parent || !text || !key.test(text)) continue;
      // Table and column names (crm.customers) and codes are shown in mono/LTR on purpose.
      if (parent.closest('code, pre, kbd, .font-mono, [dir="ltr"], input, textarea, select, option')) continue;
      if (parent.getClientRects().length === 0) continue;
      found.add(text);
    }
    return [...found];
  });
}

async function horizontalOverflow(page: Page): Promise<number> {
  return page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
}

for (const locale of ['ar', 'en'] as Locale[]) {
  test.describe(`${locale} screens`, () => {
    for (const screen of SCREENS) {
      test(`${screen.path} (${locale})`, async ({ browser }) => {
        const { context, page } = await signedIn(browser, screen.role, locale, 'light');
        const errors: string[] = [];
        page.on('pageerror', (e) => errors.push(e.message));
        await page.goto(screen.path);
        await settle(page);
        await expect(page.locator('html')).toHaveAttribute('dir', locale === 'ar' ? 'rtl' : 'ltr');
        await expect(page.locator('html')).toHaveAttribute('lang', locale);
        await expect(page.locator('main')).toBeVisible();
        expect(await rawKeys(page), 'untranslated keys on the page').toEqual([]);
        expect(await horizontalOverflow(page), 'horizontal overflow (px)').toBeLessThanOrEqual(0);
        expect(errors, 'uncaught page errors').toEqual([]);
        await context.close();
      });
    }
  });
}

test('user chip: a name is isolated and its initials never mix scripts', async ({ browser }) => {
  const { context, page } = await signedIn(browser, 'data_steward', 'en');
  await page.goto('/');
  await settle(page);
  const trigger = page.getByRole('button', { name: /account menu|قائمة الحساب/i });
  await expect(trigger.locator('span[dir="auto"]')).toHaveCount(1);
  const initials = (await trigger.locator('span[aria-hidden]').first().textContent()) ?? '';
  const arabic = /\p{Script=Arabic}/u.test(initials);
  const latin = /\p{Script=Latin}/u.test(initials);
  expect(arabic && latin, `initials "${initials}" mix scripts`).toBe(false);
  await context.close();
});

test('value page: restriction texts name the category, never its raw key', async ({ browser }) => {
  const { context, page } = await signedIn(browser, 'data_steward', 'ar');
  await page.goto('/m/discovery/value');
  await settle(page);
  const text = (await page.locator('main').textContent()) ?? '';
  expect(text).not.toMatch(/\((?:health|biometric|criminal|genetic|belief|ethnic|parent_unknown)[),]/);
  await context.close();
});

test('risk: the priority change reads from the old to the new priority in Arabic', async ({ browser }) => {
  const { context, page } = await signedIn(browser, 'privacy_officer', 'ar');
  type Activity = { key: string; assessment: { id: string } };
  const activities = await api<{ items: Activity[] }>(context, '/m/risk/activities?page_size=100');
  const tickets = activities.items.find((a) => a.key === 'rawabi-support-tickets');
  test.skip(!tickets, 'seeded support-tickets assessment not found');
  await page.goto(`/m/risk/assessments/${tickets!.assessment.id}`);
  await settle(page);
  const moved = page.getByText(/الأولوية P\d/).first();
  // Right-to-left marks keep "P4 ← P3" in reading order instead of an LTR run.
  expect(await moved.textContent()).toContain('‏');
  // Every tab of the workspace stays visible (the strip wraps instead of hiding tabs).
  const list = page.getByRole('tablist').first();
  const box = await list.boundingBox();
  for (const tab of await list.getByRole('tab').all()) {
    const b = await tab.boundingBox();
    expect(b && box && b.x >= box.x - 1 && b.x + b.width <= box.x + box.width + 1).toBeTruthy();
  }
  await context.close();
});
