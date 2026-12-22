import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { afterEach, describe, expect, it } from 'vitest';

import { fakePermissions, fakeSession } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from '../../App';
import { consoleApi } from '../../test/api';

// WP-065 B2-UI (demo steps 2-3): the order's approval on its own page. Only the person whose
// decision the server would take sees Approve/Reject; the buyer reads who it waits for; each vote
// moves the open page live; a refusal is said in words; a resubmitted order says its round.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const ORDER = 'a0000000-0000-7000-8000-0000000002a1';
const LEAD = 'a0000000-0000-7000-8000-0000000002a2';
const FINANCE = 'a0000000-0000-7000-8000-0000000002a3';
const ROW = 'a0000000-0000-7000-8000-0000000002a4';
const now = new Date().toISOString();

const order = {
  id: ORDER,
  display_id: 'PO-2027-0007',
  title: 'Branch laptops',
  status: 'pending_approval',
  vendor_id: null,
  contract_id: null,
  requester_id: LEAD,
  cost_centre: null,
  cost_centre_id: null,
  deliver_site_id: null,
  deliver_note: null,
  needed_by: null,
  currency: 'PKR',
  tax_rate: '0.00',
  subtotal: '780000.00',
  tax_amount: '0.00',
  total: '780000.00',
  notes: null,
  status_changed_at: null,
  created_at: now,
  created_by: LEAD,
  updated_at: now,
  deleted_at: null,
  version: 3,
  lines: [],
  line_count: 0,
  actions: [],
  names: {},
};

const NAMES = { [LEAD]: 'Mariam Javed', [FINANCE]: 'Rukhsana Tahir' };

function stageOne(mine: object | null = null, round = 1) {
  return {
    round,
    stages: [
      {
        number: 1,
        rule: 'any',
        state: 'current',
        approvers: [{ person_id: LEAD, on_behalf_of_id: null, state: 'pending', decided_at: null }],
      },
      {
        number: 2,
        rule: 'any',
        state: 'waiting',
        approvers: [
          { person_id: FINANCE, on_behalf_of_id: null, state: 'waiting', decided_at: null },
        ],
      },
    ],
    mine,
    names: NAMES,
  };
}

const stageTwo = {
  round: 1,
  stages: [
    {
      number: 1,
      rule: 'any',
      state: 'done',
      approvers: [{ person_id: LEAD, on_behalf_of_id: null, state: 'approved', decided_at: now }],
    },
    {
      number: 2,
      rule: 'any',
      state: 'current',
      approvers: [
        { person_id: FINANCE, on_behalf_of_id: null, state: 'pending', decided_at: null },
      ],
    },
  ],
  mine: null,
  names: NAMES,
};

const grant = (key: string) => ({
  key,
  scope: 'all' as const,
  scopes: ['all' as const],
  conditional: false,
});

const person = (locale: 'en' | 'ar' = 'en') =>
  fakeSession(
    { roles: ['technician'], locale },
    { permissions: [...fakePermissions('technician'), grant('purchase_orders.view')] },
  );

function api(
  approval: () => object,
  extra: Record<string, unknown> = {},
  locale: 'en' | 'ar' = 'en',
) {
  return consoleApi({
    me: person(locale),
    routes: {
      [`GET /api/v1/procurement/purchase-orders/${ORDER}`]: {
        body: order,
        headers: { ETag: '"3"' },
      },
      [`GET /api/v1/procurement/purchase-orders/${ORDER}/approval`]: () => ({ body: approval() }),
      [`GET /api/v1/procurement/purchase-orders/${ORDER}/receipts`]: { body: [] },
      ...extra,
    },
  });
}

function Shown() {
  return (
    <ConfigProvider theme={{ token: { motion: false } }}>
      <App />
    </ConfigProvider>
  );
}

describe("the order's approval (B2-UI)", () => {
  it('the buyer sees who it waits for, never a button, and each vote moves the page live', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    let current: object = stageOne();
    const fake = api(() => current);
    restore = fake.restore;
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    const panel = await screen.findByTestId('purchase-order-approval');
    expect(within(panel).getByTestId('purchase-order-approval-waiting').textContent).toBe(
      'Waiting for Mariam Javed',
    );
    expect(within(panel).queryByTestId('purchase-order-approve')).toBeNull();
    expect(within(panel).queryByTestId('purchase-order-reject')).toBeNull();
    expect(within(panel).getByTestId('purchase-order-approval-stage-2').textContent).toContain(
      'Not started',
    );
    // Stage 1 approves elsewhere: the order's channel says so, the page follows.
    await waitFor(() => {
      expect(realtime.channels()).toContain(`t:${fakeSession().tenant.id}:purchase_order:${ORDER}`);
    });
    current = stageTwo;
    act(() => {
      realtime.publish(`:purchase_order:${ORDER}`, {
        type: 'procurement.purchase_order.approval_changed',
        ids: [ORDER],
      });
    });
    await waitFor(() => {
      expect(screen.getByTestId('purchase-order-approval-stage-1').textContent).toContain('Done');
    });
    expect(screen.getByTestId('purchase-order-approval-waiting').textContent).toBe(
      'Waiting for Rukhsana Tahir',
    );
  });

  it('the approver approves with the row version; the server gets exactly that row', async () => {
    setDefaultClientFactory(inertClientFactory);
    const mine = { approval_id: ROW, version: 4, comments_required: false, on_behalf_of_id: null };
    let current: object = stageOne(mine);
    const fake = api(() => current, {
      [`POST /api/v1/approvals/${ROW}/decision`]: () => {
        current = stageTwo;
        return {
          body: {
            approval_id: ROW,
            subject_kind: 'purchase_order',
            subject_id: ORDER,
            state: 'approved',
            version: 5,
            completed: null,
          },
        };
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId('purchase-order-approve'));
    const dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Approve' }));
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/approvals/${ROW}/decision`)).toHaveLength(1);
    });
    const [sent] = fake.find('POST', `/api/v1/approvals/${ROW}/decision`);
    expect(sent?.headers.get('If-Match')).toBe('"4"');
    expect(sent?.body).toEqual({ decision: 'approve', comment: null, private: false });
    // The round refetches: stage 1 done, no buttons left for them.
    await waitFor(() => {
      expect(screen.getByTestId('purchase-order-approval-stage-1').textContent).toContain('Done');
    });
    expect(screen.queryByTestId('purchase-order-approve')).toBeNull();
  });

  it('a refusal is said in words, never a code', async () => {
    setDefaultClientFactory(inertClientFactory);
    const mine = { approval_id: ROW, version: 4, comments_required: false, on_behalf_of_id: null };
    const fake = api(() => stageOne(mine), {
      [`POST /api/v1/approvals/${ROW}/decision`]: {
        status: 403,
        body: { code: 'not_an_approver', message_key: 'errors.not_an_approver', params: {} },
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId('purchase-order-approve'));
    const dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Approve' }));
    const refused = await screen.findByTestId('purchase-order-approval-refused');
    expect(refused.textContent).toBe(
      'You are not one of the approvers here, so you can’t decide this.',
    );
    expect(refused.textContent).not.toContain('not_an_approver');
  });

  it('an active delegate decides on behalf of the approver, and the stage says so', async () => {
    setDefaultClientFactory(inertClientFactory);
    const DELEGATE = 'a0000000-0000-7000-8000-0000000002a5';
    const mine = { approval_id: ROW, version: 4, comments_required: false, on_behalf_of_id: LEAD };
    const delegated = {
      ...stageOne(mine),
      stages: [
        {
          number: 1,
          rule: 'any',
          state: 'current',
          approvers: [
            { person_id: DELEGATE, on_behalf_of_id: LEAD, state: 'pending', decided_at: null },
          ],
        },
      ],
      names: { ...NAMES, [DELEGATE]: 'Ayesha Khan' },
    };
    const fake = api(() => delegated);
    restore = fake.restore;
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    expect((await screen.findByTestId('purchase-order-approval-for')).textContent).toBe(
      'You decide on behalf of Mariam Javed',
    );
    expect(screen.getByTestId('purchase-order-approve')).toBeTruthy();
    expect(screen.getByTestId('purchase-order-approval-person').textContent).toContain(
      'Ayesha Khan, on behalf of Mariam Javed',
    );
  });

  it('a resubmitted order shows its latest round only, and says which', async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = api(() => stageOne(null, 2));
    restore = fake.restore;
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    expect((await screen.findByTestId('purchase-order-approval-round')).textContent).toBe(
      'Round 2',
    );
    expect(screen.getAllByTestId('purchase-order-approval-person')).toHaveLength(2);
  });

  it('reads right to left in Arabic', async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = api(() => stageOne(), {}, 'ar');
    restore = fake.restore;
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    const waiting = await screen.findByTestId('purchase-order-approval-waiting');
    await waitFor(() => {
      expect(document.documentElement.dir).toBe('rtl');
    });
    expect(waiting.textContent).toContain('بانتظار');
    expect(screen.getByTestId('purchase-order-approval-stage-1').textContent).toContain(
      'المرحلة 1',
    );
  });
});
