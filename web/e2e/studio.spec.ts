import { test, expect } from '@playwright/test';
import { APP_URL, signUp, uniqueEmail } from './helpers';

/**
 * Walks the whole product loop once, against the real backend:
 * describe -> build -> preview -> collapse -> refine.
 */
test('a bot is built, previewed and refined entirely inside one conversation', async ({ page }) => {
  test.setTimeout(240_000);
  await signUp(page, { email: uniqueEmail('studio'), name: 'Studio Owner' });

  // New chat opens on the empty prompt, not a dashboard.
  await expect(page.getByRole('heading', { name: /what do you want to build/i })).toBeVisible();
  await expect(page.getByTestId('bot-artifact')).toHaveCount(0);
  await expect(page.getByTestId('preview-panel')).toHaveCount(0);

  // The sidebar is app chrome and stays; the conversation itself has no header of its own.
  await expect(page.getByTestId('nav-chat')).toBeVisible();
  await expect(page.getByTestId('transcript').locator('header')).toHaveCount(0);

  // The mode is a control *inside* the composer, not a bar above the thread.
  await expect(page.getByTestId('composer').getByTestId('composer-mode')).toBeVisible();

  await page.getByTestId('composer-input').fill(
    'Create a customer support bot that answers questions from our knowledge base. Be concise and friendly.'
  );
  await page.getByTestId('composer-send').press('Enter');

  // The AI streams, then the artifact appears with a way in.
  const artifact = page.getByTestId('bot-artifact');
  await expect(artifact).toBeVisible({ timeout: 180_000 });
  await expect(artifact).toContainText(/Bot|Draft|Ready|Published/i);
  await expect(page.getByTestId('preview-bot')).toBeVisible();
  // A finished build folds its activity into a Details affordance rather than leaving a checklist.
  await expect(page.getByTestId('activity-details')).toBeVisible();

  // Collapsed: chat only.
  await expect(page.getByTestId('preview-panel')).toHaveCount(0);

  // Expanded: chat + a live bot preview whose configuration follows the bot's own shape.
  await page.getByTestId('preview-bot').click();
  const panel = page.getByTestId('preview-panel');
  await expect(panel).toBeVisible();
  await page.getByTestId('toggle-config').click();
  await expect(page.getByTestId('compact-config')).toBeVisible();
  // A knowledge-based request is model-driven: instructions and a model, never a rule editor.
  await expect(page.getByTestId('config-instructions-section')).toBeVisible();
  await expect(page.getByTestId('config-model-section')).toBeVisible();
  await expect(page.getByTestId('config-rules-section')).toHaveCount(0);

  // Collapse returns the conversation to the full width; the artifact is still there.
  await page.getByTestId('collapse-preview').click();
  await expect(page.getByTestId('preview-panel')).toHaveCount(0);
  await expect(artifact).toBeVisible();

  // Refine through the conversation, then re-open the preview to see it reflected.
  await page.getByTestId('composer-input').fill('Make the bot much more concise.');
  await page.getByTestId('composer-send').click();
  await expect(page.getByTestId('message-bot').last()).toContainText(/.+/s, { timeout: 180_000 });
  await expect(page.getByTestId('bot-artifact')).toBeVisible();

  await page.getByTestId('preview-bot').click();
  await expect(page.getByTestId('preview-panel')).toBeVisible();
  await page.getByTestId('toggle-config').click();
  await expect(page.getByTestId('config-instructions')).toHaveValue(/./);
});

test('collapsing the preview never loses the bot', async ({ page }) => {
  test.setTimeout(240_000);
  await signUp(page, { email: uniqueEmail('collapse'), name: 'Collapse Owner' });

  await page.getByTestId('composer-input').fill(
    'Build a simple pricing FAQ bot that answers questions about plans.'
  );
  await page.getByTestId('composer-send').click();

  await expect(page.getByTestId('bot-artifact')).toBeVisible({ timeout: 180_000 });
  const name = (await page.getByTestId('bot-artifact').locator('span').first().innerText()).trim();

  for (let i = 0; i < 3; i += 1) {
    await page.getByTestId('preview-bot').click();
    await expect(page.getByTestId('preview-panel')).toBeVisible();
    await page.getByTestId('collapse-preview').click();
    await expect(page.getByTestId('preview-panel')).toHaveCount(0);
    await expect(page.getByTestId('bot-artifact')).toBeVisible();
    expect((await page.getByTestId('bot-artifact').locator('span').first().innerText()).trim()).toBe(name);
  }
});

test('the run streams and shows what the builder is doing', async ({ page }) => {
  test.setTimeout(240_000);
  await signUp(page, { email: uniqueEmail('activity'), name: 'Activity Owner' });

  await page.getByTestId('composer-input').fill('Build a bot that checks order status and updates delivery.');
  await page.getByTestId('composer-send').click();

  // The response area exists immediately and the activity is reported while it runs.
  await expect(page.getByTestId('message-bot').first()).toBeVisible({ timeout: 30_000 });
  await expect(
    page.getByTestId('build-activity').or(page.getByTestId('activity-details'))
  ).toBeVisible({ timeout: 90_000 });

  // When it settles, the checklist collapses into Details.
  await expect(page.getByTestId('bot-artifact')).toBeVisible({ timeout: 180_000 });
  await expect(page.getByTestId('activity-details')).toBeVisible();
});

test('New Chat starts a clean session rather than reusing the current bot', async ({ page }) => {
  test.setTimeout(240_000);
  await signUp(page, { email: uniqueEmail('newchat'), name: 'New Chat Owner' });

  await page.getByTestId('composer-input').fill('Build an invoice reminder bot.');
  await page.getByTestId('composer-send').click();
  await expect(page.getByTestId('bot-artifact')).toBeVisible({ timeout: 180_000 });

  await page.getByTestId('preview-bot').click();
  await expect(page.getByTestId('preview-panel')).toBeVisible();

  await page.goto(APP_URL + '/chat');
  await page.getByTestId('new-chat').click();

  // Blank canvas: no artifact, no preview, nothing carried over.
  await expect(page.getByRole('heading', { name: /what do you want to build/i })).toBeVisible();
  await expect(page.getByTestId('bot-artifact')).toHaveCount(0);
  await expect(page.getByTestId('preview-panel')).toHaveCount(0);
});
