import { expect, test } from '@playwright/test';

test('two browser contexts play a complete hand and start the next hand', async ({ browser }) => {
  test.setTimeout(120_000);
  const contextA = await browser.newContext();
  const contextB = await browser.newContext();
  const playerA = await contextA.newPage();
  const playerB = await contextB.newPage();
  try {
    for (const [page, username, password] of [[playerA, 'admin', 'admin test passphrase'], [playerB, 'player', 'player test passphrase']] as const) {
      await page.goto('/login');
      await page.getByLabel('Username').fill(username);
      await page.getByLabel('Password').fill(password);
      await page.getByRole('button', { name: 'Continue' }).click();
      await expect(page.getByTestId('connection-state')).toContainText('ready');
      await expect(page.locator('[data-seat-status="occupied"]')).toHaveCount(2);
    }
    await playerA.getByTestId('start-hand').click();
    await expect(playerA.getByRole('img', { name: /of/ })).toHaveCount(2);
    await expect(playerB.getByRole('img', { name: /of/ })).toHaveCount(2);
    await expect(playerA.getByRole('img', { name: 'Face-down card' })).toHaveCount(2);
    await expect(playerB.getByRole('img', { name: 'Face-down card' })).toHaveCount(2);
    for (const page of [playerA, playerB]) {
      const readable = await page.locator('.card-face').evaluateAll((cards) => cards.every((item) => {
        const bounds = item.getBoundingClientRect();
        const rank = item.querySelector('.rank')?.getBoundingClientRect();
        const suit = item.querySelector('.suit')?.getBoundingClientRect();
        return bounds.width >= 42 && bounds.height >= 58 && !!rank && !!suit &&
          rank.left >= bounds.left && rank.top >= bounds.top && suit.width > 0 && suit.height > 0;
      }));
      expect(readable).toBe(true);
    }

    for (let action = 0; action < 8; action += 1) {
      const aAction = playerA.locator('.action-panel button:not([disabled])').filter({ hasText: /^(Call|Check)/ });
      const bAction = playerB.locator('.action-panel button:not([disabled])').filter({ hasText: /^(Call|Check)/ });
      await expect.poll(async () => await aAction.count() + await bAction.count()).toBe(1);
      const actorAction = await aAction.count() === 1 ? aAction : bAction;
      await actorAction.click();
      if (action === 0) {
        await expect(playerA.getByTestId('last-action')).toContainText('CALL 5');
        await expect(playerB.getByTestId('last-action')).toContainText('CALL 5');
      }
    }

    await expect(playerA.getByTestId('hand-result')).toContainText('Hand complete');
    await expect(playerB.getByTestId('hand-result')).toContainText('Hand complete');
    for (const page of [playerA, playerB]) {
      await expect.poll(() => page.getByTestId('winner').count()).toBeGreaterThan(0);
      await expect(page.getByTestId('winner').first()).toContainText('WINNER');
      await expect(page.getByTestId('winner').first()).toContainText(/\+\d+ chips/);
      await expect(page.getByTestId('winner').first()).toContainText(/High Card|Pair|Straight|Flush|Full House|Four of a Kind/);
      await expect(page.getByRole('img', { name: 'Face-down card' })).toHaveCount(0);
      await expect.poll(() => page.locator('.card-face.winning').count()).toBeGreaterThan(0);
    }
    await playerA.getByTestId('advance-hand').click();
    await expect(playerA.getByTestId('start-hand')).toBeEnabled();
    await playerA.getByTestId('start-hand').click();
    await expect(playerA.getByText('Hand 2')).toBeVisible();
    await expect(playerB.getByText('Hand 2')).toBeVisible();
    // End the consecutive hand legally, then cash out between hands.
    const aFold = playerA.locator('.action-panel button:not([disabled])').filter({ hasText: /^Fold$/ });
    const bFold = playerB.locator('.action-panel button:not([disabled])').filter({ hasText: /^Fold$/ });
    await expect.poll(async () => await aFold.count() + await bFold.count()).toBe(1);
    await (await aFold.count() === 1 ? aFold : bFold).click();
    await expect(playerB.getByTestId('hand-result')).toContainText('Hand complete');
    await playerB.getByRole('button', { name: 'Cash out' }).click();
    await expect(playerB).toHaveURL(/\/lobby$/);
    const balance = await playerB.getByTestId('wallet-balance').textContent();
    expect(balance).toMatch(/Wallet: \d+ chips/);
    await playerB.reload();
    await playerB.goto('/login');
    await playerB.getByLabel('Username').fill('player');
    await playerB.getByLabel('Password').fill('player test passphrase');
    await playerB.getByRole('button', { name: 'Continue' }).click();
    await expect(playerB).toHaveURL(/\/lobby$/);
    await expect(playerB.getByTestId('wallet-balance')).toHaveText(balance ?? '');
  } finally {
    await contextA.close();
    await contextB.close();
  }
});
