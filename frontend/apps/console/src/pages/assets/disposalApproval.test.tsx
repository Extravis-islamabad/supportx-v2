import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { afterEach, describe, expect, it } from 'vitest';

import type {
  AssetDisposalRequestCard,
  AssetDisposalRequestStatus,
  AssetRecord,
  AssetState,
} from '@supportx/api-client';
import type { FakeRoute } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from '../../App';
import { consoleApi, fakeSession, problem } from '../../test/api';

// WP-065 B9 (D-232): disposal approval on the asset page. The Dispose dialog follows the server
// into "Request disposal"; the request's card shows its status, values (cost only with the
// right), stages, and the next step for the person; live on the asset's channel; RTL in Arabic.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const ASSET = '01900000-0000-7000-8000-00000000d001';
const REQUEST = '01900000-0000-7000-8000-00000000d0a1';
const REQUESTER = '01900000-0000-7000-8000-0000000000c1';
const APPROVER = '01900000-0000-7000-8000-0000000000c2';
const ROW = '01900000-0000-7000-8000-0000000000c3';

const retired: AssetState = {
  id: '01900000-0000-7000-8000-00000000a004',
  code: 'retired',
  names: { en: 'Retired', ar: 'متقاعد' },
  category: 'retired',
  reason_required: false,
  is_default_for_category: true,
  system: false,
  sort: 0,
  version: 1,
};
const disposed: AssetState = {
  ...retired,
  id: '01900000-0000-7000-8000-00000000a005',
  code: 'disposed',
  names: { en: 'Disposed', ar: 'متخلَّص منه' },
  category: 'disposed',
};
const asset: AssetRecord = {
  id: ASSET,
  name: 'Finance laptop',
  loanable: false,
  product_id: '01900000-0000-7000-8000-00000000e001',
  product_type_id: '01900000-0000-7000-8000-00000000c001',
  state_id: retired.id,
  tag: 'AST-7',
  serial_number: 'CN0X7Q',
  discovered_serial: null,
  barcode: null,
  vendor_id: null,
  site_id: null,
  location: null,
  purchase_order_id: null,
  purchase_price: '1000.00',
  purchase_tax: '170.00',
  purchase_total: '1170.00',
  currency: 'PKR',
  acquired_on: null,
  warranty_expires_on: null,
  expires_on: null,
  description: null,
  custom: {},
  created_at: '2026-11-05T00:00:00Z',
  updated_at: '2026-11-05T00:00:00Z',
  version: 3,
};

function card(
  status: AssetDisposalRequestStatus,
  extra: Partial<AssetDisposalRequestCard> = {},
  request: Partial<AssetDisposalRequestCard['request']> = {},
): AssetDisposalRequestCard {
  const decided = status !== 'pending';
  return {
    approval_required: true,
    wipe_required: false,
    request: {
      id: REQUEST,
      asset_id: ASSET,
      status,
      round: 1,
      requester_id: REQUESTER,
      disposed_on: '2026-12-20',
      method: 'recycling',
      reason: 'End of life',
      cost: '1250.00',
      currency: 'PKR',
      cost_hidden: false,
      components: null,
      decided_at: decided ? '2026-12-22T10:00:00Z' : null,
      decided_by: decided ? APPROVER : null,
      disposal_id: null,
      created_at: '2026-12-21T09:00:00Z',
      version: 2,
      ...request,
    },
    stages: [
      {
        number: 1,
        rule: 'any',
        state: status === 'pending' ? 'current' : status === 'rejected' ? 'rejected' : 'approved',
        approvers: [
          {
            person_id: APPROVER,
            on_behalf_of_id: null,
            state:
              status === 'pending' ? 'pending' : status === 'rejected' ? 'rejected' : 'approved',
            decided_at: decided ? '2026-12-22T10:00:00Z' : null,
          },
        ],
      },
    ],
    mine: null,
    names: { [REQUESTER]: 'Rana Requester', [APPROVER]: 'Asad Approver' },
    ...extra,
  };
}

function api(
  found: () => AssetDisposalRequestCard | null,
  routes: Record<string, FakeRoute> = {},
  locale: 'en' | 'ar' = 'en',
) {
  return consoleApi({
    me: fakeSession({ roles: ['tenant_admin'], locale }),
    routes: {
      'GET /api/v1/assets/product-types': { body: [] },
      'GET /api/v1/assets/states': { body: [retired, disposed] },
      [`GET /api/v1/assets/${ASSET}`]: { body: asset, headers: { ETag: '"3"' } },
      [`GET /api/v1/assets/${ASSET}/history`]: { body: { items: [], next_cursor: null } },
      [`GET /api/v1/assets/${ASSET}/moves`]: {
        body: [
          { to_state_id: disposed.id, reason_required: false, required_fields: [], allowed: true },
        ],
      },
      // D-257: its type stores no data here (DisposalWipe.test.tsx covers the section).
      [`GET /api/v1/assets/${ASSET}/disposal-wipe`]: { body: { required: false, record: null } },
      [`GET /api/v1/assets/${ASSET}/disposal-request`]: () => {
        const body = found();
        // No request yet: a 200 with `request` null (never a 404), approval not asked for.
        return body?.request == null
          ? {
              body: {
                approval_required: body?.approval_required ?? false,
                wipe_required: false,
                request: null,
                stages: [],
                mine: null,
                names: {},
              },
            }
          : { body, headers: { ETag: `"${String(body.request.version)}"` } };
      },
      ...routes,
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

async function openDispose() {
  await screen.findByTestId('asset-move-open');
  fireEvent.click(screen.getByTestId('asset-actions-more'));
  const item = await screen.findByTestId('asset-dispose-open-menu');
  return item;
}

async function fillDialog(dialog: HTMLElement) {
  fireEvent.mouseDown(
    within(within(dialog).getByTestId('asset-dispose-method')).getByRole('combobox'),
  );
  fireEvent.click(await screen.findByTitle('Recycled'));
  fireEvent.change(within(dialog).getByTestId('asset-dispose-reason'), {
    target: { value: 'End of life' },
  });
  fireEvent.change(within(dialog).getByTestId('asset-dispose-cost'), {
    target: { value: '1250' },
  });
}

describe('disposal approval on the asset page (B9)', () => {
  it('a one-step disposal refused for approval becomes a request, the values kept', async () => {
    const fake = api(() => null, {
      [`POST /api/v1/assets/${ASSET}/dispose`]: {
        status: 409,
        body: problem(409, 'asset_disposal_needs_approval'),
      },
      [`POST /api/v1/assets/${ASSET}/disposal-requests`]: {
        status: 201,
        body: card('pending').request,
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', `/assets/${ASSET}`);
    render(<Shown />);
    fireEvent.click(await openDispose());
    const dialog = await screen.findByTestId('asset-dispose-dialog');
    expect(within(dialog).getByTestId('asset-dispose-approver')).toBeTruthy();
    await fillDialog(dialog);
    fireEvent.click(within(dialog).getByRole('button', { name: 'Dispose' }));
    // The server says approval applies: the same form asks for it now.
    expect((await within(dialog).findByTestId('asset-dispose-switched')).textContent).toContain(
      'needs approval',
    );
    expect(screen.getByText('Request disposal of Finance laptop')).toBeTruthy();
    expect(within(dialog).queryByTestId('asset-dispose-approver')).toBeNull();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Send request' }));
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/assets/${ASSET}/disposal-requests`)).toHaveLength(1);
    });
    const [sent] = fake.find('POST', `/api/v1/assets/${ASSET}/disposal-requests`);
    expect(sent?.headers.get('Idempotency-Key')).toMatch(/^[0-9a-f-]{36}$/);
    expect(sent?.body).toEqual({
      disposed_on: expect.any(String) as unknown,
      method: 'recycling',
      reason: 'End of life',
      cost: '1250.00',
      currency: 'PKR',
    });
    expect(fake.find('POST', `/api/v1/assets/${ASSET}/dispose`)).toHaveLength(1);
  });

  it('an asset that had a request asks for approval at once; fitted components are asked', async () => {
    let raised = 0;
    const fake = api(() => card('rejected'), {
      [`POST /api/v1/assets/${ASSET}/disposal-requests`]: () => {
        raised += 1;
        return raised === 1
          ? { status: 409, body: problem(409, 'asset_has_components', { params: { count: 2 } }) }
          : { status: 201, body: card('pending').request };
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', `/assets/${ASSET}`);
    render(<Shown />);
    const item = await openDispose();
    expect(item.textContent).toBe('Request disposal');
    fireEvent.click(item);
    const dialog = await screen.findByTestId('asset-dispose-dialog');
    expect(within(dialog).queryByTestId('asset-dispose-approver')).toBeNull();
    await fillDialog(dialog);
    fireEvent.click(within(dialog).getByRole('button', { name: 'Send request' }));
    const question = await within(dialog).findByTestId('asset-dispose-components');
    fireEvent.click(within(question).getByLabelText('Dispose of them with it'));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Send request' }));
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/assets/${ASSET}/disposal-requests`)).toHaveLength(2);
    });
    expect(fake.find('POST', `/api/v1/assets/${ASSET}/disposal-requests`)[1]?.body).toMatchObject({
      components: 'dispose',
    });
    expect(fake.find('POST', `/api/v1/assets/${ASSET}/dispose`)).toHaveLength(0);
  });

  it.each([
    ['pending', 'Awaiting approval', 'warning', true, false],
    ['approved', 'Approved', 'success', true, true],
    ['rejected', 'Rejected', 'error', false, false],
    ['withdrawn', 'Withdrawn', 'default', false, false],
    ['voided', 'No longer needed', 'default', false, false],
    ['completed', 'Disposed of', 'default', false, false],
  ] as const)(
    'a %s request: its tag, and Withdraw/Dispose only where they apply',
    async (status, text, tone, withdraws, disposes) => {
      const fake = api(() => card(status));
      restore = fake.restore;
      window.history.pushState({}, '', `/assets/${ASSET}`);
      render(<Shown />);
      const shown = await screen.findByTestId('asset-disposal-request');
      const tag = within(shown).getByTestId('asset-disposal-request-status');
      expect(tag.textContent).toBe(text);
      expect(tag.getAttribute('data-tone')).toBe(tone);
      expect(within(shown).getByTestId('asset-disposal-request-requester').textContent).toBe(
        'Rana Requester',
      );
      expect(within(shown).getByText('Recycled')).toBeTruthy();
      expect(within(shown).getByTestId('asset-disposal-request-cost').textContent).toContain(
        '1,250',
      );
      expect(within(shown).queryByTestId('asset-disposal-request-withdraw') !== null).toBe(
        withdraws,
      );
      expect(within(shown).queryByTestId('asset-disposal-request-dispose') !== null).toBe(disposes);
      // Not an approver here: no decision buttons.
      expect(within(shown).queryByTestId('asset-disposal-approve')).toBeNull();
      // An open request is carried on from its card, never a second one.
      fireEvent.click(screen.getByTestId('asset-actions-more'));
      await screen.findByTestId('asset-trash-menu');
      expect(screen.queryByTestId('asset-dispose-open-menu') !== null).toBe(
        !(withdraws || disposes),
      );
    },
  );

  it('without assets.view_financials the cost reads "Cost hidden"', async () => {
    const fake = api(() => card('pending', {}, { cost: null, currency: null, cost_hidden: true }));
    restore = fake.restore;
    window.history.pushState({}, '', `/assets/${ASSET}`);
    render(<Shown />);
    const cost = await screen.findByTestId('asset-disposal-request-cost');
    expect(cost.textContent).toBe('Cost hidden');
  });

  it('the approver decides from the card with the row version', async () => {
    const mine = { approval_id: ROW, version: 4, comments_required: false, on_behalf_of_id: null };
    let current = card('pending', { mine });
    const fake = api(() => current, {
      [`POST /api/v1/approvals/${ROW}/decision`]: () => {
        current = card('approved');
        return {
          body: {
            approval_id: ROW,
            subject_kind: 'asset_disposal',
            subject_id: REQUEST,
            state: 'approved',
            version: 5,
            completed: 'approved',
          },
        };
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', `/assets/${ASSET}`);
    render(<Shown />);
    const shown = await screen.findByTestId('asset-disposal-request');
    expect(within(shown).getByTestId('asset-disposal-reject')).toBeTruthy();
    fireEvent.click(within(shown).getByTestId('asset-disposal-approve'));
    const dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Approve' }));
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/approvals/${ROW}/decision`)).toHaveLength(1);
    });
    expect(fake.find('POST', `/api/v1/approvals/${ROW}/decision`)[0]?.headers.get('If-Match')).toBe(
      '"4"',
    );
    await waitFor(() => {
      expect(screen.getByTestId('asset-disposal-request-status').textContent).toBe('Approved');
    });
    expect(screen.queryByTestId('asset-disposal-approve')).toBeNull();
  });

  it('Dispose shows the approved values, then carries the request out with If-Match', async () => {
    const fake = api(() => card('approved'), {
      [`POST /api/v1/assets/${ASSET}/disposal-requests/${REQUEST}/complete`]: {
        body: { ...card('completed').request, version: 3 },
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', `/assets/${ASSET}`);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId('asset-disposal-request-dispose'));
    const summary = await screen.findByTestId('asset-disposal-request-summary');
    expect(within(summary).getByText('Dispose of Finance laptop as approved')).toBeTruthy();
    expect(within(summary).getByText('End of life')).toBeTruthy();
    // Locked: nothing to type in.
    expect(within(summary).queryByRole('textbox')).toBeNull();
    fireEvent.click(screen.getByTestId('asset-disposal-request-confirm'));
    const path = `/api/v1/assets/${ASSET}/disposal-requests/${REQUEST}/complete`;
    await waitFor(() => {
      expect(fake.find('POST', path)).toHaveLength(1);
    });
    expect(fake.find('POST', path)[0]?.headers.get('If-Match')).toBe('"2"');
  });

  it('Withdraw asks first, then withdraws with If-Match', async () => {
    const fake = api(() => card('pending'), {
      [`POST /api/v1/assets/${ASSET}/disposal-requests/${REQUEST}/withdraw`]: {
        body: { ...card('withdrawn').request, version: 3 },
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', `/assets/${ASSET}`);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId('asset-disposal-request-withdraw'));
    const path = `/api/v1/assets/${ASSET}/disposal-requests/${REQUEST}/withdraw`;
    expect(fake.find('POST', path)).toHaveLength(0);
    const confirm = await screen.findByText(
      'Withdraw this disposal request? The approvers will no longer be asked.',
    );
    const pop = confirm.closest('.ant-popover');
    if (!(pop instanceof HTMLElement)) throw new Error('no confirm');
    fireEvent.click(within(pop).getByRole('button', { name: 'Withdraw request' }));
    await waitFor(() => {
      expect(fake.find('POST', path)).toHaveLength(1);
    });
    expect(fake.find('POST', path)[0]?.headers.get('If-Match')).toBe('"2"');
  });

  it("follows the asset's channel: a decision elsewhere refetches the card", async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    let current = card('pending');
    const fake = api(() => current);
    restore = fake.restore;
    window.history.pushState({}, '', `/assets/${ASSET}`);
    render(<Shown />);
    expect((await screen.findByTestId('asset-disposal-request-status')).textContent).toBe(
      'Awaiting approval',
    );
    await waitFor(() => {
      expect(realtime.channels()).toContain(`t:${fakeSession().tenant.id}:asset:${ASSET}`);
    });
    current = card('rejected');
    act(() => {
      realtime.publish(`:asset:${ASSET}`, {
        type: 'asset.changed',
        ids: [ASSET, REQUEST],
        fields: ['disposal_request'],
      });
    });
    await waitFor(() => {
      expect(screen.getByTestId('asset-disposal-request-status').textContent).toBe('Rejected');
    });
  });

  it('reads right to left in Arabic, with no raw code or ID', async () => {
    const mine = { approval_id: ROW, version: 4, comments_required: false, on_behalf_of_id: null };
    const fake = api(() => card('pending', { mine }), {}, 'ar');
    restore = fake.restore;
    window.history.pushState({}, '', `/assets/${ASSET}`);
    render(<Shown />);
    const shown = await screen.findByTestId('asset-disposal-request');
    await waitFor(() => {
      expect(document.documentElement.dir).toBe('rtl');
    });
    expect(within(shown).getByTestId('asset-disposal-request-status').textContent).toBe(
      'بانتظار الموافقة',
    );
    expect(within(shown).getByTestId('asset-disposal-approval-stage-1').textContent).toContain(
      'المرحلة 1',
    );
    const text = shown.textContent;
    for (const raw of ['pending', 'recycling', 'current', 'any', REQUESTER, APPROVER, REQUEST]) {
      expect(text).not.toContain(raw);
    }
  });
});
