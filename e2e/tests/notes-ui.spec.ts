/**
 * Notes on a catalog table: a privacy officer drafts an AI note (local model through the stack, or
 * the template when the model is unavailable), sees it as a suggestion and discards it, leaving the
 * demo as it was; an auditor reads the same notes without any way to write.
 *
 *   npx playwright test --project=ui tests/notes-ui.spec.ts
 *   MIZAN_SKIP_AI=1 skips the drafting test (it calls the local model on the shared GPU).
 */
import { expect, test } from '@playwright/test';
import { api, resetPreferences, settle, signedIn } from './session';
import { HEADERS, SKIP_AI, rawabiIds, tr, trackErrors, type RawabiIds } from './support';

interface Note {
  id: string;
  kind: 'note' | 'ai_note';
  basis: null | 'ai_suggested' | 'confirmed';
  generator: null | 'model' | 'template';
  model: string | null;
  fallback_reason: string | null;
}
interface Thread {
  can_write: boolean;
  can_draft: boolean;
  notes: Note[];
}
interface DraftOut {
  note: Note;
  draft: { generator: 'model' | 'template'; model: string | null; fallback_reason: string | null };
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

const ref = () => `discovery:table:${ids.customers}`;

test('a privacy officer drafts an AI note on crm.customers, sees it as a suggestion and discards it', async ({ browser }) => {
  test.skip(SKIP_AI, 'MIZAN_SKIP_AI=1: the local model is not called');
  test.setTimeout(240_000);
  const { context, page } = await signedIn(browser, 'privacy_officer', 'en');
  const errors = trackErrors(page);
  const before = await api<Thread>(context, `/notes/thread?ref=${encodeURIComponent(ref())}`);
  expect(before.can_draft).toBe(true);
  const status = await api<{ connected: boolean; active: Record<string, string> }>(context, '/ai/status');
  let drafted: string | null = null;

  try {
    await page.goto(`/m/discovery/catalog?table_id=${ids.customers}`);
    await settle(page);
    const notes = page.getByRole('region', { name: tr('en', 'notes', 'panel.title'), exact: true }).first(); // the card (its inner "Notes" list is a region too)
    await expect(notes).toBeVisible();
    await expect(notes.locator('article')).toHaveCount(before.notes.length);

    const draftButton = notes.getByRole('button', { name: tr('en', 'notes', 'ai.draft') });
    await expect(draftButton).toBeEnabled();
    const response = page.waitForResponse((r) => r.url().endsWith('/api/notes/draft') && r.request().method() === 'POST', { timeout: 180_000 });
    await draftButton.click();
    // While the local model writes, the button says so (a template answers too fast to see it).
    if (status.connected) await expect(notes.getByRole('button', { name: tr('en', 'notes', 'ai.drafting') })).toBeVisible();
    const answer = await response;
    expect(answer.status()).toBe(201);
    const out = (await answer.json()) as DraftOut;
    drafted = out.note.id;
    expect(out.note.basis).toBe('ai_suggested');
    test.info().annotations.push({ type: 'draft', description: `${out.draft.generator} ${out.draft.model ?? ''} ${out.draft.fallback_reason ?? ''}`.trim() });

    // The draft is shown apart, as an AI suggestion naming its model, or as a template draft with its reason.
    const card = notes.getByRole('article', { name: tr('en', 'notes', 'note.ai_suggestion_short') });
    await expect(card).toHaveCount(1);
    await expect(notes.getByRole('heading', { name: tr('en', 'notes', 'panel.suggestions') })).toBeVisible();
    if (out.draft.generator === 'model') {
      expect(out.draft.model).toBeTruthy();
      if (status.connected) expect(out.draft.model).toBe(status.active['notes.draft']);
      await expect(card).toContainText(tr('en', 'notes', 'note.ai_suggestion', { model: out.draft.model! }));
      await expect(page.getByText(tr('en', 'notes', 'ai.drafted'))).toBeVisible();
    } else {
      const reason = tr('en', 'notes', `fallback.${out.draft.fallback_reason ?? 'unknown'}`);
      await expect(card).toContainText(tr('en', 'notes', 'note.template_draft'));
      await expect(page.getByText(tr('en', 'notes', 'ai.drafted_template', { reason }))).toBeVisible();
      await card.getByText(tr('en', 'notes', 'note.template_draft')).hover();
      await expect(page.getByRole('tooltip').first()).toContainText(tr('en', 'notes', 'note.template_reason', { reason }));
    }
    await expect(card.getByRole('button', { name: tr('en', 'notes', 'actions.confirm') })).toBeVisible();

    // Discard it (and confirm the dialog): the thread is back to what it was.
    const removed = page.waitForResponse((r) => r.url().endsWith(`/api/notes/${drafted}`) && r.request().method() === 'DELETE');
    await card.getByRole('button', { name: tr('en', 'notes', 'actions.discard') }).click();
    const dialog = page.getByRole('alertdialog').or(page.getByRole('dialog')).filter({ hasText: tr('en', 'notes', 'actions.discard_title') });
    await expect(dialog).toBeVisible();
    await dialog.getByRole('button', { name: tr('en', 'notes', 'actions.discard') }).click();
    expect((await removed).status()).toBe(204);
    drafted = null;
    await expect(page.getByText(tr('en', 'notes', 'actions.discarded'))).toBeVisible();
    await expect(notes.getByRole('article', { name: tr('en', 'notes', 'note.ai_suggestion_short') })).toHaveCount(0);
    await expect(notes.locator('article')).toHaveCount(before.notes.length);
    const after = await api<Thread>(context, `/notes/thread?ref=${encodeURIComponent(ref())}`);
    expect(after.notes.map((n) => n.id).sort()).toEqual(before.notes.map((n) => n.id).sort());

    expect(errors, 'uncaught page errors').toEqual([]);
  } finally {
    // Never leave a draft behind, even when an assertion failed.
    if (drafted) await context.request.delete(`/api/notes/${drafted}`, { headers: HEADERS });
    await context.close();
  }
});

test('an auditor reads the notes of crm.customers without a composer or an AI button (Arabic)', async ({ browser }) => {
  const { context, page } = await signedIn(browser, 'auditor', 'ar');
  const errors = trackErrors(page);
  const thread = await api<Thread>(context, `/notes/thread?ref=${encodeURIComponent(ref())}`);
  expect(thread.can_write).toBe(false);
  expect(thread.can_draft).toBe(false);

  await page.goto(`/m/discovery/catalog?table_id=${ids.customers}`);
  await settle(page);
  await expect(page.locator('html')).toHaveAttribute('dir', 'rtl');
  const notes = page.getByRole('region', { name: tr('ar', 'notes', 'panel.title'), exact: true }).first(); // the card (its inner "Notes" list is a region too)
  await expect(notes).toBeVisible();
  const count = thread.notes.length;
  await expect(notes.getByText(tr('ar', 'notes', 'panel.count', { count, formatted: count }), { exact: true })).toBeVisible();
  await expect(notes.locator('article')).toHaveCount(count);
  await expect(notes.getByRole('textbox')).toHaveCount(0);
  await expect(notes.getByRole('button', { name: tr('ar', 'notes', 'composer.submit') })).toHaveCount(0);
  await expect(notes.getByRole('button', { name: tr('ar', 'notes', 'ai.draft') })).toHaveCount(0);
  // No note offers an edit, confirm or discard action to a viewer.
  for (const label of ['actions.edit', 'actions.confirm', 'actions.discard', 'actions.delete']) {
    await expect(notes.getByRole('button', { name: tr('ar', 'notes', label), exact: true })).toHaveCount(0);
  }

  expect(errors, 'uncaught page errors').toEqual([]);
  await context.close();
});
