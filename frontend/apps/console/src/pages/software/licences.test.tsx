import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import type { SoftwareLicenceRow, SoftwareLicenceType } from '@supportx/api-client';
import { fakePermissions } from '@supportx/api-client/testing';

import { App } from '../../App';
import { consoleApi, fakeSession } from '../../test/api';

// WP-065 L2: the licences tab (REQ-SAM-010, -011).

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

const volume: SoftwareLicenceType = {
  id: '01900000-0000-7000-8000-0000000e0001',
  code: 'volume',
  name: null,
  manufacturer_id: null,
  tracked_by: 'computer',
  allowance: 'volume',
  perpetual: true,
  free: false,
  options: [],
  system: true,
  version: 1,
};
const base = {
  title_id: '01900000-0000-7000-8000-0000000d0001',
  licence_type_id: volume.id,
  kind: 'standard' as const,
  upgrades_id: null,
  name: null,
  option: null,
  org_wide: true,
  site_id: null,
  renewal: null,
  renewal_months: null,
  acquired_on: null,
  currency: null,
  vendor_id: '01900000-0000-7000-8000-0000000f0001',
  department_id: null,
  owner_id: null,
  cost_centre_id: null,
  purchase_order_line_id: '01900000-0000-7000-8000-0000000a0009',
  purchase_order_id: '01900000-0000-7000-8000-0000000b0009',
  contract_id: null,
  description: null,
  version: 1,
  created_at: '2026-12-16T00:00:00Z',
  updated_at: '2026-12-16T00:00:00Z',
  title_version: '2021',
  manufacturer_name: 'Microsoft',
};
const office: SoftwareLicenceRow = {
  ...base,
  id: '01900000-0000-7000-8000-0000000c0001',
  display_id: 'LIC-1',
  quantity: 450,
  key_count: 2,
  expires_on: '2027-06-30',
  title_name: 'Microsoft 365 E3',
  vendor_name: 'Microsoft',
  vendor_restricted: false,
  purchase_order_display_id: 'PO-2026-0098',
  purchase_order_restricted: false,
  contract_restricted: false,
};
const hidden: SoftwareLicenceRow = {
  ...base,
  id: '01900000-0000-7000-8000-0000000c0002',
  display_id: 'LIC-2',
  quantity: null,
  key_count: 0,
  expires_on: null,
  title_name: 'Veeam Backup',
  vendor_name: null,
  vendor_restricted: true,
  purchase_order_display_id: null,
  purchase_order_restricted: true,
  contract_restricted: false,
};
const page = <T,>(items: T[]) => ({
  items,
  next_cursor: null,
  has_more: false,
  estimated_total: items.length,
});

function licencesApi(routes = {}, me = fakeSession({ roles: ['tenant_admin'] })) {
  return consoleApi({
    me,
    routes: {
      'GET /api/v1/software/licences': { body: page([office, hidden]) },
      'GET /api/v1/software/licence-types': { body: [volume] },
      'GET /api/v1/software/titles': { body: page([]) },
      'GET /api/v1/software/manufacturers': { body: [] },
      'GET /api/v1/software/categories': { body: [] },
      'GET /api/v1/software/types': { body: [] },
      'GET /api/v1/procurement/vendors': { body: page([]) },
      'GET /api/v1/procurement/purchase-orders': { body: page([]) },
      ...routes,
    },
  });
}

describe('console: software licences', () => {
  it('lists licences by software, vendor, owned, order and end, keys only as a count', async () => {
    window.history.pushState({}, '', '/software');
    const fake = licencesApi();
    restore = fake.restore;
    render(<App />);
    const row = (await screen.findByTestId(`licence-${office.id}`)).closest('tr');
    expect(row).not.toBeNull();
    const cells = within(row as HTMLElement);
    expect(cells.getByText('Microsoft 365 E3 2021')).toBeTruthy();
    expect(cells.getByText('450')).toBeTruthy();
    expect(cells.getByTestId(`licence-po-${office.id}`).textContent).toBe('PO-2026-0098');
    expect(cells.getByTestId(`licence-keys-${office.id}`).textContent).toBe('2 keys');
    // A reader who may not see orders sees "Restricted", never an order number.
    const other = (await screen.findByTestId(`licence-${hidden.id}`)).closest('tr');
    const cellsOther = within(other as HTMLElement);
    expect(cellsOther.getAllByText('Restricted')).toHaveLength(2); // vendor and order
    expect(cellsOther.getByText('Unlimited')).toBeTruthy();
    expect(cellsOther.getByText('Perpetual')).toBeTruthy();
    // The renewals card asks the server for what ends within 90 days.
    await waitFor(() => {
      expect(
        fake
          .find('GET', '/api/v1/software/licences')
          .some((c) => c.url.searchParams.get('expiring_within') === '90'),
      ).toBe(true);
    });
  });

  it('reveals keys only through the audited call, shown once in a dialog', async () => {
    window.history.pushState({}, '', '/software');
    const fake = licencesApi({
      [`POST /api/v1/software/licences/${office.id}/keys/reveal`]: {
        body: { keys: ['ABCD-EFGH'] },
      },
    });
    restore = fake.restore;
    render(<App />);
    fireEvent.click(await screen.findByTestId(`licence-reveal-${office.id}`));
    const shown = await screen.findByTestId('licence-revealed');
    expect(within(shown).getByText('ABCD-EFGH')).toBeTruthy();
    expect(fake.find('POST', `/api/v1/software/licences/${office.id}/keys/reveal`)).toHaveLength(1);
  });

  it('offers no reveal without software.reveal_keys', async () => {
    window.history.pushState({}, '', '/software');
    const tech = fakeSession(
      { roles: ['technician'] },
      { permissions: fakePermissions('technician') },
    );
    const fake = licencesApi({}, tech);
    restore = fake.restore;
    render(<App />);
    expect(await screen.findByTestId(`licence-keys-${office.id}`)).toBeTruthy();
    expect(screen.queryByTestId(`licence-reveal-${office.id}`)).toBeNull();
  });

  // DIBPL Annexure B item 24: a licence holds its agreement and terms.
  it('BID-046: the form shows the owner by name and saves the whole organisation', async () => {
    window.history.pushState({}, '', '/software');
    const owned = {
      ...office,
      owner_id: '01900000-0000-7000-8000-0000000000aa',
      owner_name: 'Sadia Pervez',
      org_wide: false,
      site_id: '01900000-0000-7000-8000-0000000000bb',
      contract_id: '01900000-0000-7000-8000-0000000000cc',
      contract_name: null,
      contract_restricted: true,
    };
    const fake = licencesApi({
      'GET /api/v1/software/licences': { body: page([owned]) },
      [`PATCH /api/v1/software/licences/${office.id}`]: { body: { ...owned, version: 9 } },
    });
    restore = fake.restore;
    render(<App />);
    fireEvent.click(await screen.findByTestId(`licence-${office.id}`));
    const dialog = await screen.findByTestId('licence-dialog');
    expect(dialog.textContent).toContain('Sadia Pervez');
    expect(dialog.textContent).toContain('Expiry reminders go to the owner.');
    expect(dialog.textContent).not.toContain(owned.owner_id);
    fireEvent.click(within(dialog).getByTestId('licence-org-wide'));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(fake.find('PATCH', `/api/v1/software/licences/${office.id}`)).toHaveLength(1);
    });
    const [sent] = fake.find('PATCH', `/api/v1/software/licences/${office.id}`);
    expect(sent?.body).toMatchObject({ org_wide: true, site_id: null });
  });

  it('BID-046: the trash lists trashed licences and restores one', async () => {
    window.history.pushState({}, '', '/software');
    const fake = licencesApi({
      [`POST /api/v1/software/licences/${office.id}/restore`]: { body: { ...office, version: 9 } },
    });
    restore = fake.restore;
    render(<App />);
    await screen.findByTestId(`licence-${office.id}`);
    fireEvent.click(within(screen.getByTestId('licences-view')).getByText('Trash'));
    expect(await screen.findByTestId('licences-trash-notice')).toBeTruthy();
    await waitFor(() => {
      expect(
        fake
          .find('GET', '/api/v1/software/licences')
          .some((c) => c.url.searchParams.get('trash') === 'true'),
      ).toBe(true);
    });
    fireEvent.click(await screen.findByTestId(`licence-restore-${office.id}`));
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/software/licences/${office.id}/restore`)).toHaveLength(1);
    });
  });

  it('BID-046: a refused restore says why in words', async () => {
    window.history.pushState({}, '', '/software');
    const fake = licencesApi({
      [`POST /api/v1/software/licences/${office.id}/restore`]: {
        status: 409,
        body: {
          type: 'about:blank',
          title: 'Conflict',
          status: 409,
          code: 'software_licence_restore_title_gone',
          message_key: 'errors.software_licence_restore_title_gone',
          params: {},
        },
      },
    });
    restore = fake.restore;
    render(<App />);
    await screen.findByTestId(`licence-${office.id}`);
    fireEvent.click(within(screen.getByTestId('licences-view')).getByText('Trash'));
    fireEvent.click(await screen.findByTestId(`licence-restore-${office.id}`));
    expect((await screen.findByTestId('licences-restore-problem')).textContent).toBe(
      'Its software title is in the trash. Restore the title first.',
    );
  });

  it('BID-046: a manager moves a licence to the trash with If-Match after confirming', async () => {
    window.history.pushState({}, '', '/software');
    const fake = licencesApi({
      [`DELETE /api/v1/software/licences/${office.id}`]: { status: 204 },
    });
    restore = fake.restore;
    render(<App />);
    fireEvent.click(await screen.findByTestId(`licence-${office.id}`));
    fireEvent.click(await screen.findByTestId('licence-delete'));
    const confirm = await screen.findByRole('tooltip');
    fireEvent.click(within(confirm).getByRole('button', { name: 'Move to trash' }));
    await waitFor(() => {
      expect(fake.find('DELETE', `/api/v1/software/licences/${office.id}`)).toHaveLength(1);
    });
    const [sent] = fake.find('DELETE', `/api/v1/software/licences/${office.id}`);
    expect(sent?.headers.get('If-Match')).toBe(`"${String(office.version)}"`);
  });

  it('an existing licence shows its agreement and terms, and a manager may add more', async () => {
    window.history.pushState({}, '', '/software');
    const fake = licencesApi({
      [`GET /api/v1/files/records/software_licence/${office.id}`]: {
        body: [
          {
            id: 'f-1',
            name: 'm365-agreement.pdf',
            owner_type: 'software_licence',
            inline: false,
            state: 'clean',
            openable: true,
            kind: 'pdf',
            size: 1200,
            has_thumbnail: false,
          },
        ],
      },
      'GET /api/v1/files/settings/rules': {
        body: { max_bytes: 26214400, blocked_extensions: [], allowed_extensions: null },
      },
    });
    restore = fake.restore;
    render(<App />);
    fireEvent.click(await screen.findByTestId(`licence-${office.id}`));
    const documents = await screen.findByTestId('licence-documents');
    expect(within(documents).getByText('Agreement and terms')).toBeTruthy();
    expect(await within(documents).findByText('m365-agreement.pdf')).toBeTruthy();
  });

  // Lane B's #1049 review: the licence's own title is never offered as a right (it was
  // compared with the licence id), and a rights save hands its new version to the dialog, so
  // the form's Save that follows isn't refused with version_conflict.
  it("offers other titles as rights and saves the form with the rights save's version", async () => {
    window.history.pushState({}, '', '/software');
    const other = {
      id: '01900000-0000-7000-8000-0000000d0009',
      name: 'Visio',
      version_label: '2016',
    };
    const own = { id: base.title_id, name: 'Microsoft 365 E3', version_label: '2021' };
    const rights = `/api/v1/software/licences/${office.id}/rights`;
    const fake = licencesApi({
      'GET /api/v1/software/titles': { body: page([own, other]) },
      [`GET ${rights}`]: {
        body: { title_ids: [], titles: [], allocated_to_downgrades: 0, version: 1 },
      },
      [`PUT ${rights}`]: {
        body: {
          title_ids: [other.id],
          titles: [{ id: other.id, name: 'Visio 2016' }],
          allocated_to_downgrades: 0,
          version: 2,
        },
      },
      [`GET /api/v1/software/licences/${office.id}/allocations`]: {
        body: { items: [], allowed: 450 },
      },
      [`PATCH /api/v1/software/licences/${office.id}`]: { body: { ...office, version: 3 } },
    });
    restore = fake.restore;
    render(<App />);
    fireEvent.click(await screen.findByTestId(`licence-${office.id}`));
    const picker = await screen.findByTestId('licence-rights-titles');
    fireEvent.mouseDown(within(picker).getByRole('combobox'));
    fireEvent.click(await screen.findByTitle('Visio 2016'));
    // Only the rights picker's list is open: its options never include the licence's own title.
    const options = [...document.querySelectorAll('.ant-select-item-option')].map((o) =>
      o.getAttribute('title'),
    );
    expect(options).toContain('Visio 2016');
    expect(options).not.toContain('Microsoft 365 E3 2021');
    fireEvent.click(screen.getByTestId('licence-rights-save'));
    await waitFor(() => {
      expect(fake.find('PUT', rights)).toHaveLength(1);
    });
    expect(fake.find('PUT', rights)[0]?.headers.get('If-Match')).toBe('"1"');
    await waitFor(() => {
      expect(screen.queryByTestId('licence-rights-save')).toBeNull();
    });
    fireEvent.click(
      within(screen.getByTestId('licence-dialog')).getByRole('button', { name: 'Save' }),
    );
    await waitFor(() => {
      expect(fake.find('PATCH', `/api/v1/software/licences/${office.id}`)).toHaveLength(1);
    });
    const [sent] = fake.find('PATCH', `/api/v1/software/licences/${office.id}`);
    expect(sent?.headers.get('If-Match')).toBe('"2"');
  });

  // QA-1221-5: a reader with software.view alone opens the licence read-only, documents
  // included, and still never reaches a key.
  it('a viewer opens a licence read-only with its documents, never its keys', async () => {
    window.history.pushState({}, '', '/software');
    // Also purchase_orders.view, so the order and line pickers show and must stay off.
    const viewer = fakeSession(
      { roles: ['technician'] },
      {
        permissions: [
          ...fakePermissions('technician'),
          {
            key: 'purchase_orders.view',
            scope: 'all' as const,
            scopes: ['all' as const],
            conditional: false,
          },
        ],
      },
    );
    const fake = licencesApi(
      {
        [`GET /api/v1/files/records/software_licence/${office.id}`]: {
          body: [
            {
              id: 'f-1',
              name: 'm365-agreement.pdf',
              owner_type: 'software_licence',
              inline: false,
              state: 'clean',
              openable: true,
              kind: 'pdf',
              size: 1200,
              has_thumbnail: false,
            },
          ],
        },
        'GET /api/v1/files/settings/rules': {
          body: { max_bytes: 26214400, blocked_extensions: [], allowed_extensions: null },
        },
      },
      viewer,
    );
    restore = fake.restore;
    render(<App />);
    expect(screen.queryByTestId('licence-add')).toBeNull();
    expect(screen.queryByTestId(`licence-reveal-${office.id}`)).toBeNull();
    fireEvent.click(await screen.findByTestId(`licence-${office.id}`));
    const dialog = await screen.findByRole('dialog', { name: 'Licence LIC-1' });
    expect(within(dialog).queryByRole('button', { name: 'Save' })).toBeNull();
    // The footer's Close (the corner X is a second one): no Cancel, and Save is not rendered at
    // all (a `hidden` Save still shows in a browser, QA-1222-1; the e2e checks it there).
    expect(within(dialog).getAllByRole('button', { name: 'Close' })).toHaveLength(2);
    expect(within(dialog).getByTestId('licence-close')).toBeTruthy();
    expect(within(dialog).queryByRole('button', { name: 'Cancel' })).toBeNull();
    // Its own `disabled` no longer overrides the form's: the order line is off too (QA-1222-2).
    expect(within(dialog).getByTestId('licence-line').closest('.ant-select')?.className).toContain(
      'ant-select-disabled',
    );
    expect(within(dialog).getByTestId<HTMLTextAreaElement>('licence-keys').disabled).toBe(true);
    expect(within(dialog).queryByTestId(`licence-reveal-${office.id}`)).toBeNull();
    const documents = await screen.findByTestId('licence-documents');
    expect(await within(documents).findByText('m365-agreement.pdf')).toBeTruthy();
    expect(within(documents).queryByTestId('licence-documents-files-drop')).toBeNull();
    expect(fake.find('POST', '/api/v1/software/licences')).toHaveLength(0);
  });

  // Lane B's receive dialog links here: /software?tab=licences&order=<PO>&licence=<id>.
  it("a link lists one order's licences and opens the linked one for a manager", async () => {
    window.history.pushState(
      {},
      '',
      `/software?tab=licences&order=${base.purchase_order_id}&licence=${office.id}`,
    );
    const fake = licencesApi({ 'GET /api/v1/software/licences': { body: page([office]) } });
    restore = fake.restore;
    render(<App />);
    // The tag shows "…" until the order's licences arrive: wait for the name, never race it
    // (a merge-queue run caught the race, 12-22).
    const filter = await screen.findByTestId('licences-order-filter');
    await waitFor(() => {
      expect(filter.textContent).toBe('From purchase order PO-2026-0098');
    });
    expect(
      fake
        .find('GET', '/api/v1/software/licences')
        .some((c) => c.url.searchParams.get('purchase_order_id') === base.purchase_order_id),
    ).toBe(true);
    expect(await screen.findByRole('dialog', { name: 'Licence LIC-1' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    fireEvent.click(screen.getByTestId('licences-show-all'));
    await waitFor(() => {
      expect(new URLSearchParams(window.location.search).get('order')).toBeNull();
    });
    expect(screen.queryByTestId('licences-order-filter')).toBeNull();
  });

  it('a link opens the tab it names', async () => {
    window.history.pushState({}, '', '/software?tab=titles');
    const fake = licencesApi();
    restore = fake.restore;
    render(<App />);
    const titles = await screen.findByRole('tab', { name: 'Titles' });
    expect(titles.getAttribute('aria-selected')).toBe('true');
  });
});
