import { expect, test, type Browser, type Page } from '@playwright/test';

import { clickAction, signInAs } from './helpers';

/**
 * QA 12-09 Majors on incidents (part 2), as regressions: a fixed major must never come back
 * silently. Test names start with the QA report's IDs (2026-12-09-qa/part2-bugs.md).
 *
 * Suite-owned data only: incidents and groups are named "E2E …"; the incidents go to the trash in
 * afterAll and global-teardown removes them and the groups (tooling/e2e_fixtures.py).
 */

const LIVE = { timeout: 8_000 };
const stamp = () => String(Date.now()).slice(-7);

interface Me {
  csrf_token: string;
  user: { id: string };
}

interface Incident {
  id: string;
  display_id: string;
  version: number;
}

async function me(page: Page): Promise<Me> {
  return (await (await page.request.get('/api/v1/auth/me')).json()) as Me;
}

/** The API as the page's signed-in user (same session cookie, CSRF header, If-Match). */
async function call(
  page: Page,
  method: string,
  path: string,
  { body, version }: { body?: unknown; version?: number } = {},
) {
  const headers: Record<string, string> = { 'X-CSRF-Token': (await me(page)).csrf_token };
  if (version !== undefined) headers['If-Match'] = `"${String(version)}"`;
  if (method === 'POST') headers['Idempotency-Key'] = crypto.randomUUID();
  return page.request.fetch(`/api/v1${path}`, { method, data: body, headers });
}

async function open(browser: Browser, path: string) {
  const context = await browser.newContext();
  const page = await context.newPage();
  await signInAs(page, 'admin', path);
  return { context, page };
}

const created: string[] = [];

async function incident(page: Page, body: Record<string, unknown>): Promise<Incident> {
  const response = await call(page, 'POST', '/incidents', {
    body: { requester_id: (await me(page)).user.id, ...body },
  });
  expect(response.status(), await response.text()).toBe(201);
  const item = (await response.json()) as Incident;
  created.push(item.id);
  return item;
}

async function current(page: Page, id: string): Promise<Incident & Record<string, unknown>> {
  const found = await call(page, 'GET', `/incidents/${id}`);
  expect(found.status(), await found.text()).toBe(200);
  return (await found.json()) as Incident & Record<string, unknown>;
}

/**
 * After an action that closes or hides the record: the success toast shows and no error follows
 * (the error used to arrive a moment later, from marking the gone record read).
 */
async function expectNoErrorAfter(page: Page, success: string): Promise<void> {
  await expect(page.locator('.ant-message')).toContainText(success, LIVE);
  // The refused follow-up call reported itself a tick after the success: give it that time.
  await page.waitForTimeout(2_000);
  await expect(page.locator('.ant-notification-notice')).toHaveCount(0);
  await expect(page.locator('.ant-message-error')).toHaveCount(0);
  const body = page.locator('body');
  await expect(body).not.toContainText('This record does not exist or you cannot see it.');
  await expect(body).not.toContainText('Closed and cancelled records cannot be changed.');
}

test.afterAll(async ({ browser }) => {
  const admin = await open(browser, '/');
  for (const id of created) {
    const found = await call(admin.page, 'GET', `/incidents/${id}`);
    if (found.status() !== 200) continue;
    const { version } = (await found.json()) as Incident;
    await call(admin.page, 'DELETE', `/incidents/${id}`, { version });
  }
  await admin.context.close();
});

test('QA P2-01: a paused clock reads "Paused", never "Due in", and no "Unknown value" while loading', async ({
  browser,
}) => {
  const admin = await open(browser, '/');
  try {
    const page = admin.page;
    const item = await incident(page, {
      subject: `E2E Paused clock ${stamp()}`,
      technician_id: (await me(page)).user.id,
    });
    // Wait for requester (a pausing status), then a resolution due date set by hand.
    const waited = await call(page, 'POST', `/incidents/${item.id}/actions/wait_requester`, {
      version: item.version,
      body: { reason_code: 'more_information' },
    });
    expect(waited.status(), await waited.text()).toBe(200);
    const paused = await current(page, item.id);
    const later = new Date(Date.now() + 23 * 3_600_000).toISOString();
    const due = await call(page, 'PUT', `/incidents/${item.id}/due-dates/resolution`, {
      version: paused.version,
      body: { due_at: later, reason: 'E2E agreed with the requester' },
    });
    expect(due.status(), await due.text()).toBe(200);
    expect((await current(page, item.id)).resolution_sla_state).toBe('paused');

    // Every text the page shows while it loads is recorded: a label must never say
    // "Unknown value" before its list has arrived.
    await page.addInitScript(() => {
      const seen: string[] = [];
      (window as unknown as { __unknownSeen: string[] }).__unknownSeen = seen;
      new MutationObserver(() => {
        // No body yet while the document is parsed.
        const body = document.body as HTMLElement | null;
        if (body?.innerText.includes('Unknown value') === true) seen.push('Unknown value');
      }).observe(document, { childList: true, subtree: true, characterData: true });
    });
    await page.goto(`/incidents/${item.id}`);
    const badge = page.getByTestId('inc-due');
    await expect(badge).toHaveAttribute('data-state', 'paused', LIVE);
    await expect(badge).toHaveText('Paused');
    await expect(badge).not.toContainText('Due in');
    await expect(page.getByTestId('inc-status-reason')).toBeVisible();
    await expect(page.getByTestId('inc-status-reason')).not.toContainText('Unknown value');
    const seen = await page.evaluate(
      () => (window as unknown as { __unknownSeen: string[] }).__unknownSeen,
    );
    expect(seen, '"Unknown value" shown while the page loaded').toEqual([]);
  } finally {
    await admin.context.close();
  }
});

test('QA P2-03: Take refused by the group rule says why, naming the group', async ({ browser }) => {
  const admin = await open(browser, '/');
  try {
    const page = admin.page;
    const name = `E2E Take ${stamp()}`;
    // A group the administrator is not in (nobody is).
    const group = await call(page, 'POST', '/organization/groups', { body: { name } });
    expect(group.status(), await group.text()).toBe(201);
    const groupId = ((await group.json()) as { id: string }).id;
    const item = await incident(page, {
      subject: `E2E Take refused ${stamp()}`,
      group_id: groupId,
    });

    await page.goto(`/incidents/${item.id}`);
    await clickAction(page, 'inc-op-take');
    await expect(page.locator('.ant-message')).toContainText(
      `You are not in ${name}: only its members can take it.`,
      LIVE,
    );
    await expect(page.locator('body')).not.toContainText('Some fields need your attention.');
  } finally {
    await admin.context.close();
  }
});

test('QA P2-05: no error toast after a successful trash or merge', async ({ browser }) => {
  const admin = await open(browser, '/');
  try {
    const page = admin.page;
    // Move to trash: the page leaves for the list; nothing is refused on the way.
    const trashed = await incident(page, { subject: `E2E Trash me ${stamp()}` });
    await page.goto(`/incidents/${trashed.id}`);
    await clickAction(page, 'inc-op-delete');
    await page.locator('.ant-modal-confirm').getByRole('button', { name: 'Move to trash' }).click();
    await expectNoErrorAfter(page, 'Moved to the trash.');

    // Merge: the merged record stays on screen, closed; marking it read stays silent.
    const into = await incident(page, { subject: `E2E Merge target ${stamp()}` });
    const merged = await incident(page, { subject: `E2E Merge me ${stamp()}` });
    await page.goto(`/incidents/${merged.id}`);
    await clickAction(page, 'inc-op-merge');
    await page.getByTestId('inc-merge-into').click();
    await page.keyboard.type(into.display_id);
    await page
      .locator('.ant-select-dropdown:visible')
      .getByText(into.display_id, { exact: false })
      .first()
      .click();
    // Deterministic by setup: both incidents are created alike (the same requester and the same
    // default group), so nobody new would see the kept one, and the dialog says exactly that
    // (CI run 48525061815). This test is about the toast after a SUCCESSFUL merge, not the
    // audience preview, which has its own tests.
    await expect(page.getByTestId('inc-merge-nothing-wider')).toBeVisible(LIVE);
    const wider = page.getByTestId('inc-merge-wider-ok');
    if (await wider.isVisible()) await wider.check();
    await page.getByTestId('inc-merge-confirm').click();
    await expect(page.getByTestId('inc-moved')).toBeVisible(LIVE);
    await page.waitForTimeout(2_000);
    await expect(page.locator('.ant-notification-notice')).toHaveCount(0);
    await expect(page.locator('.ant-message-error')).toHaveCount(0);
    await expect(page.locator('body')).not.toContainText(
      'Closed and cancelled records cannot be changed.',
    );
  } finally {
    await admin.context.close();
  }
});

test('QA P2-07: the History "Automation" filter shows entries without crashing the page', async ({
  browser,
}) => {
  const admin = await open(browser, '/');
  try {
    const page = admin.page;
    const item = await incident(page, { subject: `E2E History filter ${stamp()}` });
    await page.goto(`/incidents/${item.id}`);
    await page.getByRole('tab', { name: /^History/ }).click();
    const history = page.getByTestId('inc-history');
    await expect(history.getByTestId('inc-history-entry').first()).toBeVisible(LIVE);

    await page.getByTestId('inc-history-filter').getByText('Automation', { exact: true }).click();
    await expect(page.getByText('Something went wrong on this page')).toHaveCount(0);
    await expect(history).toBeVisible();
    // Only automatic entries, or the empty state: never the page's crash screen.
    await expect(
      history.getByTestId('inc-history-entry').first().or(history.getByText('No changes yet.')),
    ).toBeVisible(LIVE);
    const entries = history.getByTestId('inc-history-entry');
    const shown = await entries.count();
    await expect(history.getByTestId('inc-history-automatic')).toHaveCount(shown);

    // And back: the other filters still work after it.
    await page.getByTestId('inc-history-filter').getByText('Everything', { exact: true }).click();
    await expect(history.getByTestId('inc-history-entry').first()).toBeVisible(LIVE);
    await expect(page.getByText('Something went wrong on this page')).toHaveCount(0);
  } finally {
    await admin.context.close();
  }
});
