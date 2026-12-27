import { test } from '@playwright/test';
import { signUp } from './helpers';

const OUT = '/tmp/opencode/bb-shots';

test('visual inspection', async ({ page }) => {
  test.setTimeout(300_000);
  await signUp(page, { email: `viz_${Date.now()}@example.com`, name: 'Viz Owner' });

  // 1. composer closed
  await page.screenshot({ path: `${OUT}/01-composer.png` });
  await page.getByTestId('composer').screenshot({ path: `${OUT}/01-composer-zoom.png` });

  // 2. mode menu open
  await page.getByTestId('composer-mode').click();
  await page.waitForTimeout(400);
  await page.screenshot({ path: `${OUT}/02-mode-menu-open.png` });
  const inputBox = await page.getByTestId('composer-input').boundingBox();
  console.log('INPUT BOX AFTER MENU OPEN:', JSON.stringify(inputBox));
  await page.keyboard.press('Escape');
  const inputBoxClosed = await page.getByTestId('composer-input').boundingBox();
  console.log('INPUT BOX CLOSED:', JSON.stringify(inputBoxClosed));

  // 3. build a quick simple bot to get answer + artifact + preview
  await page.getByTestId('composer-input').fill('Build a simple bot that answers ping with pong.');
  await page.getByTestId('composer-send').click();
  await page.waitForTimeout(12000);
  await page.screenshot({ path: `${OUT}/03-answering.png`, fullPage: false });

  // wait for artifact
  try {
    await page.getByTestId('bot-artifact').waitFor({ state: 'visible', timeout: 200_000 });
  } catch { /* keep going for screenshots anyway */ }
  await page.waitForTimeout(3000);
  await page.screenshot({ path: `${OUT}/04-answer-built.png` });

  // 4. preview panel open + config
  const preview = page.getByTestId('preview-bot');
  if (await preview.count()) {
    await preview.click();
    await page.waitForTimeout(1500);
    await page.screenshot({ path: `${OUT}/05-preview-panel.png` });
    if (await page.getByTestId('toggle-config').count()) {
      await page.getByTestId('toggle-config').click();
      await page.waitForTimeout(600);
      await page.screenshot({ path: `${OUT}/06-preview-config.png` });
    }
  }

  // 5. studio page for the bot
  await page.goto(`${process.env.APP_URL || 'http://localhost:3000'}/bots`);
  await page.waitForTimeout(2000);
  await page.screenshot({ path: `${OUT}/07-bots-list.png` });
  const link = page.locator('[data-testid=bot-card], a[href*="/bots/"]').first();
  if (await link.count()) {
    await link.click();
    await page.waitForTimeout(2000);
    await page.screenshot({ path: `${OUT}/08-bot-overview.png` });
    const studio = page.getByTestId('open-studio');
    if (await studio.count()) { await studio.click(); await page.waitForTimeout(2000); await page.screenshot({ path: `${OUT}/09-studio.png` }); }
  }
});
