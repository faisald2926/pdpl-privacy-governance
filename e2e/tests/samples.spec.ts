/**
 * Sample outputs from the seeded demo (Rawabi Retail, fictional) for docs/samples:
 * catalog export excerpts, the catalog report and the DPIA report as PDFs (the browser's print
 * view, as a user would print them), and the data map and a data-flow map as the pages export them.
 *
 *   npx playwright test --project=samples
 *
 * Run it on a freshly seeded demo, before the acceptance suite adds its own records.
 */
import { mkdirSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, test, type BrowserContext } from '@playwright/test';
import { api, resetPreferences, settle, signedIn } from './session';

const OUT = resolve(import.meta.dirname, '..', process.env.SAMPLES_DIR ?? '../docs/samples');
mkdirSync(OUT, { recursive: true });
const HEADERS = { 'X-Requested-With': 'mizan' };

test.afterAll(async ({ browser }) => {
  await resetPreferences(browser);
});

async function text(context: BrowserContext, path: string): Promise<string> {
  const response = await context.request.get(`/api${path}`, { headers: HEADERS });
  expect(response.ok(), `GET ${path}`).toBeTruthy();
  return response.text();
}

async function rawabiId(context: BrowserContext): Promise<string> {
  const sources = await api<{ id: string; name: string }[]>(context, '/m/discovery/sources');
  const rawabi = sources.find((s) => s.name === 'Rawabi Retail');
  if (!rawabi) throw new Error('Seed the demo first');
  return rawabi.id;
}

test('catalog export excerpts (CSV and JSON)', async ({ browser }) => {
  const { context } = await signedIn(browser, 'data_steward', 'en');
  const id = await rawabiId(context);
  const csv = await text(context, `/m/discovery/export.csv?source_id=${id}`);
  const lines = csv.replace(/^﻿/, '').split(/\r?\n/);
  const wanted = /^Rawabi Retail,(crm,customers|legacy,tmp_import_2019|sales,returns|support,tickets),/;
  const excerpt = [lines[0], ...lines.filter((l) => wanted.test(l))];
  writeFileSync(resolve(OUT, 'catalog-export-excerpt.csv'), `﻿${excerpt.join('\n')}\n`, 'utf-8');

  const json = JSON.parse(await text(context, `/m/discovery/export.json?source_id=${id}`)) as {
    columns: { table: string; schema: string | null }[];
    [key: string]: unknown;
  };
  const keep = new Set(['customers', 'tmp_import_2019']);
  const columns = json.columns.filter((c) => keep.has(c.table) && (c.schema === 'crm' || c.schema === 'legacy'));
  writeFileSync(
    resolve(OUT, 'catalog-export-excerpt.json'),
    `${JSON.stringify({ ...json, columns, excerpt: `${columns.length} of ${json.columns.length} columns (crm.customers, legacy.tmp_import_2019)` }, null, 2)}\n`,
    'utf-8',
  );
  await context.close();
});

for (const locale of ['en', 'ar'] as const) {
  test(`DPIA report PDF (${locale})`, async ({ browser }) => {
    const { context, page } = await signedIn(browser, 'privacy_officer', locale);
    type Activity = { key: string; assessment: { id: string } };
    const activities = await api<{ items: Activity[] }>(context, '/m/risk/activities?page_size=100');
    const target = activities.items.find((a) => a.key === 'rawabi-app-personalisation');
    if (!target) throw new Error('seeded assessment not found');
    await page.goto(`/m/risk/assessments/${target.assessment.id}/report`);
    await settle(page);
    await page.emulateMedia({ media: 'print' });
    await page.pdf({ path: resolve(OUT, `dpia-report-app-personalisation-${locale}.pdf`), format: 'A4', printBackground: true });
    await context.close();
  });

  test(`catalog report PDF (${locale})`, async ({ browser }) => {
    const { context, page } = await signedIn(browser, 'data_steward', locale);
    const id = await rawabiId(context);
    await page.goto(`/m/discovery/report?source_id=${id}`);
    await settle(page);
    await page.emulateMedia({ media: 'print' });
    await page.pdf({
      path: resolve(OUT, `catalog-report-rawabi-${locale}.pdf`),
      format: 'A4',
      printBackground: true,
      margin: { top: '12mm', bottom: '12mm', left: '12mm', right: '12mm' },
    });
    await context.close();
  });
}

test("data map (SVG) and data-flow map (PNG), the pages' own exports", async ({ browser }) => {
  const { context, page } = await signedIn(browser, 'privacy_officer', 'en');
  const id = await rawabiId(context);

  await page.goto(`/m/discovery/map?source=${id}`);
  await settle(page);
  await expect(page.locator('.react-flow__node').first()).toBeVisible({ timeout: 30_000 });
  await page.waitForTimeout(1500);
  await page.getByRole('button', { name: 'Export', exact: true }).first().click();
  const mapDownload = page.waitForEvent('download');
  await page.getByRole('menuitem', { name: /Vector drawing \(SVG\)/ }).click();
  await (await mapDownload).saveAs(resolve(OUT, 'data-map-rawabi.svg'));

  type Activity = { id: string; key: string };
  const activities = await api<{ items: Activity[] }>(context, '/m/risk/activities?page_size=100');
  const loyalty = activities.items.find((a) => a.key === 'rawabi-loyalty-analytics');
  if (!loyalty) throw new Error('seeded activity not found');
  await page.goto(`/m/risk/activities/${loyalty.id}?tab=flow`);
  await settle(page);
  await expect(page.locator('.react-flow__node').first()).toBeVisible({ timeout: 30_000 });
  await page.waitForTimeout(1500);
  const flowDownload = page.waitForEvent('download');
  await page.getByRole('button', { name: 'PNG', exact: true }).click();
  await (await flowDownload).saveAs(resolve(OUT, 'data-flow-loyalty-analytics.png'));
  await context.close();
});
