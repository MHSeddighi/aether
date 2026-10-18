import { expect, test } from '@playwright/test';
import {
  apiGet,
  chatTurn,
  createWorkspace,
  expectNoLatencyShown,
  waitForAssistantReply,
} from './helpers';

test.describe('chatbot', () => {
  test('the chat opens on a clean prompt with the mode inside the composer', async ({ page, request }) => {
    await createWorkspace(page, request);

    // No header, no dashboard: the conversation and the composer are the whole surface.
    await expect(page.getByRole('heading', { name: /what do you want to build/i })).toBeVisible();
    await expect(page.getByTestId('transcript').locator('header')).toHaveCount(0);
    await expect(page.getByTestId('bot-artifact')).toHaveCount(0);

    // The mode is part of the composer, and the shell's sidebar still navigates.
    await expect(page.getByTestId('composer').getByTestId('composer-mode')).toBeVisible();
    await expect(page.getByTestId('nav-chat')).toBeVisible();

    // Suggestions remove the blank page, and sending is refused until there is something to send.
    await expect(page.getByTestId('suggestion').first()).toBeVisible();
    await expect(page.getByTestId('composer-send')).toBeDisabled();

    await page.getByTestId('composer-input').fill('Build a bot for uptime checks.');
    await expect(page.getByTestId('composer-send')).toBeEnabled();
  });

  test('a new-chat prompt streams an answer and produces a previewable bot', async ({ page, request }) => {
    const { api, token } = await createWorkspace(page, request);

    await chatTurn(page, 'Build a health bot that answers ping and status checks.');

    // 1. The answer arrives as a real conversation message, without leaving the chat.
    const reply = await waitForAssistantReply(page);
    expect(reply.length).toBeGreaterThan(0);

    // 2. The bot was persisted through the backend (the workspace starts with its seeded Assistant).
    await expect
      .poll(async () => (await apiGet<unknown[]>(api, '/bots')).length, { timeout: 30_000 })
      .toBeGreaterThanOrEqual(2);

    // 3. The result is offered in place, with Preview — never forced into a separate page.
    await expect(page.getByTestId('bot-artifact')).toBeVisible({ timeout: 60_000 });
    await expect(page.getByTestId('preview-bot')).toBeVisible();
    await expect(page.getByTestId('preview-panel')).toHaveCount(0);

    // 4. The conversation is durable, so the exchange is not lost.
    const conversations = await apiGet<{ id: string }[]>(api, '/conversations');
    expect(conversations.length).toBeGreaterThanOrEqual(1);
    const conversation = conversations[conversations.length - 1];
    const stored = await apiGet<{ messages: { sender: string }[] }>(api, `/conversations/${conversation.id}`);
    expect(stored.messages.map((m) => m.sender)).toEqual(['user', 'bot']);
    expect(token).toBeTruthy();
  });

  test('multi-turn chat keeps every message in one conversation, across a reload', async ({ page, request }) => {
    const { api } = await createWorkspace(page, request);

    await chatTurn(page, 'Build a bot for billing questions.');
    await chatTurn(page, 'Make the replies shorter.');
    await chatTurn(page, 'Also greet the customer politely.');

    const transcript = page.getByTestId('transcript');
    await expect(transcript.getByTestId('message-user')).toHaveCount(3);
    await expect(transcript.getByTestId('message-bot')).toHaveCount(3);
    const replies = transcript.locator('[data-testid=message-bot] [data-testid=message-content]');
    await expect(replies).toHaveCount(3, { timeout: 60_000 });

    // The whole exchange is durable, not just what is on screen.
    const conversations = await apiGet<{ id: string }[]>(api, '/conversations');
    expect(conversations).toHaveLength(1);
    const stored = await apiGet<{ messages: { sender: string; content: string }[] }>(
      api,
      `/conversations/${conversations[0].id}`
    );
    expect(stored.messages).toHaveLength(6);
    expect(stored.messages.filter((m) => m.sender === 'user').map((m) => m.content)).toEqual([
      'Build a bot for billing questions.',
      'Make the replies shorter.',
      'Also greet the customer politely.',
    ]);

    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.getByTestId('conversation-item').first().click();
    await expect(page.getByTestId('transcript').getByTestId('message-user')).toHaveCount(3);
    await expect(page.getByTestId('transcript').getByTestId('message-bot')).toHaveCount(3);
  });

  test('new chat resets the composer and the previous conversation stays in history', async ({
    page,
    request,
  }) => {
    await createWorkspace(page, request);
    await chatTurn(page, 'Build a shipping bot.');
    await expect(page.getByTestId('conversation-item')).toHaveCount(1);

    await page.getByTestId('new-chat').click();

    // Back on the empty home screen: no transcript, empty composer.
    await expect(page.getByRole('heading', { name: /what do you want to build/i })).toBeVisible();
    await expect(page.getByTestId('transcript').getByTestId('message-user')).toHaveCount(0);
    await expect(page.getByTestId('composer-input')).toHaveValue('');
    await expect(page.getByTestId('conversation-item')).toHaveCount(1);

    // The old conversation is still reachable.
    await page.getByTestId('conversation-item').first().click();
    await expect(page.getByTestId('message-user').first()).toContainText('shipping bot');
  });

  test('a conversation can be renamed and deleted, and both hit the API', async ({ page, request }) => {
    const { api } = await createWorkspace(page, request);
    await chatTurn(page, 'Build a bot about invoices.');

    const row = page.getByTestId('conversation-item').first();
    await row.hover();
    await row.getByTitle(/rename/i).click();
    await page.getByTestId('conversation-rename-input').fill('Invoices bot');
    await page.keyboard.press('Enter');
    await expect(page.getByTestId('conversation-item').first()).toContainText('Invoices bot');

    await expect
      .poll(async () => (await apiGet<{ title: string }[]>(api, '/conversations'))[0]?.title, { timeout: 15_000 })
      .toBe('Invoices bot');

    await row.hover();
    await row.getByTestId('conversation-delete').click();
    await expect(page.getByTestId('conversation-item')).toHaveCount(0);

    await expect
      .poll(async () => (await apiGet<unknown[]>(api, '/conversations')).length, { timeout: 15_000 })
      .toBe(0);
  });

  test('the composer is keyboard driven and refuses to send an empty prompt', async ({ page, request }) => {
    await createWorkspace(page, request);

    const composer = page.getByTestId('composer-input');
    await expect(page.getByTestId('composer-send')).toBeDisabled();

    await composer.fill('Build a bot for uptime checks.');
    await expect(page.getByTestId('composer-send')).toBeEnabled();

    await composer.press('Enter');
    await expect(page.getByTestId('message-user').first()).toContainText('uptime checks');
    await expect(page.getByTestId('transcript')).toBeVisible();
  });

  test('no latency figure is rendered anywhere in the chat', async ({ page, request }) => {
    await createWorkspace(page, request);
    await chatTurn(page, 'Build a status bot.');
    await expectNoLatencyShown(page);
  });

  test('attaching a file keeps it in the composer until it is removed', async ({ page, request }) => {
    await createWorkspace(page, request);

    const composer = page.getByTestId('composer');
    await composer.locator('input[type=file]').setInputFiles({
      name: 'spec.md',
      mimeType: 'text/markdown',
      buffer: Buffer.from('# rules'),
    });
    await expect(page.getByTestId('attachment-chip')).toContainText('spec.md');

    await page.getByTestId('attachment-chip').getByRole('button').first().click();
    await expect(page.getByTestId('attachment-chip')).toHaveCount(0);
  });

  test('an empty workspace is seeded with a deterministic bot the chat can use', async ({ page, request }) => {
    const { api } = await createWorkspace(page, request);

    // Seeding happens on first load, so it may still be in flight when the test looks.
    await expect
      .poll(async () => (await apiGet<{ id: string }[]>(api, '/bots')).length, { timeout: 20_000 })
      .toBeGreaterThanOrEqual(1);
    const bots = await apiGet<{ botType: string; deterministicRules: unknown[] }[]>(api, '/bots');
    const seeded = bots.find((b) => b.botType === 'simple');
    expect(seeded, 'the workspace must seed a deterministic bot').toBeTruthy();
    expect(seeded!.deterministicRules.length).toBeGreaterThan(0);
  });

  test('the run stream is actually parsed in the browser', async ({ page, request }) => {
    /**
     * The UI recovers from a lost stream through the post-run refetch, so a broken
     * parser is invisible on screen: the answer still appears, just never live. This
     * tees the response and counts the frames the page really received.
     */
    await page.addInitScript(() => {
      const seen: string[] = [];
      (window as unknown as { __sseEvents: string[] }).__sseEvents = seen;
      const original = window.fetch.bind(window);
      window.fetch = async (...args: Parameters<typeof fetch>) => {
        const response = await original(...args);
        const url = String(args[0]);
        if (!url.includes('/stream') || !response.body) return response;
        const [forTest, forApp] = response.body.tee();
        void (async () => {
          const reader = forTest.getReader();
          const decoder = new TextDecoder();
          for (;;) {
            const { value, done } = await reader.read();
            if (done) break;
            for (const match of decoder.decode(value).matchAll(/event: (\S+)/g)) seen.push(match[1]);
          }
        })();
        return new Response(forApp, { status: response.status, headers: response.headers });
      };
    });

    await createWorkspace(page, request);
    await chatTurn(page, 'Build a bot for streaming checks.');

    await expect
      .poll(() => page.evaluate(() => (window as unknown as { __sseEvents: string[] }).__sseEvents), {
        timeout: 60_000,
      })
      .toContain('run.completed');
  });

  test('signing out clears the session and signing back in restores the history', async ({ page, request }) => {
    const { email, api } = await createWorkspace(page, request);
    await chatTurn(page, 'Build a bot for delivery slots.');

    await page.getByTestId('nav-settings').click();
    await page.getByRole('button', { name: /sign out|log out/i }).first().click();
    await expect(page.locator('#auth-email')).toBeVisible();
    expect(await page.evaluate(() => localStorage.getItem('aetheris:accessToken'))).toBeNull();

    // The account keeps its data; only the local session was dropped.
    expect((await apiGet<unknown[]>(api, '/conversations')).length).toBe(1);

    await page.fill('#auth-email', email);
    await page.fill('#auth-password', 'swordfish-123');
    await page.locator('button[type=submit]').click();

    await page.getByTestId('conversation-item').first().click();
    await expect(page.getByTestId('message-user').first()).toContainText('delivery slots');
  });
});
