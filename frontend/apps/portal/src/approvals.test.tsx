import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  fakeApi,
  fakeEntitlements,
  fakePortalInbox,
  fakeSession,
} from '@supportx/api-client/testing';

import {
  forgetNamespacesForTests,
  NAMESPACE_LOADERS,
  setNamespaceLoadersForTests,
} from '@supportx/labels';

import { App } from './App';

// WP-030: a requester-only approver decides in the portal (REQ-SR-022 AC2), from the inbox or
// from an e-mail link whose token travels only in the request body.

const RECORD = '01a1a2b3-0000-7000-8000-00000000c501';
const APPROVAL = '01a1a2b3-0000-7000-8000-00000000a001';
const PERSON = '01a1a2b3-0000-7000-8000-0000000000bb';
const TOKEN = 'A'.repeat(21) + '-_' + 'z'.repeat(20);
const BASE = {
  'GET /api/v1/auth/me': { body: fakeSession({ user_type: 'requester', roles: ['requester'] }) },
  'GET /api/v1/entitlements': { body: fakeEntitlements() },
  'GET /api/v1/announcements/feed': { body: { items: [], next_change_in_seconds: null } },
};
const WAITING = {
  items: [
    {
      approval_id: APPROVAL,
      approval_version: 1,
      record_id: RECORD,
      display_id: 'SR-7',
      subject: 'Laptop for Sara',
      requester_id: PERSON,
      on_behalf_of_id: null,
      catalog_item_id: null,
      comments_required: false,
      created_at: '2026-11-04T08:00:00Z',
    },
  ],
  people: { [PERSON]: { display_name: 'Sara Requester', email: 'sara@example.com' } },
};

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  window.sessionStorage.clear();
});

describe('portal: approvals', () => {
  it('lists what waits for me and approves with If-Match', async () => {
    window.history.pushState({}, '', '/approvals');
    const decision = `/api/v1/service-requests/${RECORD}/approvals/${APPROVAL}/decision`;
    const fake = fakeApi({
      ...BASE,
      'GET /api/v1/service-requests/my-approvals': { body: WAITING },
      'GET /api/v1/portal/approvals': {
        body: fakePortalInbox({ service_requests: WAITING }),
      },
      [`POST ${decision}`]: { body: {} },
    });
    restore = fake.restore;
    render(<App />);
    const row = await screen.findByTestId('portal-approval-SR-7');
    expect(within(row).getByText('For Sara Requester', { exact: false })).toBeDefined();
    expect(within(row).getByText('No estimate')).toBeDefined(); // no price: said, not left out
    fireEvent.click(within(row).getByRole('button', { name: 'Approve' }));
    const dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Approve' }));
    await waitFor(() => {
      expect(fake.find('POST', decision)).toHaveLength(1);
    });
    const [sent] = fake.find('POST', decision);
    expect(sent?.body).toEqual({ decision: 'approve', comment: null, private: false });
    expect(sent?.headers.get('If-Match')).toBe('"1"');
  });

  it('Reject stays active: with no reason it asks for one in the box (Haider, 12-15)', async () => {
    window.history.pushState({}, '', '/approvals');
    const decision = `/api/v1/service-requests/${RECORD}/approvals/${APPROVAL}/decision`;
    const fake = fakeApi({
      ...BASE,
      'GET /api/v1/service-requests/my-approvals': { body: WAITING },
      'GET /api/v1/portal/approvals': {
        body: fakePortalInbox({ service_requests: WAITING }),
      },
      [`POST ${decision}`]: { body: {} },
    });
    restore = fake.restore;
    render(<App />);
    fireEvent.click(await screen.findByTestId('portal-approval-reject-SR-7'));
    const dialog = await screen.findByRole('dialog');
    const reject = within(dialog).getByRole('button', { name: 'Reject' });
    expect((reject as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(reject);
    expect(await within(dialog).findByText('Add a comment to reject')).toBeDefined();
    expect(document.activeElement).toBe(within(dialog).getByTestId('portal-approval-comment'));
    expect(fake.find('POST', decision)).toHaveLength(0);
    fireEvent.change(within(dialog).getByTestId('portal-approval-comment'), {
      target: { value: 'Not this quarter' },
    });
    await waitFor(() => {
      // antd lets the help text fade out
      expect(within(dialog).queryByText('Add a comment to reject')).toBeNull();
    });
    fireEvent.click(reject);
    await waitFor(() => {
      expect(fake.find('POST', decision)).toHaveLength(1);
    });
    expect(fake.find('POST', decision)[0]?.body).toEqual({
      decision: 'reject',
      comment: 'Not this quarter',
      private: false,
    });
  });

  it('decides from an e-mail link: the token from the fragment, never in a URL', async () => {
    window.history.pushState({}, '', `/requests/approval-link#${TOKEN}`);
    const fake = fakeApi({
      ...BASE,
      'POST /api/v1/action-links/peek': {
        body: {
          action: 'service_request.approval',
          object_type: 'work_item_approval',
          object_id: APPROVAL,
          expires_at: '2026-11-07T08:00:00Z',
          summary: { display_id: 'SR-7', subject: 'Laptop for Sara', comments_required: false },
        },
      },
      'POST /api/v1/action-links/use': { body: { state: 'rejected', record_id: RECORD } },
    });
    restore = fake.restore;
    render(<App />);
    expect((await screen.findByTestId('approval-link-summary')).textContent).toContain('SR-7');
    expect(window.location.hash).toBe('');
    const reject = screen.getByTestId('approval-link-reject');
    // Haider, 12-15: Reject stays active; with no reason it asks for one where it is typed.
    expect((reject as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(reject);
    expect(await screen.findByText('Add a comment to reject')).toBeDefined();
    expect(document.activeElement).toBe(screen.getByTestId('approval-link-comment'));
    expect(fake.find('POST', '/api/v1/action-links/use')).toHaveLength(0);
    fireEvent.change(screen.getByTestId('approval-link-comment'), {
      target: { value: 'Not this quarter' },
    });
    fireEvent.click(reject);
    await screen.findByTestId('approval-link-done');
    const [used] = fake.find('POST', '/api/v1/action-links/use');
    expect(used?.body).toEqual({
      token: TOKEN,
      body: { decision: 'reject', comment: 'Not this quarter', private: false },
    });
    expect(used?.url.toString()).not.toContain(TOKEN);
  });

  it('a service request: its answers, its steps (an internal one unnamed), and withdraw', async () => {
    const ITEM = '01a1a2b3-0000-7000-8000-00000000c001';
    const me = fakeSession({ user_type: 'requester', roles: ['requester'] });
    window.history.pushState({}, '', `/service-requests/${RECORD}`);
    const withdraw = `/api/v1/service-requests/${RECORD}/withdraw`;
    const fake = fakeApi({
      ...BASE,
      'GET /api/v1/auth/me': { body: me },
      [`GET /api/v1/portal/service-requests/${RECORD}`]: {
        body: {
          id: RECORD,
          display_id: 'SR-7',
          subject: 'Laptop for Sara',
          portal_status: 'awaiting_approval',
          reach: 'own',
          requester_id: me.user.id,
          on_behalf_of_id: null,
          catalog_item_id: ITEM,
          answers: { model: 'air' },
          approval_status: 'pending',
          created_at: '2026-11-04T08:00:00Z',
          updated_at: '2026-11-04T08:00:00Z',
          resolution: null,
          version: 4,
        },
      },
      [`GET /api/v1/portal/service-requests/${RECORD}/steps`]: {
        body: {
          items: [
            { position: 1, title: 'Order the laptop', done: true },
            { position: 2, title: null, done: false },
          ],
          done: 1,
          total: 2,
        },
      },
      [`GET /api/v1/service-requests/${RECORD}/approvals`]: { body: { items: [], people: {} } },
      [`GET /api/v1/catalog/items/${ITEM}`]: {
        body: {
          id: ITEM,
          names: { en: 'New laptop' },
          questions: [{ key: 'model', label: { en: 'Model' }, kind: 'choice', required: true }],
        },
      },
      [`POST ${withdraw}`]: { body: { id: RECORD, status: 'canceled', version: 5 } },
    });
    restore = fake.restore;
    render(<App />);
    expect((await screen.findByTestId('portal-status')).textContent).toBe('Waiting for approval');
    await waitFor(() => {
      expect(screen.getByTestId('portal-service-request-answers').textContent).toContain('air');
    });
    const steps = await screen.findByTestId('portal-service-request-steps');
    expect(within(steps).getByText('Order the laptop')).toBeDefined();
    expect(within(steps).getByText('Step 2 of 2')).toBeDefined();
    // R-10: done, then next; nothing is being worked on while it waits for approval.
    expect(within(steps).getByTestId('portal-step-1-finish')).toBeDefined();
    expect(within(steps).getByTestId('portal-step-2-wait').textContent).toBe('Next');
    expect(steps.textContent).toContain('1 of 2 steps done');
    fireEvent.click(screen.getByTestId('portal-withdraw'));
    const dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Withdraw request' }));
    await waitFor(() => {
      expect(fake.find('POST', withdraw)).toHaveLength(1);
    });
    expect(fake.find('POST', withdraw)[0]?.headers.get('If-Match')).toBe('"4"');
  });

  it('QA 12-14 R4-2/R4-3/R4-4/R4-12: opened from Approvals, the approver decides on the request', async () => {
    const ITEM = '01a1a2b3-0000-7000-8000-00000000c001';
    window.history.pushState({}, '', `/service-requests/${RECORD}?from=approvals`);
    const decision = `/api/v1/service-requests/${RECORD}/approvals/${APPROVAL}/decision`;
    const fake = fakeApi({
      ...BASE,
      'GET /api/v1/service-requests/my-approvals': { body: WAITING },
      'GET /api/v1/portal/approvals': {
        body: fakePortalInbox({ service_requests: WAITING }),
      },
      [`GET /api/v1/portal/service-requests/${RECORD}`]: {
        body: {
          id: RECORD,
          display_id: 'SR-7',
          subject: 'Laptop for Sara',
          portal_status: 'awaiting_approval',
          reach: 'approver',
          requester_id: PERSON,
          on_behalf_of_id: null,
          catalog_item_id: ITEM,
          answers: { licence: 'no', app: 'Notepad++' },
          approval_status: 'pending',
          created_at: '2026-11-04T08:00:00Z',
          updated_at: '2026-11-04T08:00:00Z',
          resolution: null,
          version: 4,
        },
      },
      [`GET /api/v1/portal/service-requests/${RECORD}/steps`]: {
        body: { items: [], done: 0, total: 0 },
      },
      [`GET /api/v1/service-requests/${RECORD}/approvals`]: { body: { items: [], people: {} } },
      [`GET /api/v1/catalog/items/${ITEM}`]: {
        body: {
          id: ITEM,
          names: { en: 'Install software' },
          questions: [
            {
              key: 'licence',
              label: { en: 'Is a licence needed?' },
              kind: 'text',
              required: false,
            },
            { key: 'app', label: { en: 'Application' }, kind: 'text', required: false },
          ],
        },
      },
      [`POST ${decision}`]: { body: { id: APPROVAL, state: 'approved', version: 2 } },
    });
    restore = fake.restore;
    render(<App />);
    // R4-2: Approvals is the marked area, and the decision is on the page.
    const approve = await screen.findByTestId('portal-sr-approve');
    const marked = document.querySelector('nav .ant-menu-item-selected');
    expect(marked?.textContent).toBe('Approvals');
    expect(screen.getAllByRole('link', { name: 'Approvals' }).length).toBe(2); // nav and back
    // The browser tab says Approvals too, never "My service requests" (C-02 re-check).
    await waitFor(() => {
      expect(document.title.startsWith('Approvals')).toBe(true);
    });
    expect(document.title).not.toContain('My service requests');
    await waitFor(() => {
      expect(screen.getByTestId('portal-service-request-answers').textContent).toContain(
        'Notepad++',
      );
    });
    // R4-4: a question ending in "?" carries its own punctuation (no second colon is added).
    const licence = screen.getByText('Is a licence needed?');
    expect(licence.className).toContain('sx-own-colon');
    // R4-12: a typed answer is isolated from the line's direction.
    expect(screen.getByText('Notepad++').tagName).toBe('BDI');
    fireEvent.click(approve);
    // R4-3: the dialog names the request being decided.
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByTestId('portal-approval-decided-record').textContent).toBe(
      'SR-7 · Laptop for Sara',
    );
    fireEvent.click(within(dialog).getByRole('button', { name: 'Approve' }));
    await waitFor(() => {
      expect(fake.find('POST', decision)).toHaveLength(1);
    });
  });

  it('a fulfilled request asks the requester to confirm receipt (REQ-SR-059)', async () => {
    const me = fakeSession({ user_type: 'requester', roles: ['requester'] });
    window.history.pushState({}, '', `/service-requests/${RECORD}`);
    const confirm = `/api/v1/portal/service-requests/${RECORD}/resolution/confirm`;
    let confirmed = false;
    const fulfilled = {
      id: RECORD,
      display_id: 'SR-7',
      subject: 'Laptop for Sara',
      portal_status: 'resolved',
      reach: 'own',
      requester_id: me.user.id,
      on_behalf_of_id: null,
      catalog_item_id: null,
      answers: {},
      approval_status: 'approved',
      created_at: '2026-11-04T08:00:00Z',
      updated_at: '2026-11-04T09:00:00Z',
      resolution: '<p>Order the laptop</p>',
      version: 6,
    };
    const fake = fakeApi({
      ...BASE,
      'GET /api/v1/auth/me': { body: me },
      [`GET /api/v1/portal/service-requests/${RECORD}`]: () => ({
        body: confirmed ? { ...fulfilled, portal_status: 'closed', version: 7 } : fulfilled,
      }),
      [`GET /api/v1/portal/service-requests/${RECORD}/steps`]: {
        body: { items: [], done: 0, total: 0 },
      },
      [`GET /api/v1/service-requests/${RECORD}/approvals`]: { body: { items: [], people: {} } },
      [`POST ${confirm}`]: () => {
        confirmed = true;
        return { body: { ...fulfilled, portal_status: 'closed', version: 7 } };
      },
    });
    restore = fake.restore;
    render(<App />);
    const receipt = await screen.findByTestId('portal-receipt');
    expect(receipt.textContent).toContain('Order the laptop');
    fireEvent.click(within(receipt).getByTestId('portal-receipt-confirm'));
    await waitFor(() => {
      expect(fake.find('POST', confirm)).toHaveLength(1);
    });
    await waitFor(() => {
      expect(screen.getByTestId('portal-status').textContent).toBe('Closed');
    });
  });

  it('without sign-in: a confirmation page first, the decision only on a click (D-132)', async () => {
    window.history.pushState({}, '', `/approve?t=acme#${TOKEN}`);
    const fake = fakeApi({
      'POST /api/v1/public/action-links/peek': {
        body: {
          action: 'service_request.approval',
          object_type: 'work_item_approval',
          object_id: APPROVAL,
          expires_at: '2026-11-07T08:00:00Z',
          summary: { display_id: 'SR-9', subject: 'Desk for Omar', comments_required: false },
        },
      },
      'POST /api/v1/public/action-links/use': { body: { state: 'approved', record_id: RECORD } },
    });
    restore = fake.restore;
    render(<App />);
    expect((await screen.findByTestId('public-approval-summary')).textContent).toContain('SR-9');
    expect(window.location.hash).toBe('');
    expect(window.location.search).toBe('?t=acme'); // the tenant's slug is no secret
    expect(document.querySelector('meta[name="referrer"]')?.getAttribute('content')).toBe(
      'no-referrer',
    );
    const [peeked] = fake.find('POST', '/api/v1/public/action-links/peek');
    expect(peeked?.body).toEqual({ token: TOKEN, tenant: 'acme' });
    expect(fake.find('GET', '/api/v1/auth/me')).toHaveLength(0); // no session asked for
    expect(fake.find('POST', '/api/v1/public/action-links/use')).toHaveLength(0);
    fireEvent.click(screen.getByTestId('public-approval-approve'));
    await screen.findByTestId('public-approval-done');
    const [used] = fake.find('POST', '/api/v1/public/action-links/use');
    expect(used?.body).toEqual({
      token: TOKEN,
      tenant: 'acme',
      body: { decision: 'approve', comment: null, private: false },
    });
  });

  it("a purchase order's link shows its summary lines, the date as the reader writes it (lane B)", async () => {
    window.history.pushState({}, '', `/approve?t=acme#${TOKEN}`);
    const fake = fakeApi({
      'POST /api/v1/public/action-links/peek': {
        body: {
          action: 'service_request.approval',
          object_type: 'work_item_approval',
          object_id: APPROVAL,
          expires_at: '2026-11-07T08:00:00Z',
          summary: {
            subject_kind: 'purchase_order',
            display_id: 'PO-2027-0007',
            subject: 'Branch laptops',
            comments_required: false,
            can_decide: true,
            lines: [
              { key: 'procurement.approval_summary.vendor', params: { vendor: 'Dell' } },
              { key: 'procurement.approval_summary.needed_by', params: { date: '2026-12-18' } },
            ],
          },
        },
      },
    });
    restore = fake.restore;
    render(<App />);
    const summary = await screen.findByTestId('public-approval-summary');
    // The lines follow their labels (WP-066: procurement loads first on this page).
    const lines = (await within(summary).findAllByTestId('public-approval-line')).map(
      (line) => line.textContent,
    );
    expect(lines).toEqual(['Vendor: Dell', 'Needed by 18 Dec 2026']); // the day, never shifted
  });

  it("the order's facts that could not load are said to be missing, with Try again (#1062)", async () => {
    forgetNamespacesForTests();
    let offline = true;
    setNamespaceLoadersForTests({
      ...NAMESPACE_LOADERS,
      procurement: {
        en: () =>
          offline ? Promise.reject(new Error('offline')) : NAMESPACE_LOADERS.procurement.en(),
        ar: () => NAMESPACE_LOADERS.procurement.ar(),
        ur: () => NAMESPACE_LOADERS.procurement.ur(),
      },
    });
    try {
      window.history.pushState({}, '', `/approve?t=acme#${TOKEN}`);
      const fake = fakeApi({
        'POST /api/v1/public/action-links/peek': {
          body: {
            action: 'service_request.approval',
            object_type: 'work_item_approval',
            object_id: APPROVAL,
            expires_at: '2026-11-07T08:00:00Z',
            summary: {
              subject_kind: 'purchase_order',
              display_id: 'PO-2027-0007',
              subject: 'Branch laptops',
              comments_required: false,
              can_decide: true,
              lines: [{ key: 'procurement.approval_summary.vendor', params: { vendor: 'Dell' } }],
            },
          },
        },
      });
      restore = fake.restore;
      render(<App />);
      const failed = await screen.findByTestId('public-approval-line-failed');
      expect(failed.textContent).toContain("The order's details could not be loaded");
      expect(screen.queryByTestId('public-approval-line')).toBeNull();
      offline = false;
      fireEvent.click(within(failed).getByTestId('public-approval-line-retry'));
      expect((await screen.findByTestId('public-approval-line')).textContent).toBe('Vendor: Dell');
      expect(screen.queryByTestId('public-approval-line-failed')).toBeNull();
    } finally {
      setNamespaceLoadersForTests();
    }
  });

  it('deployed under /portal/ too: the page loads with no session (D-132, Cluster nightly)', async () => {
    window.history.pushState({}, '', `/portal/approve#${TOKEN}`);
    const fake = fakeApi({
      'POST /api/v1/public/action-links/peek': {
        body: {
          action: 'service_request.approval',
          object_type: 'work_item_approval',
          object_id: APPROVAL,
          expires_at: '2026-11-07T08:00:00Z',
          summary: { display_id: 'SR-9', subject: 'Desk for Omar', comments_required: false },
        },
      },
    });
    restore = fake.restore;
    render(<App />);
    expect((await screen.findByTestId('public-approval-summary')).textContent).toContain('SR-9');
    expect(fake.find('GET', '/api/v1/auth/me')).toHaveLength(0); // never the session gate
  });

  it('sends the person to sign in when the tenant requires it', async () => {
    window.history.pushState({}, '', `/approve#${TOKEN}`);
    const assign = vi.fn();
    const original = window.location;
    Object.defineProperty(window, 'location', {
      configurable: true,
      value: {
        href: original.href,
        origin: original.origin,
        hash: original.hash,
        pathname: original.pathname,
        search: original.search,
        assign,
      },
    });
    const fake = fakeApi({
      'POST /api/v1/public/action-links/peek': {
        status: 403,
        body: {
          type: 'about:blank',
          title: 'Forbidden',
          status: 403,
          code: 'action_link_sign_in_required',
          message_key: 'errors.action_link_sign_in_required',
          params: {},
          errors: [],
        },
      },
    });
    restore = () => {
      fake.restore();
      Object.defineProperty(window, 'location', { configurable: true, value: original });
    };
    render(<App />);
    await waitFor(() => {
      expect(assign).toHaveBeenCalledTimes(1);
    });
    const target = String(assign.mock.calls[0]?.[0]);
    expect(target).toContain('app=portal');
    expect(decodeURIComponent(target)).toContain('/requests/approval-link');
    // Lane B: the token never rides in the sign-in URL (access logs, the login state).
    expect(decodeURIComponent(target)).not.toContain(TOKEN);
    expect(target).not.toContain(TOKEN);
    expect(window.sessionStorage.getItem('supportx.approval_link')).toBe(TOKEN);
  });

  it('after signing in, the page takes the handed-over token and removes it at once', async () => {
    window.sessionStorage.setItem('supportx.approval_link', TOKEN);
    window.history.pushState({}, '', '/requests/approval-link');
    const fake = fakeApi({
      ...BASE,
      'POST /api/v1/action-links/peek': {
        body: {
          action: 'service_request.approval',
          object_type: 'work_item_approval',
          object_id: APPROVAL,
          expires_at: '2026-11-07T08:00:00Z',
          summary: { display_id: 'SR-9', subject: 'Desk for Omar', comments_required: false },
        },
      },
    });
    restore = fake.restore;
    render(<App />);
    expect((await screen.findByTestId('approval-link-summary')).textContent).toContain('SR-9');
    const [peeked] = fake.find('POST', '/api/v1/action-links/peek');
    expect(peeked?.body).toEqual({ token: TOKEN });
    expect(window.sessionStorage.getItem('supportx.approval_link')).toBeNull();
  });
});
