import { expect, test, type Browser, type Page } from '@playwright/test';

import { PORTAL_URL } from '../stack';
import { expectAccessible, signInAs } from './helpers';

/**
 * WP-060 S2 (REQ-KB-081, 082): a requester reads knowledge in the portal, end to end. A topic
 * shared with every requester holds one published article; the requester opens Knowledge from the
 * menu, finds the article by searching, opens it and says it helped. axe on the area and the
 * article page.
 *
 * WP-060 S3 (REQ-KB-083): from the article, "Still need help?" raises an incident with the
 * article's title and the last search; staff see the article on it as read by the requester.
 *
 * Suite-owned data only: an "E2E" topic and article, moved to the trash at the end; incidents
 * are named "E2E …", so the fixture teardown removes them.
 */

const LIVE = { timeout: 5_000 };

interface Me {
  csrf_token: string;
}

/** The API as the page's signed-in user (same session cookie, CSRF header, If-Match). */
async function call(page: Page, method: string, path: string, body?: unknown, version?: number) {
  const base = new URL(page.url()).origin;
  const me = (await (await page.request.get(`${base}/api/v1/auth/me`)).json()) as Me;
  const headers: Record<string, string> = { 'X-CSRF-Token': me.csrf_token };
  if (version !== undefined) headers['If-Match'] = `"${String(version)}"`;
  if (method === 'POST') headers['Idempotency-Key'] = crypto.randomUUID();
  return page.request.fetch(`${base}/api/v1${path}`, { method, data: body, headers });
}

/** Move the suite's article and topic to the trash (whatever the test got to). */
async function cleanUp(admin: Page, topic: string | undefined, article: string | undefined) {
  if (article !== undefined) {
    const found = await call(admin, 'GET', `/knowledge/articles/${article}`);
    if (found.status() === 200) {
      const { version } = (await found.json()) as { version: number };
      await call(admin, 'DELETE', `/knowledge/articles/${article}`, undefined, version);
    }
  }
  if (topic !== undefined) {
    const topics = await call(admin, 'GET', '/knowledge/topics');
    const row = ((await topics.json()) as { id: string; version: number }[]).find(
      (t) => t.id === topic,
    );
    if (row !== undefined) {
      await call(admin, 'DELETE', `/knowledge/topics/${topic}`, undefined, row.version);
    }
  }
}

async function open(browser: Browser, user: 'admin' | 'tech' | 'limited', path: string) {
  const context = await browser.newContext();
  const page = await context.newPage();
  await signInAs(page, user, path);
  return { context, page };
}

/** An article in the topic, written by the technician and approved by the admin (published). */
async function publish(admin: Page, tech: Page, topic: string, title: string): Promise<string> {
  const created = await call(tech, 'POST', '/knowledge/articles', {
    topic_id: topic,
    type_code: 'how_to',
    title,
    body_html: '<p>Open the VPN app and sign in with your work account.</p>',
  });
  expect(created.status(), await created.text()).toBe(201);
  const article = (await created.json()) as { id: string; drafts: { en: { version: number } } };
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

test('a requester opens Knowledge, searches, reads an article and votes (REQ-KB-081)', async ({
  browser,
}) => {
  test.setTimeout(180_000);
  const tag = Date.now().toString(36);
  const title = `E2E Portal VPN ${tag}`;
  const admin = await open(browser, 'admin', '/knowledge');
  const tech = await open(browser, 'tech', '/knowledge');
  const requester = await open(browser, 'limited', `${PORTAL_URL}/`);
  let topic: string | undefined;
  let article: string | undefined;
  try {
    const made = await call(admin.page, 'POST', '/knowledge/topics', {
      names: { en: `E2E Portal help ${tag}`, ar: `مساعدة البوابة E2E ${tag}` },
      requesters: 'all',
    });
    expect(made.status(), await made.text()).toBe(201);
    topic = ((await made.json()) as { id: string }).id;
    article = await publish(admin.page, tech.page, topic, title);

    const page = requester.page;
    await page
      .getByRole('navigation', { name: 'Main navigation' })
      .getByText('Knowledge', { exact: true })
      .click();
    await expect(page).toHaveURL(/\/knowledge$/);
    await expect(page.getByTestId('portal-kb-home')).toBeVisible();
    await expectAccessible(page, 'portal knowledge area');

    await page.getByLabel('Search knowledge').fill(title);
    const results = page.getByTestId('portal-kb-results');
    await expect(results.getByText(title)).toBeVisible(LIVE);
    await results.getByText(title).click();

    await expect(page).toHaveURL(new RegExp(`/knowledge/articles/${article}$`));
    await expect(page.getByTestId('portal-kb-title')).toHaveText(title);
    await expect(page.getByTestId('portal-kb-body')).toContainText('Open the VPN app');
    await expectAccessible(page, 'portal knowledge article');

    await page.getByTestId('portal-kb-vote-yes').click();
    await expect(page.getByTestId('portal-kb-voted')).toContainText(
      'You said this article helped',
      LIVE,
    );
  } finally {
    await cleanUp(admin.page, topic, article);
    for (const one of [admin, tech, requester]) await one.context.close();
  }
});

test('still need help: the incident raised from an article shows it as read (REQ-KB-083)', async ({
  browser,
}) => {
  test.setTimeout(180_000);
  const tag = Date.now().toString(36);
  // The article's title becomes the incident's subject: "E2E …", so the teardown removes it.
  const title = `E2E Still need help ${tag}`;
  const admin = await open(browser, 'admin', '/knowledge');
  const tech = await open(browser, 'tech', '/knowledge');
  const requester = await open(browser, 'limited', `${PORTAL_URL}/`);
  let topic: string | undefined;
  let article: string | undefined;
  try {
    const made = await call(admin.page, 'POST', '/knowledge/topics', {
      names: { en: `E2E Portal help ${tag}`, ar: `مساعدة البوابة E2E ${tag}` },
      requesters: 'all',
    });
    expect(made.status(), await made.text()).toBe(201);
    topic = ((await made.json()) as { id: string }).id;
    article = await publish(admin.page, tech.page, topic, title);

    // The requester searches, opens the article, and still needs help.
    const page = requester.page;
    await page.goto(`${PORTAL_URL}/knowledge`);
    await page.getByLabel('Search knowledge').fill(title);
    const results = page.getByTestId('portal-kb-results');
    await results.getByText(title).click(LIVE);
    await expect(page.getByTestId('portal-kb-title')).toHaveText(title);
    await expect(page.getByTestId('portal-kb-still-need-help')).toContainText('Still need help?');
    await page.getByTestId('portal-kb-report').click();

    // The form: the article's title as the subject, the search as the description (AC2).
    await expect(page).toHaveURL(/\/requests\/new\?/);
    await expect(page.getByTestId('portal-report-subject')).toHaveValue(title);
    await expect(page.getByTestId('portal-report-description')).toContainText(title);
    await page.getByTestId('portal-report-send').click();
    await expect(page).toHaveURL(/\/requests\/[0-9a-f-]{36}$/, LIVE);
    const incident = new URL(page.url()).pathname.split('/').at(-1) ?? '';

    // Staff see the article on the incident, as read by the requester before reporting (AC1).
    await admin.page.goto(`/incidents/${incident}`);
    const card = admin.page.getByTestId('kb-card');
    await expect(card).toContainText(title, LIVE);
    await expect(card).toContainText('Read by the requester before reporting');
  } finally {
    await cleanUp(admin.page, topic, article);
    for (const one of [admin, tech, requester]) await one.context.close();
  }
});
