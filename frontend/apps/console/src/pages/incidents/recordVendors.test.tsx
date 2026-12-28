import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, describe, expect, it } from 'vitest';

import { MemoryRouter } from 'react-router';
import { fakePermissions, fakeSession } from '@supportx/api-client/testing';
import { AppearanceProvider, createQueryClient, ErrorReporterProvider } from '@supportx/ui';

import { consoleApi } from '../../test/api';
import { RecordVendors } from './RecordVendors';

// BID-035: the vendors and contracts a ticket concerns; a removed one reads as removed, a contract
// the reader may not see as one they can't see (never an ID); the pickers only with
// vendors.view / contracts.view (the coordinator's condition 1).

const INC = '01a1a2b3-0000-7000-8000-0000000a0001';
const VENDOR = {
  id: 'lv-1',
  vendor_id: 'v-1',
  name: 'Printers Ltd',
  active: true,
  gone: false,
  source: 'ui',
  version: 1,
  created_at: '2026-12-28T00:00:00Z',
};
const GONE_VENDOR = { ...VENDOR, id: 'lv-2', vendor_id: 'v-2', name: null, gone: true };
const CONTRACT = {
  id: 'lc-1',
  contract_id: 'c-1',
  display_id: 'CON-12',
  name: 'Printer support',
  gone: false,
  restricted: false,
  source: 'ui',
  version: 3,
  created_at: '2026-12-28T00:00:00Z',
};
const HIDDEN_CONTRACT = {
  ...CONTRACT,
  id: 'lc-2',
  contract_id: 'c-2',
  display_id: null,
  name: null,
  restricted: true,
};

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

function grants(keys: string[]) {
  const base = fakePermissions('technician').filter(
    (p) => p.key !== 'vendors.view' && p.key !== 'contracts.view',
  );
  return [
    ...base,
    ...keys.map((key) => ({
      key,
      scope: 'all' as const,
      scopes: ['all' as const],
      conditional: false,
    })),
  ];
}

function show(ui: ReactNode) {
  render(
    <QueryClientProvider client={createQueryClient()}>
      <AppearanceProvider initialLocale="en">
        <ErrorReporterProvider>
          <MemoryRouter>{ui}</MemoryRouter>
        </ErrorReporterProvider>
      </AppearanceProvider>
    </QueryClientProvider>,
  );
}

describe("a ticket's vendors and contracts (BID-035)", () => {
  it('names them, a removed vendor and a contract you cannot see never by ID', async () => {
    const fake = consoleApi({
      me: fakeSession({}, { permissions: grants(['vendors.view', 'contracts.view']) }),
      routes: {
        [`GET /api/v1/incidents/${INC}/vendors`]: { body: { items: [VENDOR, GONE_VENDOR] } },
        [`GET /api/v1/incidents/${INC}/contracts`]: {
          body: { items: [CONTRACT, HIDDEN_CONTRACT] },
        },
      },
    });
    restore = fake.restore;
    show(<RecordVendors base="incidents" recordId={INC} canEdit />);
    expect((await screen.findByTestId('record-vendor-v-1')).textContent).toContain('Printers Ltd');
    expect(screen.getByTestId('record-vendor-v-2').textContent).toContain(
      'A vendor that was removed',
    );
    expect(screen.getByTestId('record-contract-c-1').textContent).toContain(
      'CON-12 · Printer support',
    );
    const hidden = screen.getByTestId('record-contract-c-2');
    expect(hidden.textContent).toContain("A contract you can't see");
    expect(hidden.getAttribute('data-state')).toBe('restricted');
    const panel = screen.getByTestId('incidents-vendors');
    for (const id of ['v-2', 'c-2']) expect(panel.textContent).not.toContain(id);
  });

  it('links a vendor through the picker, with an Idempotency-Key', async () => {
    const fake = consoleApi({
      me: fakeSession({}, { permissions: grants(['vendors.view', 'contracts.view']) }),
      routes: {
        [`GET /api/v1/incidents/${INC}/vendors`]: { body: { items: [] } },
        [`GET /api/v1/incidents/${INC}/contracts`]: { body: { items: [] } },
        'GET /api/v1/procurement/vendors': {
          body: { items: [{ id: 'v-1', name: 'Printers Ltd', is_active: true }], has_more: false },
        },
        [`POST /api/v1/incidents/${INC}/vendors`]: { status: 201, body: { items: [VENDOR] } },
      },
    });
    restore = fake.restore;
    show(<RecordVendors base="incidents" recordId={INC} canEdit />);
    fireEvent.click(await screen.findByTestId('incidents-vendors-open'));
    const select = await screen.findByTestId('incidents-vendors-add');
    fireEvent.mouseDown(within(select).getByRole('combobox'));
    fireEvent.click(await screen.findByTitle('Printers Ltd'));
    fireEvent.click(screen.getByTestId('incidents-vendors-link'));
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/incidents/${INC}/vendors`)).toHaveLength(1);
    });
    const [sent] = fake.find('POST', `/api/v1/incidents/${INC}/vendors`);
    expect(sent?.body).toEqual({ vendor_ids: ['v-1'] });
    expect(sent?.headers.get('Idempotency-Key')).toBeTruthy();
  });

  it('asks before unlinking, then sends If-Match on the link', async () => {
    const fake = consoleApi({
      me: fakeSession({}, { permissions: grants(['vendors.view', 'contracts.view']) }),
      routes: {
        [`GET /api/v1/incidents/${INC}/vendors`]: { body: { items: [] } },
        [`GET /api/v1/incidents/${INC}/contracts`]: { body: { items: [CONTRACT] } },
        [`DELETE /api/v1/incidents/${INC}/contracts/lc-1`]: { status: 204 },
      },
    });
    restore = fake.restore;
    show(<RecordVendors base="incidents" recordId={INC} canEdit />);
    fireEvent.click(await screen.findByTestId('record-contract-c-1-remove'));
    expect(fake.find('DELETE', `/api/v1/incidents/${INC}/contracts/lc-1`)).toHaveLength(0);
    fireEvent.click(await screen.findByRole('button', { name: 'Unlink' }));
    await waitFor(() => {
      expect(fake.find('DELETE', `/api/v1/incidents/${INC}/contracts/lc-1`)).toHaveLength(1);
    });
    const [sent] = fake.find('DELETE', `/api/v1/incidents/${INC}/contracts/lc-1`);
    expect(sent?.headers.get('If-Match')).toBe('"3"');
  });

  it('without vendors.view or contracts.view there are no pickers, only names', async () => {
    const fake = consoleApi({
      me: fakeSession({}, { permissions: grants([]) }),
      routes: {
        [`GET /api/v1/incidents/${INC}/vendors`]: { body: { items: [VENDOR] } },
        [`GET /api/v1/incidents/${INC}/contracts`]: { body: { items: [HIDDEN_CONTRACT] } },
      },
    });
    restore = fake.restore;
    show(<RecordVendors base="incidents" recordId={INC} canEdit />);
    expect(await screen.findByTestId('record-vendor-v-1')).toBeTruthy();
    expect(screen.queryByTestId('incidents-vendors-open')).toBeNull();
    expect(screen.queryByTestId('incidents-contracts-open')).toBeNull();
  });
});
