import { expect, test, type Browser, type Page } from '@playwright/test';

import { signInAs } from './helpers';

/**
 * QA 12-09 Majors in knowledge (part 6), as regressions: a fixed major must never come back
 * silently. Test names start with the QA report's IDs (2026-12-09-qa/part6-bugs.md).
 *
 * Suite-owned data only: the group, topic, articles and incident are "E2E …"; the articles and
 * incident go to the trash and the topic is removed in afterAll (global-teardown removes the
 * rest).
 */

const LIVE = { timeout: 8_000 };
const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i;
const stamp = () => Date.now().toString(36);

interface Me {
  csrf_token: string;
  user: { id: string };
}

async function me(page: Page): Promise<Me> {
  return (await (await page.request.get('/api/v1/auth/me')).json()) as Me;
}

async function call(page: Page, method: string, path: string, body?: unknown, version?: number) {
  const headers: Record<string, string> = { 'X-CSRF-Token': (await me(page)).csrf_token };
  if (version !== undefined) headers['If-Match'] = `"${String(version)}"`;
  if (method === 'POST') headers['Idempotency-Key'] = crypto.randomUUID();
  return page.request.fetch(`/api/v1${path}`, { method, data: body, headers });
}

async function open(browser: Browser, user: 'admin' | 'tech', path: string) {
  const context = await browser.newContext();
  const page = await context.newPage();
  await signInAs(page, user, path);
  return { context, page };
}

const made = { articles: [] as string[], incidents: [] as string[], topics: [] as string[] };

test.afterAll(async ({ browser }) => {
  const admin = await open(browser, 'admin', '/');
  for (const id of made.articles) {
    const found = await call(admin.page, 'GET', `/knowledge/articles/${id}`);
    if (found.status() !== 200) continue;
    const { version } = (await found.json()) as { version: number };
    await call(admin.page, 'DELETE', `/knowledge/articles/${id}`, undefined, version);
  }
  for (const id of made.incidents) {
    const found = await call(admin.page, 'GET', `/incidents/${id}`);
    if (found.status() !== 200) continue;
    const { version } = (await found.json()) as { version: number };
    await call(admin.page, 'DELETE', `/incidents/${id}`, undefined, version);
  }
  const topics = (await (await call(admin.page, 'GET', '/knowledge/topics')).json()) as {
    id: string;
    version: number;
  }[];
  for (const topic of topics.filter((t) => made.topics.includes(t.id))) {
    await call(admin.page, 'DELETE', `/knowledge/topics/${topic.id}`, undefined, topic.version);
  }
  await admin.context.close();
});

/**
 * A published English article: written by the technician in an E2E topic their E2E group sees,
 * approved by the admin (an author does not approve their own).
 */
async function published(admin: Page, tech: Page, title: string, type = 'how_to') {
  const tag = stamp();
  const techId = (await me(tech)).user.id;
  const group = await call(admin, 'POST', '/organization/groups', { name: `E2E KB ${tag}` });
  expect(group.status(), await group.text()).toBe(201);
  const groupId = ((await group.json()) as { id: string }).id;
  expect([200, 204]).toContain(
    (await call(admin, 'PUT', `/organization/groups/${groupId}/members/${techId}`)).status(),
  );
  const topic = await call(admin, 'POST', '/knowledge/topics', {
    names: { en: `E2E Topic ${tag}`, ar: `موضوع E2E ${tag}` },
    tech_all: false,
    tech_groups: [groupId],
  });
  expect(topic.status(), await topic.text()).toBe(201);
  const topicId = ((await topic.json()) as { id: string }).id;
  made.topics.push(topicId);

  const created = await call(tech, 'POST', '/knowledge/articles', {
    topic_id: topicId,
    type_code: type,
    title,
    body_html: '<p>Restart the VPN client and sign in again.</p>',
  });
  expect(created.status(), await created.text()).toBe(201);
  const article = (await created.json()) as {
    id: string;
    drafts: { en: { version: number } };
  };
  made.articles.push(article.id);
  const submitted = await call(
    tech,
    'POST',
    `/knowledge/articles/${article.id}/drafts/en/submit`,
    { note: 'Ready' },
    article.drafts.en.version,
  );
  expect(submitted.status(), await submitted.text()).toBe(200);
  const draft = (await submitted.json()) as { version: number };
  const approved = await call(
    admin,
    'POST',
    `/knowledge/articles/${article.id}/drafts/en/approve`,
    undefined,
    draft.version,
  );
  expect(approved.status(), await approved.text()).toBe(200);
  return article.id;
}

test('QA P6-01: article history reads in plain words, with no record UUID or raw code', async ({
  browser,
}) => {
  test.setTimeout(120_000);
  const admin = await open(browser, 'admin', '/');
  const tech = await open(browser, 'tech', '/');
  try {
    const tag = stamp();
    const id = await published(admin.page, tech.page, `E2E VPN history ${tag}`, 'troubleshooting');

    // Linked to an incident, and an Arabic draft started.
    const incident = await call(admin.page, 'POST', '/incidents', {
      subject: `E2E VPN drops ${tag}`,
      requester_id: (await me(admin.page)).user.id,
    });
    expect(incident.status(), await incident.text()).toBe(201);
    const record = (await incident.json()) as { id: string; display_id: string };
    made.incidents.push(record.id);
    const linked = await call(admin.page, 'POST', `/knowledge/articles/${id}/links`, {
      record_type: 'incident',
      record_id: record.id,
    });
    expect(linked.status(), await linked.text()).toBe(201);
    const arabic = await call(admin.page, 'POST', `/knowledge/articles/${id}/drafts/ar`);
    expect(arabic.status(), await arabic.text()).toBe(201);

    const page = admin.page;
    await page.goto(`/knowledge/articles/${id}`);
    await page.getByTestId('kb-tabs').getByRole('tab', { name: 'History' }).click();
    const history = page.getByTestId('kb-history');
    await expect(history).toContainText(`Linked to ${record.display_id}`, LIVE);
    await expect(history).toContainText('Arabic draft started');
    const text = await history.innerText();
    expect(text, 'a record UUID in the history').not.toMatch(UUID);
    expect(text).not.toContain(`incident:${record.id}`);
    expect(text).not.toMatch(/\bar:\d/); // "Draft: ar:1"
    expect(text).not.toMatch(/\b(how_to|troubleshooting|in_review)\b/); // codes, not labels
    // A status "changed" to itself says nothing.
    expect(text).not.toMatch(/In review → In review/);
  } finally {
    await Promise.all([admin.context.close(), tech.context.close()]);
  }
});

test('QA P6-03: an English-only article offers "Add Arabic version"', async ({ browser }) => {
  test.setTimeout(120_000);
  const admin = await open(browser, 'admin', '/');
  const tech = await open(browser, 'tech', '/');
  try {
    const id = await published(admin.page, tech.page, `E2E English only ${stamp()}`);
    const page = admin.page;
    await page.goto(`/knowledge/articles/${id}`);
    const add = page.getByTestId('kb-add-ar');
    await expect(add).toHaveText('Add Arabic version', LIVE);
    // The greyed-out language switch says why.
    await expect(
      page.getByTestId('kb-language').getByTitle('No Arabic version yet').first(),
    ).toBeAttached();
    // It leads to the Arabic draft (not started here: nothing is saved by opening it).
    await add.click();
    await expect(page).toHaveURL(new RegExp(`/knowledge/articles/${id}/edit/ar$`), LIVE);
  } finally {
    await Promise.all([admin.context.close(), tech.context.close()]);
  }
});
