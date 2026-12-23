import { expect, test, type Browser, type Page } from '@playwright/test';

import { USERS } from '../stack';
import { clickAction, signInAs } from './helpers';

/**
 * QA 12-09 Majors on problems, changes and releases (part 5), as regressions: a fixed major must
 * never come back silently. Test names start with the QA report's IDs
 * (2026-12-09-qa/part5-bugs.md).
 *
 * Suite-owned data only: incidents, problems, changes and releases are named "E2E …" and go to
 * the trash in afterAll (global-teardown removes them).
 */

const LIVE = { timeout: 15_000 };
const stamp = () => String(Date.now()).slice(-7);

interface Me {
  csrf_token: string;
  user: { id: string };
}

interface Made {
  id: string;
  display_id: string;
  version: number;
  status?: string;
  stage?: string;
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

async function made(page: Page, path: string, body: Record<string, unknown>): Promise<Made> {
  const response = await call(page, 'POST', path, { body });
  expect(response.status(), await response.text()).toBe(201);
  const result = (await response.json()) as Made;
  created.push([path, result.id]);
  return result;
}

async function current(page: Page, path: string, id: string): Promise<Made> {
  const found = await call(page, 'GET', `${path}/${id}`);
  expect(found.status(), await found.text()).toBe(200);
  return (await found.json()) as Made;
}

async function open(browser: Browser, user: 'admin' | 'tech', path: string) {
  const context = await browser.newContext();
  const page = await context.newPage();
  await signInAs(page, user, path);
  return { context, page };
}

async function userId(page: Page, email: string): Promise<string> {
  const found = await page.request.get('/api/v1/users', { params: { q: email } });
  const person = ((await found.json()) as { items: { id: string }[] }).items[0];
  if (person === undefined) throw new Error(`${email} not found`);
  return person.id;
}

/** [collection path, id] of everything made here, trashed at the end. */
const created: [string, string][] = [];

test.afterAll(async ({ browser }) => {
  const admin = await open(browser, 'admin', '/');
  for (const [path, id] of created.reverse()) {
    const found = await call(admin.page, 'GET', `${path}/${id}`);
    if (found.status() !== 200) continue;
    const { version } = (await found.json()) as Made;
    await call(admin.page, 'DELETE', `${path}/${id}`, { version });
  }
  await admin.context.close();
});

/** Open a record tab by name and wait until it is the one shown. */
async function tab(page: Page, tabs: string, name: string): Promise<void> {
  const wanted = page.getByTestId(tabs).getByRole('tab', { name, exact: true });
  await expect(async () => {
    await wanted.click();
    await expect(wanted).toHaveAttribute('aria-selected', 'true', { timeout: 2_000 });
  }).toPass(LIVE);
}

/** A move's button, on the bar or under More; its dialog opens. */
async function startMove(page: Page, bar: string, more: string, status: string): Promise<void> {
  const button = page.getByTestId(bar).getByTestId(`move-${status}`);
  if (!(await button.isVisible())) await page.getByTestId(more).click();
  await page.getByTestId(`move-${status}`).first().click();
  await expect(page.getByTestId('move-ok')).toBeVisible(LIVE);
}

async function confirmMove(page: Page): Promise<void> {
  await page.getByTestId('move-ok').click();
  await expect(page.getByTestId('move-ok')).toBeHidden(LIVE);
}

test('QA P5-01: an incident links to a problem that already exists', async ({ browser }) => {
  const admin = await open(browser, 'admin', '/');
  try {
    const page = admin.page;
    const tag = stamp();
    const requester = (await me(page)).user.id;
    const problem = await made(page, '/problems', {
      subject: `E2E Known VPN drops ${tag}`,
      requester_id: requester,
    });
    const incident = await made(page, '/incidents', {
      subject: `E2E VPN dropped again ${tag}`,
      requester_id: requester,
    });

    await page.goto(`/incidents/${incident.id}`);
    await clickAction(page, 'inc-op-link-problem');
    // The dialog itself, not antd's modal root (which carries the test id and reads as hidden).
    const dialog = page
      .getByRole('dialog')
      .filter({ has: page.getByTestId('inc-link-problem-pick') });
    await expect(dialog).toBeVisible(LIVE);
    await dialog.getByRole('combobox').click();
    await page.keyboard.type(`Known VPN drops ${tag}`);
    await page
      .locator('.ant-select-dropdown:visible')
      .getByText(problem.display_id, { exact: false })
      .first()
      .click();
    await dialog.getByRole('button', { name: 'Link', exact: true }).click();
    await expect(page.locator('.ant-message')).toContainText(
      `${incident.display_id} is linked to the problem.`,
      LIVE,
    );

    // The problem lists it, as if the problem had been made from it.
    await page.goto(`/problems/${problem.id}`);
    await expect(page.getByTestId('prb-incidents')).toContainText(incident.display_id, LIVE);
  } finally {
    await admin.context.close();
  }
});

test('QA P5-05: a normal change gets past plan approval once a change manager is named late', async ({
  browser,
}) => {
  test.setTimeout(180_000);
  const admin = await open(browser, 'admin', '/');
  const tech = await open(browser, 'tech', '/');
  try {
    const page = admin.page;
    const lina = await userId(page, USERS.limited.email);
    const techId = (await me(tech.page)).user.id;
    const change = await made(page, '/changes', {
      subject: `E2E late change manager ${stamp()}`,
      requester_id: lina,
      change_type: 'normal',
    });
    await page.goto(`/changes/${change.id}`);
    // The details panel offers the change owner (the Roles tab sends people there): a value that
    // edits in place, like every panel value (R5-UX-13/22), not a live select at rest.
    await expect(
      page.getByTestId('change-props').getByRole('button', { name: 'Edit Change owner' }),
    ).toBeVisible(LIVE);

    // Submission: accepted by the approval administrators (nobody is line manager here).
    await startMove(page, 'change-moves', 'change-more', 'submission_awaiting_acceptance');
    await confirmMove(page);
    await tab(page, 'change-tabs', 'Approvals');
    await page.getByTestId('change-approvals').locator('[data-testid$="-approve"]').first().click();
    await page.getByRole('dialog').getByRole('button', { name: 'Approve' }).click();
    await expect(page.getByTestId('change-rail')).toHaveAttribute('data-current', 'planning', LIVE);

    // Planning: a backout plan, then the plan's approval, which no change manager can give yet.
    await tab(page, 'change-tabs', 'Plans');
    await page.getByTestId('plan-backout-add').click();
    await page.getByTestId('plan-backout-editor').click();
    await page.keyboard.type('Restore the saved configuration.');
    await page.getByTestId('plan-backout-save').click();
    await expect(page.getByTestId('plan-backout')).toContainText('Restore the saved', LIVE);
    await startMove(page, 'change-moves', 'change-more', 'planning_awaiting_approval');
    await confirmMove(page);

    // Named on the Roles tab while the level waits: Erin joins it as an approver.
    await tab(page, 'change-tabs', 'Roles');
    const role = page.getByTestId('change-role-change_manager');
    await role.getByRole('combobox').click();
    await page.keyboard.type(USERS.tech.first);
    await page
      .locator('.ant-select-dropdown:visible')
      .getByText(`${USERS.tech.first} ${USERS.tech.last}`)
      .first()
      .click();
    await expect(role).toContainText(`${USERS.tech.first} ${USERS.tech.last}`, LIVE);
    await tab(page, 'change-tabs', 'Approvals');
    await expect(page.getByTestId('change-approvals')).toContainText(USERS.tech.last, LIVE);

    // Erin approves her row, and the change moves on past the plan's approval, live.
    const rows = (await (
      await call(tech.page, 'GET', `/changes/${change.id}/approvals`)
    ).json()) as {
      items: { id: string; approver_id: string | null; version: number; state: string }[];
    };
    const mine = rows.items.find((r) => r.approver_id === techId && r.state === 'pending');
    if (mine === undefined) throw new Error('the change manager named late did not join');
    const decided = await call(
      tech.page,
      'POST',
      `/changes/${change.id}/approvals/${mine.id}/decision`,
      { body: { decision: 'approve', comment: null }, version: mine.version },
    );
    expect(decided.status(), await decided.text()).toBe(200);
    await expect(page.getByTestId('change-rail')).not.toHaveAttribute(
      'data-current',
      'planning',
      LIVE,
    );
  } finally {
    await Promise.all([admin.context.close(), tech.context.close()]);
  }
});

test('QA P5-08: a standard release warns before Waiting for approval, and can then be approved', async ({
  browser,
}) => {
  test.setTimeout(120_000);
  const admin = await open(browser, 'admin', '/');
  try {
    const page = admin.page;
    const release = await made(page, '/releases', {
      subject: `E2E standard release ${stamp()}`,
      // Someone else's release, as P5-05's change is: the admin who raised it may never approve
      // it (self-approval is off, partial REQ-CHG-039 for every row, the fallback too), which left the
      // approve button hidden on #894's third run. Lina asks; the administrators decide.
      // Still a regression test: before #876 (8d45f2e03) a release's move into an approval had
      // no preview, so the "approval-preview" check below fails on that code first.
      requester_id: await userId(page, USERS.limited.email),
      // No type, as releases.spec.ts makes one: the create checks a type against the tenant's own
      // list, which refused both "standard" and "minor" on the e2e stack (422). The approval it
      // tests is set per stage, never per type, so the type does not matter here. "Standard" in
      // the QA report is the default release TEMPLATE (release_template.standard), which a
      // release made with no template follows: the bug's path.
    });
    const accepted = await call(page, 'POST', `/releases/${release.id}/moves`, {
      body: { to_status: 'submission_accepted' },
      version: release.version,
    });
    expect(accepted.status(), await accepted.text()).toBe(200);

    await page.goto(`/releases/${release.id}`);
    await expect(page.getByTestId('release-rail')).toHaveAttribute(
      'data-current',
      'planning',
      LIVE,
    );
    // The move says, before it is made, who would approve, or that nobody can yet.
    await startMove(page, 'release-moves', 'release-more', 'planning_waiting_approval');
    const preview = page.getByTestId('approval-preview');
    await expect(preview).toBeVisible(LIVE);
    await expect(preview).not.toBeEmpty();
    await confirmMove(page);
    await expect(page.getByTestId('release-awaiting-approval')).toBeVisible(LIVE);

    // And it can be approved: a pending decision someone here may give (the approval
    // administrators while nobody holds the role), never "waiting" for good.
    await tab(page, 'release-tabs', 'Approvals');
    const approve = page.getByTestId('release-approvals').locator('[data-testid$="-approve"]');
    await expect(approve.first()).toBeVisible(LIVE);
    await approve.first().click();
    await page.getByRole('dialog').getByRole('button', { name: 'Approve' }).click();
    await expect
      .poll(async () => (await current(page, '/releases', release.id)).status, LIVE)
      .not.toBe('planning_waiting_approval');
    await expect(page.getByTestId('release-awaiting-approval')).toHaveCount(0, LIVE);
  } finally {
    await admin.context.close();
  }
});
