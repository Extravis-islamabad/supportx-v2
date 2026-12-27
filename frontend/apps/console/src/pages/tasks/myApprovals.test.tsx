import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { afterEach, describe, expect, it } from 'vitest';

import { fakePermissions, fakeSession } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from '../../App';
import { consoleApi } from '../../test/api';

// WP-065 B2-UI: approvals of other records waiting for me, at the top of My tasks. Every kind
// the engine returns (a purchase order and a disposal here), only the inbox summary's facts,
// decided in place, live on my own channel, and hidden when nothing waits.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const viewOrders = {
  key: 'purchase_orders.view',
  scope: 'all' as const,
  scopes: ['all' as const],
  conditional: false,
};
const ME = fakeSession(
  { roles: ['technician'] },
  { permissions: [...fakePermissions('technician'), viewOrders] },
);
// An approver who can't open purchase orders: the same session, no purchase_orders.view.
const ME_NO_VIEW = fakeSession(
  { roles: ['technician'] },
  { permissions: fakePermissions('technician') },
);
const PO_ROW = 'a0000000-0000-7000-8000-0000000003b1';
const now = new Date().toISOString();

const po = {
  approval_id: PO_ROW,
  approval_version: 2,
  subject_kind: 'purchase_order',
  subject_id: 'a0000000-0000-7000-8000-0000000003b2',
  display_id: 'PO-2027-0007',
  title: 'Branch laptops',
  requester_id: null,
  for_id: null,
  on_behalf_of_id: null,
  stage: 1,
  round: 1,
  origin: 'individual',
  comments_required: false,
  created_at: now,
  state: 'pending',
  decided_at: null,
  summary: {
    title: 'Branch laptops',
    icon: 'cart',
    console_link: '/purchasing/orders/a0000000-0000-7000-8000-0000000003b2',
    portal_link: null,
    amount: '780000.00',
    currency: 'PKR',
    lines: [{ key: 'procurement.approval_summary.vendor', params: { vendor: 'Dell' } }],
  },
};

const disposal = {
  ...po,
  approval_id: 'a0000000-0000-7000-8000-0000000003b3',
  subject_kind: 'asset_disposal',
  subject_id: 'a0000000-0000-7000-8000-0000000003b4',
  display_id: 'DSP-3',
  title: 'Old printers',
  summary: {
    ...po.summary,
    title: 'Old printers',
    icon: null,
    console_link: null,
    amount: null,
    currency: null,
    lines: [],
  },
};

function Shown() {
  return (
    <ConfigProvider theme={{ token: { motion: false } }}>
      <App />
    </ConfigProvider>
  );
}

function api(items: () => object[], extra: Record<string, unknown> = {}, me = ME) {
  return consoleApi({
    me,
    routes: {
      'GET /api/v1/my-tasks': { body: [] },
      'GET /api/v1/approvals/subjects/mine': () => ({ body: { items: items(), people: {} } }),
      ...extra,
    },
  });
}

describe('approvals waiting for me, on My tasks (B2-UI)', () => {
  it('lists every kind with only its summary, and follows my channel live', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    let waiting: object[] = [po];
    const fake = api(() => waiting);
    restore = fake.restore;
    window.history.pushState({}, '', '/my-tasks');
    render(<Shown />);
    const card = await screen.findByTestId('my-approval-subject-PO-2027-0007');
    expect(card.textContent).toContain('Branch laptops');
    expect(card.textContent).toContain('Purchase order');
    expect(card.textContent).toMatch(/Asked \S/); // relative time reads "Asked 3 hours ago", never "since … ago"
    // Intl puts a no-break space between the code and the amount.
    expect(within(card).getByTestId('my-approval-subject-amount-PO-2027-0007').textContent).toMatch(
      /^PKR\s780,000$/,
    );
    expect(within(card).getByRole('link').getAttribute('href')).toBe(po.summary.console_link);
    expect(card.textContent).not.toContain('Dell'); // the card keeps to the D-184 facts it shows
    // A disposal waits too: a kind with no link and no amount still shows, by its label.
    waiting = [po, disposal];
    await waitFor(() => {
      expect(realtime.channels().some((c) => c.endsWith(`:user:${ME.user.id}`))).toBe(true);
    });
    act(() => {
      realtime.publish(`:user:${ME.user.id}`, { type: 'work_items.my_approvals_changed', ids: [] });
    });
    const other = await screen.findByTestId('my-approval-subject-DSP-3');
    expect(within(other).queryByRole('link')).toBeNull();
    expect(within(other).queryByTestId('my-approval-subject-amount-DSP-3')).toBeNull();
  });

  it('approves in place with the row version', async () => {
    setDefaultClientFactory(inertClientFactory);
    let waiting: object[] = [po];
    const fake = api(() => waiting, {
      [`POST /api/v1/approvals/${PO_ROW}/decision`]: () => {
        waiting = [];
        return {
          body: {
            approval_id: PO_ROW,
            subject_kind: 'purchase_order',
            subject_id: po.subject_id,
            state: 'approved',
            version: 3,
            completed: null,
          },
        };
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', '/my-tasks');
    render(<Shown />);
    fireEvent.click(await screen.findByTestId('my-approval-subject-approve-PO-2027-0007'));
    const dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Approve' }));
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/approvals/${PO_ROW}/decision`)).toHaveLength(1);
    });
    expect(
      fake.find('POST', `/api/v1/approvals/${PO_ROW}/decision`)[0]?.headers.get('If-Match'),
    ).toBe('"2"');
    // Decided: nothing waits any more, so the section goes.
    await waitFor(() => {
      expect(screen.queryByTestId('my-approvals')).toBeNull();
    });
  });

  it("has no link to an order the approver can't open, and still decides", async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = api(() => [po], {}, ME_NO_VIEW);
    restore = fake.restore;
    window.history.pushState({}, '', '/my-tasks');
    render(<Shown />);
    const card = await screen.findByTestId('my-approval-subject-PO-2027-0007');
    expect(card.textContent).toContain('Branch laptops');
    expect(within(card).queryByRole('link')).toBeNull();
    expect(within(card).getByTestId('my-approval-subject-approve-PO-2027-0007')).toBeTruthy();
  });

  it('an asset disposal: its icon, its kind, and a link to the asset only with assets.view', async () => {
    setDefaultClientFactory(inertClientFactory);
    const ASSET = 'a0000000-0000-7000-8000-0000000003c1';
    // WP-065 B9: the summary the assets module hands the engine (icon "asset").
    const asked = {
      ...disposal,
      summary: {
        title: 'Finance laptop (AST-7)',
        icon: 'asset',
        console_link: `/assets/${ASSET}`,
        portal_link: null,
        amount: '1250.00',
        currency: 'PKR',
        lines: [],
      },
    };
    const viewAssets = { ...viewOrders, key: 'assets.view' };
    const withAssets = fakeSession(
      { roles: ['technician'] },
      {
        permissions: [
          ...fakePermissions('technician').filter((p) => p.key !== 'assets.view'),
          viewAssets,
        ],
      },
    );
    let fake = api(() => [asked], {}, withAssets);
    restore = fake.restore;
    window.history.pushState({}, '', '/my-tasks');
    const { unmount } = render(<Shown />);
    let card = await screen.findByTestId('my-approval-subject-DSP-3');
    expect(card.textContent).toContain('Asset disposal');
    expect(card.textContent).toContain('Finance laptop (AST-7)');
    expect(within(card).getByTestId('catalog-icon').getAttribute('data-icon')).toBe('asset');
    expect(within(card).getByRole('link').getAttribute('href')).toBe(`/assets/${ASSET}`);
    unmount();
    restore();
    const noAssets = fakeSession(
      { roles: ['technician'] },
      { permissions: fakePermissions('technician').filter((p) => p.key !== 'assets.view') },
    );
    fake = api(() => [asked], {}, noAssets);
    restore = fake.restore;
    window.history.pushState({}, '', '/my-tasks');
    render(<Shown />);
    card = await screen.findByTestId('my-approval-subject-DSP-3');
    expect(within(card).queryByRole('link')).toBeNull();
    expect(within(card).getByTestId('my-approval-subject-approve-DSP-3')).toBeTruthy();
  });

  it('is hidden when nothing waits', async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = api(() => []);
    restore = fake.restore;
    window.history.pushState({}, '', '/my-tasks');
    render(<Shown />);
    await screen.findByTestId('my-tasks');
    await waitFor(() => {
      expect(fake.find('GET', '/api/v1/approvals/subjects/mine').length).toBeGreaterThan(0);
    });
    expect(screen.queryByTestId('my-approvals')).toBeNull();
  });
});
