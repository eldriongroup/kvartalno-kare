import { readFile, rm } from 'node:fs/promises';
import { expect, test } from '@playwright/test';
import { workspaceRoot } from '@nx/devkit';

const ticketFile = `${workspaceRoot}/apps/web-e2e/.local-tickets.json`;

async function tickets(): Promise<Record<string, string>> {
  await expect.poll(async () => {
    try { return (await readFile(ticketFile, 'utf8')).length; } catch { return 0; }
  }).toBeGreaterThan(10);
  const result = JSON.parse(await readFile(ticketFile, 'utf8')) as Record<string, string>;
  await rm(ticketFile, { force: true });
  return result;
}

test('two browser contexts play a complete hand and start the next hand', async ({ browser }) => {
  test.setTimeout(60_000);
  const issued = await tickets();
  const contextA = await browser.newContext();
  const contextB = await browser.newContext();
  const playerA = await contextA.newPage();
  const playerB = await contextB.newPage();
  try {
    for (const [page, ticket] of [[playerA, issued['player-a']], [playerB, issued['player-b']]] as const) {
      await page.goto('/table');
      await page.getByLabel('Gameplay ticket').fill(ticket);
      await page.getByRole('button', { name: 'Connect' }).click();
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
  } finally {
    await contextA.close();
    await contextB.close();
  }
});
