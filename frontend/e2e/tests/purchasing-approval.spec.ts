import { expect, test, type Browser, type Page } from '@playwright/test';

import { SEEDED } from '../stack';
import { expectAccessible, signIn, signInAs } from './helpers';

/**
 * WP-065 B2 + B2-UI (demo steps 2-3): a purchase order in an approval band goes through two
 * stages, decided from each approver's own My tasks, while the buyer's open page follows live.
 *
 * Its own band only, removed at the end: [50,000,000, open) in the tenant's currency. Every other
 * purchasing journey stays below it (purchasing.spec submits 8,260,000), so for them an order is
 * still "approved at once" even while this test runs beside them. Stage 1: the e2e technician;
 * stage 2: the seeded technician (signed in only, never edited). The admin is the buyer: never
 * an approver of their own order (D-223), and the server refuses them too.
 */

const LIVE = { timeout: 5_000 };
const BAND_MIN = '50000000.00';

interface Me {
  csrf_token: string;
  user: { id: string; display_name: string };
}

async function me(page: Page): Promise<Me> {
  return (await (await page.request.get('/api/v1/auth/me')).json()) as Me;
}

async function send(
  page: Page,
  method: 'POST' | 'DELETE',
  path: string,
  data?: object,
  ifMatch?: string,
) {
  const { csrf_token } = await me(page);
  return page.request.fetch(`/api/v1${path}`, {
    method,
    data,
    headers: {
      'X-CSRF-Token': csrf_token,
      'Idempotency-Key': crypto.randomUUID(),
      ...(ifMatch === undefined ? {} : { 'If-Match': ifMatch }),
    },
  });
}

async function signedIn(browser: Browser, as: (page: Page) => Promise<void>) {
  const context = await browser.newContext();
  const page = await context.newPage();
  await as(page);
  await expect(page.locator('html')).toHaveAttribute('data-realtime-status', 'connected', LIVE);
  return { context, page };
}

interface InboxRow {
  approval_id: string;
  approval_version: number;
  subject_id: string;
}

interface Band {
  id: string;
  version: number;
  currency: string;
  min_total: string;
}

/** A band left by an interrupted run of this test (exactly its bounds) goes first. */
async function removeLeftover(admin: Page, currency: string): Promise<void> {
  const listed = await admin.request.get('/api/v1/procurement/approval-limits');
  const items = ((await listed.json()) as { items: Band[] }).items;
  for (const band of items.filter((b) => b.currency === currency && b.min_total === BAND_MIN)) {
    const gone = await send(
      admin,
      'DELETE',
      `/procurement/approval-limits/${band.id}`,
      undefined,
      `"${String(band.version)}"`,
    );
    expect(gone.status(), await gone.text()).toBe(204);
  }
}

test('purchase order: two approval stages from My tasks, the buyer following live', async ({
  browser,
}) => {
  test.setTimeout(240_000);
  const stamp = String(Date.now());
  const buyer = await signedIn(browser, (page) => signInAs(page, 'admin', '/purchasing'));
  const first = await signedIn(browser, (page) => signInAs(page, 'tech', '/my-tasks'));
  const second = await signedIn(browser, (page) =>
    signIn(page, SEEDED.tech.email, SEEDED.tech.password, '/my-tasks'),
  );
  let band: Band | undefined;
  try {
    const firstMe = await me(first.page);
    const secondMe = await me(second.page);
    // The order (a draft) first: its currency is the tenant's, the band's too.
    const vendor = await send(buyer.page, 'POST', '/procurement/vendors', {
      name: `E2E Dell ${stamp}`,
    });
    expect(vendor.status(), await vendor.text()).toBe(201);
    const made = await send(buyer.page, 'POST', '/procurement/purchase-orders', {
      title: `E2E branch laptops ${stamp}`,
      vendor_id: ((await vendor.json()) as { id: string }).id,
      lines: [
        { kind: 'asset', item_text: `Latitude ${stamp}`, quantity: 100, unit_cost: '600000' },
      ],
    });
    expect(made.status(), await made.text()).toBe(201);
    const order = (await made.json()) as { id: string; display_id: string; currency: string };
    await removeLeftover(buyer.page, order.currency);
    const limit = await send(buyer.page, 'POST', '/procurement/approval-limits', {
      currency: order.currency,
      min_total: BAND_MIN,
      max_total: null,
      stages: [
        { approvers: [{ kind: 'person', id: firstMe.user.id }], rule: 'any' },
        { approvers: [{ kind: 'person', id: secondMe.user.id }], rule: 'any' },
      ],
    });
    expect(limit.status(), await limit.text()).toBe(201);
    band = (await limit.json()) as Band;

    // The buyer submits from the order's page: it waits for stage 1, and offers them no button.
    await buyer.page.goto(`/purchasing/orders/${order.id}`);
    await buyer.page.getByTestId('purchase-order-submit').click();
    await expect(buyer.page.getByTestId('purchase-order-header-status')).toHaveText(
      'Waiting for approval',
    );
    const panel = buyer.page.getByTestId('purchase-order-approval');
    await expect(panel.getByTestId('purchase-order-approval-waiting')).toHaveText(
      `Waiting for ${firstMe.user.display_name}`,
      LIVE,
    );
    await expect(panel.getByTestId('purchase-order-approve')).toHaveCount(0);
    await expectAccessible(buyer.page, 'purchase order approval');

    // The server refuses the buyer even with the row in hand (not an approver of it). The row
    // comes from stage 1's own inbox: an approver need not be able to open the order itself.
    const inbox = await first.page.request.get('/api/v1/approvals/subjects/mine');
    expect(inbox.status(), await inbox.text()).toBe(200);
    const row = ((await inbox.json()) as { items: InboxRow[] }).items.find(
      (a) => a.subject_id === order.id,
    );
    expect(row, 'stage 1 has the order in their inbox').toBeDefined();
    const refused = await send(
      buyer.page,
      'POST',
      `/approvals/${row?.approval_id ?? ''}/decision`,
      { decision: 'approve' },
      `"${String(row?.approval_version)}"`,
    );
    expect(refused.status()).toBe(403);
    expect(((await refused.json()) as { code: string }).code).toBe('not_an_approver');

    // Stage 1's open My tasks gets the order live (no reload); they approve there, and the buyer's
    // page moves on its own.
    await expect(first.page.getByTestId(`my-approval-subject-${order.display_id}`)).toBeVisible(
      LIVE,
    );
    await first.page.getByTestId(`my-approval-subject-approve-${order.display_id}`).click();
    await first.page.getByRole('dialog').getByRole('button', { name: 'Approve' }).click();
    await expect(first.page.getByTestId(`my-approval-subject-${order.display_id}`)).toHaveCount(
      0,
      LIVE,
    );
    await expect(panel.getByTestId('purchase-order-approval-stage-1')).toContainText('Done', LIVE);
    await expect(panel.getByTestId('purchase-order-approval-stage-2')).toContainText('In progress');
    await expect(panel.getByTestId('purchase-order-approval-waiting')).toHaveText(
      `Waiting for ${secondMe.user.display_name}`,
    );

    // Stage 2 approves: the order is approved on the buyer's open page, no reload.
    await expect(second.page.getByTestId(`my-approval-subject-${order.display_id}`)).toBeVisible(
      LIVE,
    );
    await second.page.getByTestId(`my-approval-subject-approve-${order.display_id}`).click();
    await second.page.getByRole('dialog').getByRole('button', { name: 'Approve' }).click();
    await expect(buyer.page.getByTestId('purchase-order-header-status')).toHaveText(
      'Approved',
      LIVE,
    );
    await expect(panel.getByTestId('purchase-order-approval-stage-2')).toContainText(
      'Approved',
      LIVE,
    );
  } finally {
    if (band !== undefined) {
      const listed = await buyer.page.request.get('/api/v1/procurement/approval-limits');
      const now = ((await listed.json()) as { items: Band[] }).items.find((b) => b.id === band?.id);
      if (now !== undefined) {
        await send(
          buyer.page,
          'DELETE',
          `/procurement/approval-limits/${now.id}`,
          undefined,
          `"${String(now.version)}"`,
        );
      }
    }
    await buyer.context.close();
    await first.context.close();
    await second.context.close();
  }
});
