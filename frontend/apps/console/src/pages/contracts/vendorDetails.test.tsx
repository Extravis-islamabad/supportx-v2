import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { afterEach, describe, expect, it } from 'vitest';

import { fakeSession } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';

import { App } from '../../App';
import { consoleApi } from '../../test/api';

// Item 34 (VMQA-84 S1): a vendor's kind, manager and categories on its page; its contacts, one
// primary, withheld details said as "Hidden" (D-180), and erasing one after a confirm (Q4); the
// categories admin; the vendor form sending kind, manager and categories.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const VENDOR = 'a0000000-0000-7000-8000-0000000000d1';
const OWNER = 'a0000000-0000-7000-8000-0000000000d2';
const HARDWARE = 'a0000000-0000-7000-8000-0000000000d3';
const FREIGHT = 'a0000000-0000-7000-8000-0000000000d4';
const SARA = 'a0000000-0000-7000-8000-0000000000d5';
const BILAL = 'a0000000-0000-7000-8000-0000000000d6';
const now = new Date().toISOString();

const right = (key: string) => ({
  key,
  scope: 'all' as const,
  scopes: ['all' as const],
  conditional: false,
});
const MANAGER = fakeSession(
  { roles: ['technician'] },
  { permissions: [right('vendors.view'), right('vendors.create'), right('vendors.manage')] },
);

const vendor = {
  id: VENDOR,
  name: 'Acme Supplies',
  currency: null,
  description: null,
  contact_person: 'Sara Khan',
  address: null,
  email: 'sara@acme.test',
  phone: null,
  fax: null,
  website: null,
  is_active: true,
  kind: 'internal',
  owner_id: OWNER,
  owner_name: 'Sana Malik',
  category_ids: [HARDWARE, FREIGHT],
  updated_at: now,
  version: 2,
};
const categories = [
  {
    id: HARDWARE,
    api_name: 'hardware',
    built_in: true,
    names: {},
    position: 0,
    is_active: true,
    colour: 'blue',
    version: 1,
  },
  {
    id: FREIGHT,
    api_name: 'freight',
    built_in: false,
    names: { en: 'Freight', ar: 'شحن' },
    position: 100,
    is_active: true,
    colour: 'teal',
    version: 1,
  },
];
const contact = (id: string, extra: object) => ({
  id,
  vendor_id: VENDOR,
  name: null,
  job_title: null,
  email: null,
  phone: null,
  notes: null,
  is_primary: false,
  erased: false,
  masked: [],
  updated_at: now,
  version: 1,
  ...extra,
});

function api(extra: Record<string, { body?: unknown; status?: number }> = {}) {
  const fake = consoleApi({
    me: MANAGER,
    routes: {
      [`GET /api/v1/procurement/vendors/${VENDOR}`]: { body: vendor },
      'GET /api/v1/procurement/vendor-categories': { body: categories },
      [`GET /api/v1/procurement/vendors/${VENDOR}/contacts`]: {
        body: [
          contact(SARA, { name: 'Sara Khan', email: 'sara@acme.test', is_primary: true }),
          // A support session's view: e-mail and phone withheld.
          contact(BILAL, { name: 'Bilal Ahmed', masked: ['email', 'phone'] }),
        ],
      },
      [`POST /api/v1/procurement/vendors/${VENDOR}/contacts/${BILAL}/erase`]: {
        body: contact(BILAL, { erased: true, version: 2 }),
      },
      'GET /api/v1/procurement/vendors': {
        body: { items: [vendor], next_cursor: null, has_more: false, estimated_total: 1 },
      },
      [`PATCH /api/v1/procurement/vendors/${VENDOR}`]: { body: { ...vendor, version: 3 } },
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

describe('Vendor details (item 34, VMQA-84 S1)', () => {
  it('shows the kind, the manager by name and the categories in words', async () => {
    api();
    window.history.pushState({}, '', `/assets/vendors/${VENDOR}`);
    render(<Shown />);
    expect((await screen.findByTestId('vendor-kind-value')).textContent).toBe('Internal');
    expect(screen.getByTestId('vendor-owner-value').textContent).toBe('Sana Malik');
    const tags = await screen.findByTestId('vendor-categories-value');
    await waitFor(() => {
      expect(tags.textContent).toBe('HardwareFreight'); // a built-in by label, the own by name
    });
    expect(tags.textContent).not.toContain('hardware');
  });

  it('lists contacts with the primary marked and withheld details said as Hidden', async () => {
    api();
    window.history.pushState({}, '', `/assets/vendors/${VENDOR}`);
    render(<Shown />);
    const card = await screen.findByTestId('vendor-contacts');
    await within(card).findByText('Bilal Ahmed');
    expect(within(card).getByTestId(`vendor-contact-primary-${SARA}`).textContent).toBe('Primary');
    expect(within(card).getAllByTestId('vendor-contact-hidden-email')[0]?.textContent).toBe(
      'Hidden',
    );
    expect(card.textContent).toContain('sara@acme.test');
  });

  it("erases a contact's personal data only after a confirm", async () => {
    const fake = api();
    window.history.pushState({}, '', `/assets/vendors/${VENDOR}`);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId(`vendor-contact-erase-${BILAL}`));
    expect(
      fake.find('POST', `/api/v1/procurement/vendors/${VENDOR}/contacts/${BILAL}/erase`),
    ).toHaveLength(0);
    // The confirm's own button (the row's link has the same words).
    const confirm = await waitFor(() => {
      const found = document.querySelector<HTMLElement>('.ant-popconfirm');
      if (found === null) throw new Error('no confirm yet');
      return found;
    });
    fireEvent.click(within(confirm).getByRole('button', { name: 'Erase personal data' }));
    await waitFor(() => {
      expect(
        fake.find('POST', `/api/v1/procurement/vendors/${VENDOR}/contacts/${BILAL}/erase`),
      ).toHaveLength(1);
    });
    const sent = fake.find(
      'POST',
      `/api/v1/procurement/vendors/${VENDOR}/contacts/${BILAL}/erase`,
    )[0];
    expect(sent?.headers.get('If-Match')).toBe('"1"');
  });

  it('the categories admin lists built-ins by label and a tenant’s own by name', async () => {
    api();
    window.history.pushState({}, '', '/assets/vendors/categories');
    render(<Shown />);
    const table = await screen.findByTestId('vendor-categories-table');
    await within(table).findByText('Hardware');
    expect(within(table).getByText('Freight')).toBeTruthy();
    // A built-in can't be removed: no remove button for it.
    expect(screen.queryByTestId('vendor-category-remove-hardware')).toBeNull();
    expect(screen.getByTestId('vendor-category-remove-freight')).toBeTruthy();
  });

  it('the vendor form sends a changed kind, never the old contact fields', async () => {
    const fake = api();
    window.history.pushState({}, '', '/assets/vendors');
    render(<Shown />);
    fireEvent.click(await screen.findByTestId(`vendor-edit-${VENDOR}`));
    const dialog = await screen.findByTestId('vendor-dialog');
    expect(within(dialog).queryByTestId('vendor-email')).toBeNull();
    const kind = within(dialog).getByTestId('vendor-kind');
    fireEvent.mouseDown(within(kind).getByRole('combobox'));
    fireEvent.click(await screen.findByTitle('External'));
    fireEvent.click(within(dialog.closest('.ant-modal') ?? dialog).getByText('Save'));
    await waitFor(() => {
      expect(fake.find('PATCH', `/api/v1/procurement/vendors/${VENDOR}`)).toHaveLength(1);
    });
    const body = fake.find('PATCH', `/api/v1/procurement/vendors/${VENDOR}`)[0]?.body;
    expect(body).toEqual({ kind: 'external' });
  });
});
