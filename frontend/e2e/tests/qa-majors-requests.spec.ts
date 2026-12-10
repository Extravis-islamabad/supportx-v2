import { expect, test, type Browser, type Page } from '@playwright/test';

import { USERS } from '../stack';
import { clickAction, signInAs } from './helpers';

/**
 * QA 12-09 Majors on service requests and the catalog (parts 1 and 4), as regressions: a fixed
 * major must never come back silently. Test names start with the QA report's IDs
 * (2026-12-09-qa/part1-bugs.md, part4-bugs.md).
 *
 * Suite-owned data only: items, categories, groups and requests are named "E2E …"; the requests
 * go to the trash and the items are retired in afterAll (global-teardown removes the rest).
 */

const LIVE = { timeout: 8_000 };
const SCAN = { timeout: 60_000 };
const stamp = () => String(Date.now()).slice(-7);

interface Me {
  csrf_token: string;
  user: { id: string };
}

interface Made {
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

async function userId(page: Page, email: string): Promise<string> {
  const found = await page.request.get('/api/v1/users', { params: { q: email } });
  const person = ((await found.json()) as { items: { id: string }[] }).items[0];
  if (person === undefined) throw new Error(`${email} not found`);
  return person.id;
}

const items: string[] = [];
const requests: string[] = [];

/**
 * An item of the suite's own, with its E2E category and fulfilment group (the signed-in admin is
 * a member, so they can take and fulfil its requests). No approval: work starts at once.
 */
async function item(page: Page, name: string, extra: Record<string, unknown> = {}): Promise<Made> {
  const category = await call(page, 'POST', '/catalog/categories', {
    body: { names: { en: `${name} category` } },
  });
  expect(category.status(), await category.text()).toBe(201);
  const group = await call(page, 'POST', '/organization/groups', {
    body: { name: `${name} group` },
  });
  expect(group.status(), await group.text()).toBe(201);
  const groupId = ((await group.json()) as { id: string }).id;
  const joined = await call(
    page,
    'PUT',
    `/organization/groups/${groupId}/members/${(await me(page)).user.id}`,
  );
  expect([200, 204]).toContain(joined.status());
  const made = await call(page, 'POST', '/catalog/items', {
    body: {
      names: { en: name, ar: name },
      category_id: ((await category.json()) as { id: string }).id,
      group_id: groupId,
      status: 'published',
      default_priority: 'p3',
      ...extra,
    },
  });
  expect(made.status(), await made.text()).toBe(201);
  const result = (await made.json()) as Made;
  items.push(result.id);
  return result;
}

async function raise(page: Page, itemId: string, subject: string): Promise<Made> {
  const made = await call(page, 'POST', '/service-requests', {
    body: {
      subject,
      requester_id: (await me(page)).user.id,
      catalog_item_id: itemId,
      answers: {},
      confirm_lose_access: false,
    },
  });
  expect(made.status(), await made.text()).toBe(201);
  const result = (await made.json()) as Made;
  requests.push(result.id);
  return result;
}

test.afterAll(async ({ browser }) => {
  const admin = await open(browser, '/');
  for (const id of requests) {
    const found = await call(admin.page, 'GET', `/service-requests/${id}`);
    if (found.status() !== 200) continue;
    const { version } = (await found.json()) as Made;
    await call(admin.page, 'DELETE', `/service-requests/${id}`, { version });
  }
  for (const id of items) {
    const found = await call(admin.page, 'GET', `/catalog/items/${id}`);
    if (found.status() !== 200) continue;
    const { version, status } = (await found.json()) as Made & { status: string };
    if (status === 'published') {
      await call(admin.page, 'PATCH', `/catalog/items/${id}`, {
        body: { status: 'retired' },
        version,
      });
    }
  }
  await admin.context.close();
});

test('QA P1-01: files on a new service-request note show at once, with no reload', async ({
  browser,
}) => {
  test.setTimeout(120_000);
  const admin = await open(browser, '/');
  try {
    const page = admin.page;
    const tag = stamp();
    const made = await item(page, `E2E note files ${tag}`);
    const record = await raise(page, made.id, `E2E note files ${tag}`);
    await page.goto(`/requests/${record.id}`);
    await expect(page.locator('html')).toHaveAttribute('data-realtime-status', 'connected', LIVE);
    await page.getByTestId('sr-tab-conversation').click();
    await page.getByTestId('conv-add-note').click();
    const composer = page.getByTestId('conv-composer');
    const name = `e2e-note-${tag}.txt`;
    await composer
      .getByTestId('conv-attachments-drop')
      .locator('input[type="file"]')
      .setInputFiles({ name, mimeType: 'text/plain', buffer: Buffer.from('Kit handed over\n') });
    // Checked for malware, then ready.
    await expect(
      composer.getByTestId('conv-attachments').getByRole('button', { name: `Download: ${name}` }),
    ).toBeVisible(SCAN);
    await composer.getByTestId('conv-editor').click();
    await page.keyboard.type(`E2E note with a file ${tag}`);
    await page.getByTestId('conv-send').click();

    // The saved note shows its file straight away (it used to need a reload).
    const note = page.getByTestId('conv-entry').filter({ hasText: `E2E note with a file ${tag}` });
    await expect(note).toBeVisible(LIVE);
    await expect(note.getByTestId('conv-entry-files')).toContainText(name, LIVE);
  } finally {
    await admin.context.close();
  }
});

test('QA P4-02: a question key keeps its focus while typed, letter by letter', async ({
  browser,
}) => {
  test.fixme(true, 'QA P4-02: enable when #874 is on main');
  const admin = await open(browser, '/');
  try {
    const page = admin.page;
    const made = await item(page, `E2E question key ${stamp()}`);
    await page.goto(`/admin/catalog/items/${made.id}`);
    await page.getByRole('tab', { name: 'Form' }).click();
    await page.getByTestId('cat-question-add').click();
    await page.getByTestId('cat-question-0-label-en').fill('Kit type');
    const key = page.getByTestId('cat-question-0-key');
    await key.click();
    await key.press('ControlOrMeta+a');
    await key.pressSequentially('kit_type', { delay: 50 });
    await expect(key).toHaveValue('kit_type');
    await expect(key).toBeFocused();
  } finally {
    await admin.context.close();
  }
});

test('QA P4-03: Publish after my own "Save who can request it" publishes, with no false conflict', async ({
  browser,
}) => {
  test.fixme(true, 'QA P4-03: enable when #874 is on main');
  const admin = await open(browser, '/');
  try {
    const page = admin.page;
    const made = await item(page, `E2E own save ${stamp()}`, { status: 'draft' });
    await page.goto(`/admin/catalog/items/${made.id}`);
    await page.getByRole('tab', { name: 'Who can request it' }).click();
    await page.getByTestId('audience-add').click();
    await page.getByTestId('audience-kind-0').click();
    await page
      .locator('.ant-select-dropdown:visible')
      .getByText('Person', { exact: true })
      .first()
      .click();
    await page.getByTestId('audience-principal-0').click();
    await page.keyboard.type(USERS.admin.first);
    await page
      .locator('.ant-select-dropdown:visible')
      .getByText(`${USERS.admin.first} ${USERS.admin.last}`)
      .first()
      .click();
    await page.getByTestId('audience-save').click();
    // The save says so (it said nothing).
    await expect(page.locator('.ant-message')).toContainText('Saved.', LIVE);

    await page.getByRole('tab', { name: 'Publishing' }).click();
    await page.getByTestId('cat-publish').click();
    await expect(page.getByTestId(`cat-status-${made.id}`)).toHaveText('Published', LIVE);
    // My own save is not "someone else changed this".
    await expect(page.getByText(/saved it at/)).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Reload their version' })).toHaveCount(0);
  } finally {
    await admin.context.close();
  }
});

test('QA P4-05: raising for a person outside the item\'s audience says so at "Requested for"', async ({
  browser,
}) => {
  test.fixme(true, 'QA P4-05: enable when #874 is on main');
  const admin = await open(browser, '/');
  try {
    const page = admin.page;
    const made = await item(page, `E2E only for Adel ${stamp()}`);
    // Only the suite admin may request it.
    const audience = `/catalog/items/${made.id}/audience`;
    const current = (await (await call(page, 'GET', audience)).json()) as { version: number };
    const limited = await call(page, 'PUT', audience, {
      version: current.version,
      body: {
        rules: [
          { effect: 'include', principal_kind: 'user', principal_id: (await me(page)).user.id },
        ],
      },
    });
    expect(limited.status(), await limited.text()).toBe(200);

    // Requested for Lina, who is not in its audience.
    const lina = await userId(page, USERS.limited.email);
    await page.goto(`/requests/new?item=${made.id}&requester=${lina}`);
    await page.getByTestId('sr-subject').fill(`E2E not for Lina ${stamp()}`);
    await page.getByTestId('sr-send').click();

    const field = page.locator('.ant-form-item').filter({ hasText: 'Requested for' });
    await expect(field).toContainText(
      "This item isn't available to the person you're requesting for.",
      LIVE,
    );
    await expect(page.locator('body')).not.toContainText('Some fields need your attention.');
    await expect(page).toHaveURL(/\/requests\/new/);
  } finally {
    await admin.context.close();
  }
});

test('QA P4-06: saved task fields show at once, and ticking the task after is no false conflict', async ({
  browser,
}) => {
  test.fixme(true, 'QA P4-06: enable when #874 is on main');
  const admin = await open(browser, '/');
  try {
    const page = admin.page;
    const tag = stamp();
    const made = await item(page, `E2E task fields ${tag}`, {
      plan: [
        {
          title: { en: `E2E prepare kit ${tag}` },
          fields: [{ key: 'serial', label: { en: 'Serial number' }, kind: 'text' }],
        },
      ],
    });
    const record = await raise(page, made.id, `E2E task fields ${tag}`);
    await page.goto(`/requests/${record.id}`);
    // Someone on it, so ticking the task counts (D-154).
    await clickAction(page, 'inc-op-take', 'sr-actions');
    await page.getByTestId('sr-tab-tasks').click();

    await page.getByTestId('sr-task-parts-0').click();
    await page.getByTestId('sr-q-serial').fill(`E2E-SN-${tag}`);
    await page.getByTestId('plan-task-save-fields').click();
    await expect(page.getByTestId('plan-task-parts')).toHaveCount(0, LIVE);

    // Reopened: the saved value, not the old (empty) one.
    await page.getByTestId('sr-task-parts-0').click();
    await expect(page.getByTestId('sr-q-serial')).toHaveValue(`E2E-SN-${tag}`, LIVE);

    // Ticking the task works without a reload.
    const task = page.getByRole('checkbox', { name: `E2E prepare kit ${tag}` });
    await task.click();
    await expect(task).toBeChecked(LIVE);
    await expect(page.locator('body')).not.toContainText(
      'Someone else saved this item after you opened it.',
    );
  } finally {
    await admin.context.close();
  }
});

test('QA P4-07: a service request has a History tab, and its System view says "request" @smoke', async ({
  browser,
}) => {
  test.fixme(true, 'QA P4-07: enable when #874 is on main');
  const admin = await open(browser, '/');
  try {
    const page = admin.page;
    const tag = stamp();
    const made = await item(page, `E2E request history ${tag}`);
    const record = await raise(page, made.id, `E2E request history ${tag}`);
    await page.goto(`/requests/${record.id}`);
    // A change of its own, so the history has more than its creation.
    await clickAction(page, 'inc-op-take', 'sr-actions');

    await page.getByTestId('sr-tab-conversation').click();
    await page.getByTestId('conv-filter').getByText('System', { exact: true }).click();
    await expect(page.getByTestId('conv-timeline')).toBeVisible();
    await expect(page.getByTestId('conv-timeline')).not.toContainText('about this incident');

    await page.getByTestId('sr-tab-history').click();
    const history = page.getByTestId('inc-history');
    await expect(history.getByTestId('inc-history-entry').first()).toBeVisible(LIVE);
    await expect(history.getByTestId('inc-history-entry')).not.toHaveCount(1, LIVE);
    await expect(history).toContainText(`${USERS.admin.first} ${USERS.admin.last}`);
  } finally {
    await admin.context.close();
  }
});
