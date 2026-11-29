/**
 * The assistant drawer: opened from the top bar, an English question streamed to an answer labelled
 * with its engine and model, cited records as chips that deep-link into the data map; and the
 * drawer in Arabic from the keyboard shortcut. The conversation is deleted afterwards.
 *
 *   npx playwright test --project=ui tests/assistant-ui.spec.ts
 *   MIZAN_SKIP_AI=1 skips the question (it calls the local model on the shared GPU).
 */
import { expect, test } from '@playwright/test';
import { api, resetPreferences, settle, signedIn } from './session';
import { HEADERS, SKIP_AI, rawabiIds, tr, trackErrors, type RawabiIds } from './support';

interface Citation {
  kind: string;
  id: string;
  label: string;
  link: string | null;
}
interface Message {
  id: string;
  role: 'user' | 'assistant';
  engine: 'ai' | 'fallback' | null;
  model: string | null;
  fallback_reason: string | null;
  citations: Citation[];
}

const QUESTION = 'How is crm.customers connected to sales.orders?';

let ids: RawabiIds;

test.beforeAll(async ({ browser }) => {
  const { context } = await signedIn(browser, 'privacy_officer', 'en');
  ids = await rawabiIds(context);
  await context.close();
});

test.afterAll(async ({ browser }) => {
  await resetPreferences(browser);
});

test('a privacy officer asks how crm.customers connects to sales.orders and follows a cited record', async ({ browser }) => {
  test.skip(SKIP_AI, 'MIZAN_SKIP_AI=1: the local model is not called');
  test.setTimeout(240_000);
  const { context, page } = await signedIn(browser, 'privacy_officer', 'en');
  const errors = trackErrors(page);
  const known = new Set((await api<{ id: string }[]>(context, '/m/assistant/conversations')).map((c) => c.id));
  const meta = await api<{ engine: 'ai' | 'fallback'; model: string | null }>(context, '/m/assistant/meta');

  try {
    await page.goto('/');
    await settle(page);
    await page.getByRole('button', { name: tr('en', 'assistant', 'launcher.label') }).click();
    const drawer = page.getByRole('dialog', { name: tr('en', 'assistant', 'panel.title') });
    await expect(drawer).toBeVisible();
    const input = drawer.getByRole('textbox', { name: tr('en', 'assistant', 'composer.label') });
    await expect(input).toBeVisible();

    // Record what the live (streaming) answer shows before the final one replaces it.
    await page.evaluate(() => {
      const seen = { live: false, steps: [] as string[], partial: '' };
      (window as unknown as { __live: typeof seen }).__live = seen;
      const look = () => {
        const live = document.querySelector('article[aria-busy="true"]');
        if (!live) return;
        seen.live = true;
        for (const li of live.querySelectorAll('ol[aria-live] > li')) {
          const text = (li.textContent ?? '').trim();
          if (text && !seen.steps.includes(text)) seen.steps.push(text);
        }
        const body = (live.textContent ?? '').trim();
        if (body.length > seen.partial.length) seen.partial = body;
      };
      new MutationObserver(look).observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true });
    });

    await input.fill(QUESTION);
    await drawer.getByRole('button', { name: tr('en', 'assistant', 'composer.send'), exact: true }).click();
    await expect(drawer.getByText(QUESTION, { exact: true })).toBeVisible();
    // A stop button while the answer streams, then the final answer.
    const answer = drawer.getByRole('article', { name: tr('en', 'assistant', 'message.answer') });
    await expect(answer).toBeVisible({ timeout: 180_000 });
    await expect(drawer.getByRole('button', { name: tr('en', 'assistant', 'composer.send'), exact: true })).toBeVisible();

    const live = await page.evaluate(() => (window as unknown as { __live: { live: boolean; steps: string[]; partial: string } }).__live);
    expect(live.live, 'a live answer was shown while streaming').toBe(true);
    expect(live.steps.length + live.partial.length, 'step indicator or partial text before the final answer').toBeGreaterThan(0);

    // The stored answer decides what the badge must say.
    const created = (await api<{ id: string }[]>(context, '/m/assistant/conversations')).filter((c) => !known.has(c.id));
    expect(created).toHaveLength(1);
    const conversation = await api<{ messages: Message[] }>(context, `/m/assistant/conversations/${created[0].id}`);
    const reply = conversation.messages.filter((m) => m.role === 'assistant').at(-1)!;
    test.info().annotations.push({ type: 'assistant', description: `${reply.engine} ${reply.model ?? ''} ${reply.fallback_reason ?? ''}`.trim() });
    if (reply.engine === 'ai') {
      if (meta.engine === 'ai') expect(reply.model).toBe(meta.model);
      await expect(answer).toContainText(`${tr('en', 'assistant', 'engine.ai')} · ${reply.model}`);
    } else {
      await expect(answer).toContainText(tr('en', 'assistant', 'engine.fallback'));
      expect(reply.fallback_reason, 'a fallback answer says why').toBeTruthy();
      await answer.getByText(tr('en', 'assistant', 'engine.fallback'), { exact: true }).hover();
      await expect(page.getByRole('tooltip').first()).toContainText(
        tr('en', 'assistant', `reasons.${reply.fallback_reason}`),
      );
    }

    // Citation chips: one per cited record, each a deep link.
    expect(reply.citations.length, 'the answer cites at least one record').toBeGreaterThan(0);
    await expect(answer.getByText(tr('en', 'assistant', 'message.sources'), { exact: true })).toBeVisible();
    const chips = answer.locator('ul').last().getByRole('link');
    await expect(chips).toHaveCount(reply.citations.filter((c) => c.link).length);

    // Follow the join path (or else a table) citation into the data map.
    const pick =
      reply.citations.find((c) => c.kind === 'join_path' && c.link) ??
      reply.citations.find((c) => c.kind === 'table' && c.link && (c.id === ids.customers || c.id === ids.orders)) ??
      reply.citations.find((c) => c.link?.startsWith('/m/discovery/map?'));
    expect(pick, `a data-map citation among ${reply.citations.map((c) => c.kind).join(', ')}`).toBeTruthy();
    test.info().annotations.push({ type: 'followed', description: `${pick!.kind} ${pick!.link}; live steps: ${live.steps.join(' | ')}` });
    await answer.locator(`a[href="${pick!.link}"]`).click();
    await expect(drawer).toBeHidden();
    await expect(page).toHaveURL(/\/m\/discovery\/map\?.*(path|focus)=/);
    await settle(page);
    if (pick!.link!.includes('path=')) {
      await expect(page.getByRole('heading', { level: 2, name: tr('en', 'discovery', 'map.path_title') })).toBeVisible();
      await expect(page.locator('label').filter({ hasText: /^\s*From/ }).locator('select')).not.toHaveValue('');
    } else {
      await expect(page.getByRole('heading', { level: 2, name: /^(crm\.customers|sales\.orders)/ })).toBeVisible();
    }

    expect(errors, 'uncaught page errors').toEqual([]);
  } finally {
    // Leave the demo history as it was.
    const now = await api<{ id: string }[]>(context, '/m/assistant/conversations');
    for (const c of now.filter((x) => !known.has(x.id))) {
      const removed = await context.request.delete(`/api/m/assistant/conversations/${c.id}`, { headers: HEADERS });
      expect(removed.status(), 'conversation deleted').toBe(204);
    }
    await context.close();
  }
});

test('the drawer opens with Ctrl+/ in Arabic and reads right to left', async ({ browser }) => {
  const { context, page } = await signedIn(browser, 'privacy_officer', 'ar');
  const errors = trackErrors(page);
  await page.goto('/');
  await settle(page);
  await expect(page.locator('html')).toHaveAttribute('dir', 'rtl');
  const launcher = page.getByRole('button', { name: tr('ar', 'assistant', 'launcher.label') });
  await expect(launcher).toHaveAttribute('aria-keyshortcuts', 'Control+Slash');
  await page.keyboard.press('Control+Slash');
  const drawer = page.getByRole('dialog', { name: tr('ar', 'assistant', 'panel.title') });
  await expect(drawer).toBeVisible();
  // The modal drawer hides the rest of the page from assistive technology; the launcher says it is open.
  await expect(page.getByRole('button', { name: tr('ar', 'assistant', 'launcher.label'), includeHidden: true })).toHaveAttribute('aria-expanded', 'true');
  const input = drawer.getByRole('textbox', { name: tr('ar', 'assistant', 'composer.label') });
  await expect(input).toHaveAttribute('placeholder', tr('ar', 'assistant', 'composer.placeholder'));
  await expect(drawer.getByRole('button', { name: tr('ar', 'assistant', 'composer.send'), exact: true })).toBeDisabled();
  // The drawer slides in from the page's end: in Arabic, the left edge.
  const box = await drawer.boundingBox();
  expect(box && box.x < 50, 'drawer on the left in RTL').toBe(true);
  await page.keyboard.press('Escape');
  await expect(drawer).toBeHidden();
  expect(errors, 'uncaught page errors').toEqual([]);
  await context.close();
});
