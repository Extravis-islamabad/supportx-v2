import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import dayjs from 'dayjs';
import { afterEach, describe, expect, it } from 'vitest';

import { fakeSession } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';

import { App } from '../../App';
import { consoleApi } from '../../test/api';
import { expiryState } from './vendorLook';

// Item 34 S2 (VMQA-84; Haider Q2): a vendor's documents with their type and expiry in words, the
// add dialog sending a type and dates, and the "Documents expiring" list opening each vendor.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const VENDOR = 'a0000000-0000-7000-8000-0000000000e1';
const LICENCE = 'a0000000-0000-7000-8000-0000000000e2';
const now = new Date().toISOString();
const today = dayjs();

const right = (key: string) => ({
  key,
  scope: 'all' as const,
  scopes: ['all' as const],
  conditional: false,
});
const MANAGER = fakeSession(
  { roles: ['technician'] },
  { permissions: [right('vendors.view'), right('vendors.manage')] },
);
const vendor = {
  id: VENDOR,
  name: 'Acme Supplies',
  currency: null,
  description: null,
  contact_person: null,
  address: null,
  email: null,
  phone: null,
  fax: null,
  website: null,
  is_active: true,
  kind: 'external',
  owner_id: null,
  owner_name: null,
  category_ids: [],
  updated_at: now,
  version: 1,
};
const licence = {
  id: LICENCE,
  vendor_id: VENDOR,
  document_type: 'trade_licence',
  reference: 'TL-114',
  issued_on: null,
  expires_on: today.subtract(3, 'day').format('YYYY-MM-DD'),
  notes: null,
  updated_at: now,
  version: 1,
};

function api() {
  const fake = consoleApi({
    me: MANAGER,
    routes: {
      [`GET /api/v1/procurement/vendors/${VENDOR}`]: { body: vendor },
      'GET /api/v1/procurement/vendor-categories': { body: [] },
      [`GET /api/v1/procurement/vendors/${VENDOR}/contacts`]: { body: [] },
      [`GET /api/v1/procurement/vendors/${VENDOR}/documents`]: { body: [licence] },
      [`GET /api/v1/files/records/vendor/${VENDOR}`]: { body: [] },
      [`POST /api/v1/procurement/vendors/${VENDOR}/documents`]: {
        status: 201,
        body: { ...licence, id: 'a0000000-0000-7000-8000-0000000000e3', document_type: 'nda' },
      },
      'GET /api/v1/procurement/vendor-documents/expiring': {
        body: {
          items: [{ ...licence, vendor_name: 'Acme Supplies' }],
          next_cursor: null,
          has_more: false,
          estimated_total: 1,
        },
      },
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

describe('Vendor documents (item 34 S2)', () => {
  it('reads an expiry as expired, soon or valid, in words with its tone', () => {
    expect(expiryState(null)).toBeNull();
    expect(expiryState(today.subtract(1, 'day').format('YYYY-MM-DD'))?.key).toBe('expired');
    expect(expiryState(today.add(30, 'day').format('YYYY-MM-DD'))).toEqual({
      tone: 'warning',
      key: 'expires_soon',
    });
    expect(expiryState(today.add(31, 'day').format('YYYY-MM-DD'))?.key).toBe('valid');
  });

  it("shows a vendor's documents by type and says an expired one has expired", async () => {
    api();
    window.history.pushState({}, '', `/assets/vendors/${VENDOR}`);
    render(<Shown />);
    const card = await screen.findByTestId('vendor-documents');
    await within(card).findByText('Trade licence');
    expect(within(card).getByText('TL-114')).toBeTruthy();
    expect(within(card).getByTestId(`vendor-document-expiry-${LICENCE}`).textContent).toMatch(
      /^Expired /,
    );
    expect(card.textContent).not.toContain('trade_licence');
  });

  it('adds a document with its type', async () => {
    const fake = api();
    window.history.pushState({}, '', `/assets/vendors/${VENDOR}`);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId('vendor-document-add'));
    const dialog = await screen.findByTestId('vendor-document-dialog');
    const type = within(dialog).getByTestId('vendor-document-type');
    fireEvent.mouseDown(within(type).getByRole('combobox'));
    fireEvent.click(await screen.findByTitle('Non-disclosure agreement'));
    fireEvent.change(within(dialog).getByTestId('vendor-document-reference'), {
      target: { value: 'NDA-7' },
    });
    fireEvent.click(within(dialog.closest('.ant-modal') ?? dialog).getByText('Save'));
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/procurement/vendors/${VENDOR}/documents`)).toHaveLength(1);
    });
    const sent = fake.find('POST', `/api/v1/procurement/vendors/${VENDOR}/documents`)[0];
    expect(sent?.body).toMatchObject({ document_type: 'nda', reference: 'NDA-7' });
    expect(sent?.headers.get('Idempotency-Key')).toBeTruthy();
  });

  it('the expiring list names each vendor and opens it', async () => {
    api();
    window.history.pushState({}, '', '/assets/vendors/documents-expiring');
    render(<Shown />);
    const page = await screen.findByTestId('vendor-documents-expiring');
    const link = await within(page).findByText('Acme Supplies');
    expect(link.closest('a')?.getAttribute('href')).toBe(`/assets/vendors/${VENDOR}`);
    expect(within(page).getByText('Trade licence')).toBeTruthy();
  });
});
