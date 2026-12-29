import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import dayjs from 'dayjs';
import { afterEach, describe, expect, it } from 'vitest';

import type {
  AssetDisposalRequestCard,
  AssetDisposalWipe,
  AssetDisposalWipeCard,
  AssetRecord,
  AssetState,
} from '@supportx/api-client';
import type { FakeRoute } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from '../../App';
import { consoleApi, fakeSession } from '../../test/api';
import { localProblems, wipeMissing } from './dataWipe';

// D-257: a data-wipe record before disposing of a device that stores data. The asset page's
// section shows when the type stores data (or a record exists); Dispose waits, said in words,
// until the record exists; the form asks for what each method needs; live on the asset's
// channel; RTL in Arabic with no raw code or ID.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const ASSET = '01900000-0000-7000-8000-00000000f001';
const WIPE = '01900000-0000-7000-8000-00000000f0a1';
const PERSON = '01900000-0000-7000-8000-0000000000f1';
const VENDOR = '01900000-0000-7000-8000-0000000000f2';
const FILE = '01900000-0000-7000-8000-0000000000f3';
const REQUEST = '01900000-0000-7000-8000-00000000f0b1';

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
  tag: 'AST-9',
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

function wipe(extra: Partial<AssetDisposalWipe> = {}): AssetDisposalWipe {
  return {
    id: WIPE,
    asset_id: ASSET,
    method: 'degauss',
    wiped_on: '2026-12-20',
    wiped_by_id: PERSON,
    wiped_by_name: 'Wasim Wiper',
    vendor_id: null,
    vendor_name: null,
    vendor_restricted: false,
    note: null,
    certificate: null,
    consumed_at: null,
    created_at: '2026-12-21T09:00:00Z',
    version: 2,
    ...extra,
  };
}

function approvedRequest(): AssetDisposalRequestCard {
  return {
    approval_required: true,
    wipe_required: true,
    request: {
      id: REQUEST,
      asset_id: ASSET,
      status: 'approved',
      round: 1,
      requester_id: PERSON,
      disposed_on: '2026-12-20',
      method: 'recycling',
      reason: 'End of life',
      cost: null,
      currency: null,
      cost_hidden: false,
      components: null,
      decided_at: '2026-12-22T10:00:00Z',
      decided_by: null,
      disposal_id: null,
      created_at: '2026-12-21T09:00:00Z',
      version: 2,
    },
    stages: [],
    mine: null,
    names: {},
  };
}

function api(
  found: () => AssetDisposalWipeCard,
  routes: Record<string, FakeRoute> = {},
  locale: 'en' | 'ar' = 'en',
  request: AssetDisposalRequestCard | null = null,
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
      [`GET /api/v1/assets/${ASSET}/disposal-request`]: {
        body: request ?? {
          approval_required: false,
          wipe_required: found().required,
          request: null,
          stages: [],
          mine: null,
          names: {},
        },
      },
      [`GET /api/v1/assets/${ASSET}/disposal-wipe`]: () => {
        const body = found();
        return body.record == null
          ? { body }
          : { body, headers: { ETag: `"${String(body.record.version)}"` } };
      },
      'GET /api/v1/procurement/vendors': {
        body: {
          items: [{ id: VENDOR, name: 'Shred Co', is_active: true }],
          next_cursor: null,
        },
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

async function disposeItem() {
  await screen.findByTestId('asset-move-open');
  fireEvent.click(screen.getByTestId('asset-actions-more'));
  return screen.findByTestId('asset-dispose-open-menu');
}

async function chooseMethod(dialog: HTMLElement, label: string) {
  fireEvent.mouseDown(
    within(within(dialog).getByTestId('asset-wipe-method')).getByRole('combobox'),
  );
  fireEvent.click(await screen.findByTitle(label));
}

describe('the data-wipe rules the form mirrors (D-257)', () => {
  const t = (key: string) => key;
  const base = {
    wipedOn: dayjs('2026-12-01'),
    wipedBy: PERSON,
    vendor: null,
    note: '',
    certificate: null,
  };

  it('clear, purge and destroy need the person; nothing else', () => {
    for (const method of ['overwrite', 'cryptographic_erase', 'degauss', 'physical_destruction']) {
      expect(localProblems({ ...base, method: method as 'overwrite' }, t)).toEqual({});
      expect(localProblems({ ...base, method: method as 'overwrite', wipedBy: null }, t)).toEqual({
        wiped_by_id: 'errors.field.asset_wipe_person_required',
      });
    }
  });

  it("a vendor's service needs the vendor and its certificate, not a person", () => {
    expect(localProblems({ ...base, method: 'vendor_service', wipedBy: null }, t)).toEqual({
      vendor_id: 'errors.field.asset_wipe_vendor_required',
      certificate_file_id: 'errors.field.asset_wipe_certificate_required',
    });
    expect(
      localProblems(
        { ...base, method: 'vendor_service', wipedBy: null, vendor: VENDOR, certificate: FILE },
        t,
      ),
    ).toEqual({});
  });

  it('other says what was done; the day is never after today', () => {
    expect(localProblems({ ...base, method: 'other' }, t)).toEqual({
      note: 'errors.field.asset_wipe_note_required',
    });
    expect(
      localProblems({ ...base, method: 'overwrite', wipedOn: dayjs().add(1, 'day') }, t),
    ).toEqual({ wiped_on: 'errors.field.asset_wipe_date_in_future' });
  });

  it('a record is missing only when one is required and none is live', () => {
    expect(wipeMissing({ required: false, record: null })).toBe(false);
    expect(wipeMissing({ required: true, record: null })).toBe(true);
    expect(wipeMissing({ required: true, record: wipe() })).toBe(false);
    expect(
      wipeMissing({ required: true, record: wipe({ consumed_at: '2026-12-23T00:00:00Z' }) }),
    ).toBe(true);
  });
});

describe('the data-wipe section on the asset page (D-257)', () => {
  it('stays away for a type that stores no data, and Dispose is offered', async () => {
    const fake = api(() => ({ required: false, record: null }));
    restore = fake.restore;
    window.history.pushState({}, '', `/assets/${ASSET}`);
    render(<Shown />);
    const item = await disposeItem();
    expect(item.getAttribute('aria-disabled')).not.toBe('true');
    await waitFor(() => {
      expect(fake.find('GET', `/api/v1/assets/${ASSET}/disposal-wipe`).length).toBeGreaterThan(0);
    });
    expect(screen.queryByTestId('asset-wipe')).toBeNull();
  });

  it('a device that stores data: Dispose waits, said in words, until the wipe is recorded', async () => {
    const fake = api(() => ({ required: true, record: null }));
    restore = fake.restore;
    window.history.pushState({}, '', `/assets/${ASSET}`);
    render(<Shown />);
    const section = await screen.findByTestId('asset-wipe');
    expect(within(section).getByTestId('asset-wipe-required').textContent).toContain(
      'This device stores data: record how it was wiped before disposing of it.',
    );
    const item = await disposeItem();
    expect(item.getAttribute('aria-disabled')).toBe('true');
    expect(item.textContent).toContain('record how it was wiped before disposing of it');
  });

  it("the form asks for what each method needs, and sends nothing until it's there", async () => {
    const path = `/api/v1/assets/${ASSET}/disposal-wipe`;
    const fake = api(() => ({ required: true, record: null }), {
      [`POST ${path}`]: { status: 201, body: { required: true, record: wipe() } },
    });
    restore = fake.restore;
    window.history.pushState({}, '', `/assets/${ASSET}`);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId('asset-wipe-record'));
    const dialog = await screen.findByTestId('asset-wipe-dialog');
    await chooseMethod(dialog, "Vendor's service");
    fireEvent.click(within(dialog).getByTestId('asset-wipe-save'));
    expect(await within(dialog).findByText('Choose the vendor who wiped it.')).toBeTruthy();
    expect(within(dialog).getByText('Add the certificate: this method needs one.')).toBeTruthy();
    // A vendor's service: the person is optional ("if known").
    expect(within(dialog).getByText('Wiped by (if known)')).toBeTruthy();
    await chooseMethod(dialog, 'Other');
    fireEvent.click(within(dialog).getByTestId('asset-wipe-save'));
    expect(await within(dialog).findByText('Say what was done.')).toBeTruthy();
    expect(within(dialog).getByText('Choose the person who wiped it.')).toBeTruthy();
    expect(fake.find('POST', path)).toHaveLength(0);
  });

  it('an approved request waits for the wipe too: its Dispose is off, with why', async () => {
    const fake = api(() => ({ required: true, record: null }), {}, 'en', approvedRequest());
    restore = fake.restore;
    window.history.pushState({}, '', `/assets/${ASSET}`);
    render(<Shown />);
    const button = await screen.findByTestId('asset-disposal-request-dispose');
    await waitFor(() => {
      expect((button as HTMLButtonElement).disabled).toBe(true);
    });
    expect(screen.getByTestId('asset-disposal-request-wipe-waits').textContent).toBe(
      'This device stores data: record how it was wiped before disposing of it.',
    );
  });

  it('shows the record, the vendor masked when restricted, and changes live', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    let current: AssetDisposalWipeCard = {
      required: true,
      record: wipe({
        method: 'vendor_service',
        wiped_by_id: null,
        wiped_by_name: null,
        vendor_restricted: true,
        certificate: { id: FILE, name: 'certificate.pdf', state: 'clean' },
      }),
    };
    const fake = api(() => current);
    restore = fake.restore;
    window.history.pushState({}, '', `/assets/${ASSET}`);
    render(<Shown />);
    const section = await screen.findByTestId('asset-wipe');
    expect(within(section).getByTestId('asset-wipe-method-value').textContent).toBe(
      "Vendor's service",
    );
    expect(within(section).getByTestId('asset-wipe-vendor-value').textContent).toBe('Restricted');
    expect(within(section).getByTestId('asset-wipe-certificate').textContent).toBe(
      'certificate.pdf',
    );
    // Recorded: Dispose is offered again.
    expect((await disposeItem()).getAttribute('aria-disabled')).not.toBe('true');
    await waitFor(() => {
      expect(realtime.channels()).toContain(`t:${fakeSession().tenant.id}:asset:${ASSET}`);
    });
    current = { required: true, record: wipe({ method: 'physical_destruction', version: 3 }) };
    act(() => {
      realtime.publish(`:asset:${ASSET}`, {
        type: 'asset.changed',
        ids: [ASSET, WIPE],
        fields: ['disposal_wipe'],
      });
    });
    await waitFor(() => {
      expect(screen.getByTestId('asset-wipe-method-value').textContent).toBe(
        'Physical destruction',
      );
    });
  });

  it('reads right to left in Arabic, with no raw code or ID', async () => {
    const fake = api(() => ({ required: true, record: wipe({ note: null }) }), {}, 'ar');
    restore = fake.restore;
    window.history.pushState({}, '', `/assets/${ASSET}`);
    render(<Shown />);
    const section = await screen.findByTestId('asset-wipe');
    await waitFor(() => {
      expect(document.documentElement.dir).toBe('rtl');
    });
    expect(within(section).getByTestId('asset-wipe-method-value').textContent).toBe(
      'إزالة المغناطيسية',
    );
    const text = section.textContent;
    for (const raw of ['degauss', 'vendor_service', 'asset_wipe', PERSON, WIPE, ASSET]) {
      expect(text).not.toContain(raw);
    }
  });
});
