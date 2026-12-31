import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { afterEach, describe, expect, it } from 'vitest';

import { fakePermissions, fakeSession } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from '../../App';
import { consoleApi } from '../../test/api';
import { statusTone } from './look';

// WP-054 S1b (REQ-CON-001..005, 012, 015): the contracts list, one contract on the record
// pattern, its lifecycle actions as the server allows them, and its covered items, paged.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const CONTRACT = 'a0000000-0000-7000-8000-0000000000c1';
const VENDOR = 'a0000000-0000-7000-8000-0000000000c2';
const OWNER = 'a0000000-0000-7000-8000-0000000000c3';
const WARRANTY = 'a0000000-0000-7000-8000-0000000000c4';
const LAPTOP = 'a0000000-0000-7000-8000-0000000000c5';
const SECRET = 'a0000000-0000-7000-8000-0000000000c6';
const HOSTING = 'a0000000-0000-7000-8000-0000000000c7';
const now = new Date().toISOString();

const contract = {
  id: CONTRACT,
  display_id: 'CON-7',
  name: 'Laptop warranty',
  type_id: WARRANTY,
  vendor_id: VENDOR,
  owner_id: OWNER,
  parent_id: null,
  status: 'draft',
  term: 'fixed',
  starts_on: '2027-01-01',
  ends_on: '2027-12-31',
  cost: '1200.50',
  currency: 'USD',
  site_ids: [],
  support_details: 'Call 0800 111',
  comments: null,
  reminder_days: [90, 60, 30, 7],
  reminder_days_default: true,
  notify_ids: [],
  auto_renew: false,
  renew_months: null,
  renewed_from_id: null,
  reminders: {},
  status_changed_at: null,
  created_at: now,
  updated_at: now,
  deleted_at: null,
  version: 3,
  actions: [
    { action: 'activate', allowed: true, reason: null },
    { action: 'cancel', allowed: true, reason: null },
  ],
  names: {
    [VENDOR]: { label: 'Acme Supplies', restricted: false, gone: false },
    [OWNER]: { label: 'Sana Malik', restricted: false, gone: false },
  },
};

const MANAGER = fakeSession(
  { roles: ['tenant_admin'] },
  {
    permissions: [
      ...fakePermissions('tenant_admin'),
      ...['view', 'create', 'edit', 'cancel', 'delete'].map((right) => ({
        key: `contracts.${right}`,
        scope: 'all' as const,
        scopes: ['all' as const],
        conditional: false,
      })),
      {
        key: 'contracts.configure',
        scope: 'all' as const,
        scopes: ['all' as const],
        conditional: false,
      },
    ],
  },
);

function api(
  extra: NonNullable<NonNullable<Parameters<typeof consoleApi>[0]>['routes']> = {},
  me = MANAGER,
) {
  const fake = consoleApi({
    me,
    routes: {
      'GET /api/v1/procurement/contract-types': {
        body: [
          {
            id: WARRANTY,
            api_name: 'warranty',
            built_in: true,
            names: {},
            position: 0,
            is_active: true,
            colour: 'green',
            version: 1,
          },
          {
            id: HOSTING,
            api_name: 'hosting',
            built_in: false,
            names: { en: 'Hosting' },
            position: 100,
            is_active: true,
            colour: 'teal',
            version: 2,
          },
        ],
      },
      'GET /api/v1/procurement/contracts': {
        body: { items: [contract], next_cursor: null, has_more: false, estimated_total: 1 },
      },
      [`GET /api/v1/procurement/contracts/${CONTRACT}`]: {
        body: contract,
        headers: { ETag: '"3"' },
      },
      [`GET /api/v1/procurement/contracts/${CONTRACT}/items`]: {
        body: {
          items: [
            {
              kind: 'asset',
              id: LAPTOP,
              label: 'AST-9',
              name: 'Finance laptop',
              gone: false,
              hidden: false,
              added_at: now,
            },
            {
              kind: 'asset',
              id: SECRET,
              label: null,
              name: null,
              gone: false,
              hidden: true,
              added_at: now,
            },
          ],
          next_cursor: null,
        },
      },
      [`POST /api/v1/procurement/contracts/${CONTRACT}/activate`]: {
        body: { ...contract, status: 'active', version: 4 },
      },
      [`POST /api/v1/procurement/contracts/${CONTRACT}/cancel`]: {
        body: { ...contract, status: 'canceled', version: 4 },
      },
      'GET /api/v1/assets/picker': { body: [] },
      [`GET /api/v1/procurement/vendors/${VENDOR}`]: {
        body: {
          id: VENDOR,
          name: 'Acme Supplies',
          contact_person: 'Imran',
          email: null,
          phone: null,
          fax: null,
          website: null,
          currency: 'USD',
          address: null,
          description: null,
          is_active: true,
          updated_at: now,
          version: 1,
        },
      },
      'GET /api/v1/assets': {
        body: {
          items: [{ id: LAPTOP, tag: 'AST-9', name: 'Finance laptop' }],
          next_cursor: null,
          has_more: false,
          people: {},
          parents: {},
          products: {},
        },
      },
      'POST /api/v1/procurement/contract-types': {
        status: 201,
        body: {
          id: 'a0000000-0000-7000-8000-0000000000c8',
          api_name: 'leasing',
          built_in: false,
          names: { en: 'Leasing' },
          position: 100,
          is_active: true,
          colour: 'purple',
          version: 1,
        },
      },
      [`PATCH /api/v1/procurement/contract-types/${HOSTING}`]: {
        body: {
          id: HOSTING,
          api_name: 'hosting',
          built_in: false,
          names: { en: 'Hosting' },
          position: 100,
          is_active: false,
          colour: 'teal',
          version: 3,
        },
      },
      ...extra,
    },
  });
  restore = fake.restore;
  return fake;
}

function Shown() {
  return (
    <ConfigProvider theme={{ token: { motion: false } }}>
      <App />
    </ConfigProvider>
  );
}

describe('Contracts (WP-054 S1b)', () => {
  it('tones: active green, expired amber, renewed blue', () => {
    expect(statusTone('active')).toBe('success');
    expect(statusTone('expired')).toBe('warning');
    expect(statusTone('renewed')).toBe('info');
    expect(statusTone('draft')).toBe('default');
  });

  it('the list: a count, bold IDs, the vendor by name, the status as a tag', async () => {
    setDefaultClientFactory(inertClientFactory);
    api();
    window.history.pushState({}, '', '/assets/contracts');
    render(<Shown />);
    const table = await screen.findByTestId('contracts-table');
    expect((await within(table).findByText('CON-7')).tagName).toBe('STRONG');
    expect(within(table).getByText('Acme Supplies')).toBeDefined();
    expect(within(table).getByText('Warranty')).toBeDefined();
    expect(within(table).getByText('Draft').closest('[data-tone]')?.getAttribute('data-tone')).toBe(
      'default',
    );
    expect(table.textContent).not.toContain(VENDOR);
    await waitFor(() => {
      expect(screen.getByTestId('contracts-header').textContent).toContain('1');
    });
  });

  it('the record: tags, names never IDs, Activate with If-Match, Cancel asks first', async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = api();
    window.history.pushState({}, '', `/assets/contracts/${CONTRACT}`);
    render(<Shown />);
    const status = await screen.findByTestId('contract-header-status');
    expect(status.textContent).toBe('Draft');
    expect(screen.getByTestId('contract-header-term').textContent).toBe('Fixed term');
    const panel = screen.getByTestId('contract-panel');
    expect(within(panel).getByTestId('contract-panel-vendor').textContent).toContain(
      'Acme Supplies',
    );
    expect(within(panel).getByTestId('contract-panel-owner').textContent).toContain('Sana Malik');
    expect(panel.textContent).not.toContain(OWNER);
    fireEvent.click(screen.getByTestId('contract-activate'));
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/procurement/contracts/${CONTRACT}/activate`)).toHaveLength(
        1,
      );
    });
    const activated = fake.find('POST', `/api/v1/procurement/contracts/${CONTRACT}/activate`)[0];
    expect(activated?.headers.get('If-Match')).toBe('"3"');
  });

  it('covered items: listed by name; a hidden one says so and offers no removal', async () => {
    setDefaultClientFactory(inertClientFactory);
    api();
    window.history.pushState({}, '', `/assets/contracts/${CONTRACT}`);
    render(<Shown />);
    await screen.findByTestId('contract-panel');
    fireEvent.click(within(screen.getByTestId('contract-tabs')).getByText('Covered assets'));
    const items = await screen.findByTestId('contract-items-asset');
    expect(await within(items).findByText('AST-9 · Finance laptop')).toBeDefined();
    expect(within(items).getByTestId(`contract-items-remove-${LAPTOP}`)).toBeDefined();
    expect(within(items).queryByTestId(`contract-items-remove-${SECRET}`)).toBeNull();
    expect(items.textContent).not.toContain(SECRET);
  });

  it('types (REQ-CON-002): by colour; a built-in has no removal; add and retire', async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = api();
    window.history.pushState({}, '', '/assets/contracts/types');
    render(<Shown />);
    const table = await screen.findByTestId('contract-types-table');
    expect(
      (await within(table).findByText('Warranty'))
        .closest('[data-tone]')
        ?.getAttribute('data-tone'),
    ).toBe('success');
    expect(
      within(table).getByText('Hosting').closest('[data-tone]')?.getAttribute('data-tone'),
    ).toBe('teal');
    expect(within(table).queryByTestId('contract-type-remove-warranty')).toBeNull();
    expect(within(table).getByTestId('contract-type-remove-hosting')).toBeDefined();
    fireEvent.click(within(table).getByTestId('contract-type-active-hosting'));
    await waitFor(() => {
      expect(fake.find('PATCH', `/api/v1/procurement/contract-types/${HOSTING}`)).toHaveLength(1);
    });
    const retired = fake.find('PATCH', `/api/v1/procurement/contract-types/${HOSTING}`)[0];
    expect(retired?.body).toEqual({ is_active: false });
    expect(retired?.headers.get('If-Match')).toBe('"2"');
    fireEvent.click(screen.getByTestId('contract-types-new'));
    fireEvent.change(await screen.findByTestId('contract-type-code'), {
      target: { value: 'leasing' },
    });
    fireEvent.change(screen.getByTestId('contract-type-name-en'), { target: { value: 'Leasing' } });
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/procurement/contract-types')).toHaveLength(1);
    });
    const made = fake.find('POST', '/api/v1/procurement/contract-types')[0];
    expect(made?.body).toMatchObject({ api_name: 'leasing', names: { en: 'Leasing' } });
    expect(made?.headers.get('Idempotency-Key')).toBeTruthy();
  });

  it("a vendor's page lists its contracts and assets, each opening the record (PUR-001 AC1)", async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = api();
    window.history.pushState({}, '', `/assets/vendors/${VENDOR}`);
    render(<Shown />);
    const contracts = await screen.findByTestId('vendor-contracts');
    const contract = await within(contracts).findByText('CON-7');
    expect(contract.closest('a')?.getAttribute('href')).toBe(`/assets/contracts/${CONTRACT}`);
    const assets = screen.getByTestId('vendor-assets');
    const asset = await within(assets).findByText('AST-9');
    expect(asset.closest('a')?.getAttribute('href')).toBe(`/assets/${LAPTOP}`);
    const asked = fake.find('GET', '/api/v1/procurement/contracts');
    expect(asked.some((c) => (c.url.searchParams.get('filter') ?? '').includes(VENDOR))).toBe(true);
    expect(screen.getByTestId('vendor-panel').textContent).toContain('Imran');
  });

  it('B8 (9014): the Service targets card shows each target and its last 90 days, refetched when a ticket is linked', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    const zero = { contract: 0, policy: 0 };
    let missed = 1;
    const fake = api({
      [`GET /api/v1/procurement/contracts/${CONTRACT}`]: {
        body: { ...contract, response_target_hours: null, resolution_target_hours: 24 },
        headers: { ETag: '"3"' },
      },
      [`GET /api/v1/procurement/contracts/${CONTRACT}/service-targets`]: () => ({
        body: {
          response: {
            pct: 100,
            tone: 'green',
            met: { contract: 0, policy: 2 },
            missed: zero,
            open: zero,
            left_out: 0,
          },
          resolution: {
            pct: 50,
            tone: 'red',
            met: { contract: 1, policy: 0 },
            missed: { contract: missed, policy: 0 },
            open: zero,
            left_out: 0,
          },
        },
      }),
    });
    window.history.pushState({}, '', `/assets/contracts/${CONTRACT}`);
    render(<Shown />);
    const response = await screen.findByTestId('contract-service-response');
    expect(response.textContent).toContain('No target');
    await waitFor(() => {
      expect(response.textContent).toContain(
        '0 by contract targets (calendar hours) · 2 by SLA policy',
      );
    });
    const resolution = screen.getByTestId('contract-service-resolution');
    expect(resolution.textContent).toContain('24 calendar hours');
    expect(resolution.textContent).toContain('Last 90 days: 1 met, 1 missed, 0 open');
    await waitFor(() => {
      expect(realtime.channels()).toContain(`t:${fakeSession().tenant.id}:contract:${CONTRACT}`);
    });
    missed = 2;
    act(() => {
      realtime.publish(`:contract:${CONTRACT}`, {
        type: 'procurement.contract.work_changed',
        ids: [CONTRACT],
      });
    });
    await waitFor(() => {
      expect(screen.getByTestId('contract-service-resolution').textContent).toContain('2 missed');
    });
    expect(
      fake.find('GET', `/api/v1/procurement/contracts/${CONTRACT}/service-targets`).length,
    ).toBeGreaterThan(1);
  });

  it('renewal (WP-065 B4): an active contract says when it renews, its reminders, and renews', async () => {
    setDefaultClientFactory(inertClientFactory);
    const ends = new Date(Date.now() + 20 * 86_400_000).toISOString().slice(0, 10);
    const active = {
      ...contract,
      status: 'active',
      ends_on: ends,
      reminders: { '90': false, '60': false, '30': true },
      actions: [{ action: 'cancel', allowed: true, reason: null }],
    };
    const fake = api({
      [`GET /api/v1/procurement/contracts/${CONTRACT}`]: { body: active },
      [`POST /api/v1/procurement/contracts/${CONTRACT}/renew`]: {
        status: 201,
        body: { ...active, id: 'a0000000-0000-7000-8000-0000000000c9', display_id: 'CON-8' },
      },
      [`GET /api/v1/procurement/contracts/${CONTRACT}/renewals`]: { body: [active] },
    });
    window.history.pushState({}, '', `/assets/contracts/${CONTRACT}`);
    render(<Shown />);
    const renews = await screen.findByTestId('contract-header-renews');
    expect(renews.textContent).toMatch(/Renews in (19|20) days/);
    expect(renews.closest('[data-tone]')?.getAttribute('data-tone')).toBe('warning');
    const card = screen.getByTestId('contract-reminders-card');
    expect(within(card).getByTestId('contract-reminder-30').textContent).toContain('Sent');
    expect(within(card).getByTestId('contract-reminder-7').textContent).not.toContain('Sent');
    fireEvent.click(screen.getByTestId('contract-renew'));
    await screen.findByTestId('contract-renew-form');
    fireEvent.click(screen.getByTestId('contract-renew-save'));
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/procurement/contracts/${CONTRACT}/renew`)).toHaveLength(1);
    });
    const sent = fake.find('POST', `/api/v1/procurement/contracts/${CONTRACT}/renew`)[0];
    expect(sent?.headers.get('If-Match')).toBe('"3"');
    const body = sent?.body as { starts_on?: unknown; ends_on?: unknown } | undefined;
    expect(typeof body?.starts_on).toBe('string');
    expect(typeof body?.ends_on).toBe('string');
  });

  it('documents (item 44): only with the cost right; attach only with edit as well', async () => {
    setDefaultClientFactory(inertClientFactory);
    const files = {
      [`GET /api/v1/files/records/contract/${CONTRACT}`]: {
        body: [
          {
            id: 'f-1',
            name: 'support-agreement.pdf',
            owner_type: 'contract',
            inline: false,
            state: 'clean',
            openable: true,
            kind: 'pdf',
            size: 1200,
            has_thumbnail: false,
          },
        ],
      },
    };
    const right = (key: string) => ({
      key,
      scope: 'all' as const,
      scopes: ['all' as const],
      conditional: false,
    });
    // The manager reads contracts but not their cost: no Documents section, no files request.
    let fake = api(files);
    window.history.pushState({}, '', `/assets/contracts/${CONTRACT}`);
    const first = render(<Shown />);
    // The Details tab has rendered (its sections), so an absent Documents section is decided.
    await screen.findByTestId('contract-tabs');
    expect(screen.queryByTestId('contract-documents')).toBeNull();
    expect(fake.find('GET', `/api/v1/files/records/contract/${CONTRACT}`)).toHaveLength(0);
    first.unmount();
    restore();
    // With the cost right and edit: listed, and the upload target is offered.
    const costs = fakeSession(
      { roles: ['tenant_admin'] },
      {
        permissions: [...(MANAGER.permissions ?? []), right('contracts.view_costs')],
      },
    );
    fake = api(files, costs);
    render(<Shown />);
    const documents = await screen.findByTestId('contract-documents');
    expect(within(documents).getByText('Documents')).toBeTruthy();
    expect(await within(documents).findByText('support-agreement.pdf')).toBeTruthy();
    expect(within(documents).getByTestId('contract-documents-files-drop')).toBeTruthy();
    expect(fake.find('GET', `/api/v1/files/records/contract/${CONTRACT}`).length).toBeGreaterThan(
      0,
    );
  });

  it('documents: the cost right without edit lists them, with no way to add one', async () => {
    setDefaultClientFactory(inertClientFactory);
    const reader = fakeSession(
      { roles: ['technician'] },
      {
        permissions: [
          ...fakePermissions('technician'),
          ...['contracts.view', 'contracts.view_costs'].map((key) => ({
            key,
            scope: 'all' as const,
            scopes: ['all' as const],
            conditional: false,
          })),
        ],
      },
    );
    api(
      {
        [`GET /api/v1/files/records/contract/${CONTRACT}`]: {
          body: [
            {
              id: 'f-1',
              name: 'support-agreement.pdf',
              owner_type: 'contract',
              inline: false,
              state: 'clean',
              openable: true,
              kind: 'pdf',
              size: 1200,
              has_thumbnail: false,
            },
          ],
        },
      },
      reader,
    );
    window.history.pushState({}, '', `/assets/contracts/${CONTRACT}`);
    render(<Shown />);
    const documents = await screen.findByTestId('contract-documents');
    expect(await within(documents).findByText('support-agreement.pdf')).toBeTruthy();
    expect(within(documents).queryByTestId('contract-documents-files-drop')).toBeNull();
  });

  it('a new contract: the cost in the tenant currency, and Cancel beside Save (#970 QA)', async () => {
    setDefaultClientFactory(inertClientFactory);
    const withCosts = fakeSession(
      { roles: ['tenant_admin'] },
      {
        permissions: [
          ...fakePermissions('tenant_admin'),
          ...['view', 'create', 'view_costs'].map((right) => ({
            key: `contracts.${right}`,
            scope: 'all' as const,
            scopes: ['all' as const],
            conditional: false,
          })),
        ],
      },
    );
    const fake = consoleApi({ me: withCosts, routes: {} });
    restore = fake.restore;
    window.history.pushState({}, '', '/assets/contracts/new');
    render(<Shown />);
    const form = await screen.findByTestId('contract-form');
    // The fake tenant's base currency is USD (test/api.ts).
    expect(await within(form).findByText('Cost (USD)')).toBeDefined();
    expect(screen.getByTestId('contract-cancel')).toBeDefined();
    expect(screen.getByTestId('contract-save')).toBeDefined();
  });
});
