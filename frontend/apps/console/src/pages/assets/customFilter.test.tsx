import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { ApiError, type AssetRecord, type CustomField } from '@supportx/api-client';
import { fakeCustomField, type FakeRoute } from '@supportx/api-client/testing';

import { App } from '../../App';
import { consoleApi, fakeSession, problem } from '../../test/api';
import { EXPORT_COLUMNS, EXPORT_MAX_COLUMNS, MONEY_COLUMNS, exportColumns } from './batch';
import {
  conditionOf,
  filterableFields,
  isGoneField,
  withCondition,
  type CustomFilterValue,
} from './customFilter';

// REQ-AST-004 AC3, the Release 1 slice: "custom field = value" on the asset list. The pure
// rules (which fields, which condition, ANDed with the list's filter, a removed field), then
// the list sending it, "save as a view" and the export carrying it, and the export's custom
// columns within the file's column limit.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

const field = (overrides: Partial<CustomField>): CustomField =>
  fakeCustomField({ entity: 'asset', ...overrides });
const RACK = field({ id: 'cf-rack', key: 'rack_label', labels: { en: 'Rack label' } });
const FLOOR = field({
  id: 'cf-floor',
  key: 'floor',
  field_type: 'choice',
  labels: { en: 'Floor', ar: 'الطابق' },
  choices: [
    { code: 'ground', labels: { en: 'Ground' }, retired: false },
    { code: 'first', labels: { en: 'First', ar: 'الأول' }, retired: false },
  ],
  sort_order: 1,
});
const SYSTEMS = field({
  id: 'cf-systems',
  key: 'systems',
  field_type: 'multi_choice',
  labels: { en: 'Systems' },
  choices: [{ code: 'mail', labels: { en: 'Mail' }, retired: false }],
  sort_order: 2,
});
const SPARE = field({
  id: 'cf-spare',
  key: 'spare',
  field_type: 'yes_no',
  labels: { en: 'Spare' },
});
const SEATS = field({
  id: 'cf-seats',
  key: 'seats',
  field_type: 'integer',
  labels: { en: 'Seats' },
});
const LEASE = field({ id: 'cf-lease', key: 'lease', field_type: 'date', labels: { en: 'Lease' } });
const SEEN = field({ id: 'cf-seen', key: 'seen', field_type: 'datetime', labels: { en: 'Seen' } });
const CUSTODIAN = field({
  id: 'cf-custodian',
  key: 'custodian',
  field_type: 'person',
  labels: { en: 'Custodian' },
});
const OLD = field({ id: 'cf-old', key: 'old', labels: { en: 'Old' }, retired: true });
const SECRET = field({
  id: 'cf-secret',
  key: 'secret',
  labels: { en: 'Licence key' },
  sensitive: true,
  seal_state: 'sealed',
});
const FIELDS = [RACK, FLOOR, SYSTEMS, SPARE, CUSTODIAN, OLD, SECRET];

const STATE = '01900000-0000-7000-8000-00000000a001';
const ASSET: AssetRecord = {
  id: '01900000-0000-7000-8000-00000000d001',
  name: 'Laptop 1',
  loanable: false,
  product_id: '01900000-0000-7000-8000-00000000e001',
  product_type_id: '01900000-0000-7000-8000-0000000c0003',
  state_id: STATE,
  tag: 'AST-1',
  serial_number: 'SN-1',
  discovered_serial: null,
  barcode: null,
  vendor_id: null,
  site_id: null,
  owner_user_id: null,
  location: null,
  purchase_order_id: null,
  purchase_price: null,
  purchase_tax: null,
  purchase_total: null,
  currency: null,
  acquired_on: null,
  warranty_expires_on: null,
  expires_on: null,
  description: null,
  custom: {},
  created_at: '2026-11-05T00:00:00Z',
  updated_at: '2026-11-05T00:00:00Z',
  version: 1,
};
const PAGE = {
  items: [ASSET],
  next_cursor: null,
  has_more: false,
  estimated_total: 1,
  people: {},
  parents: {},
  products: {},
};
const SAVED = {
  view_key: 'custom:01900000-0000-7000-8000-0000000b0001',
  saved_view_id: '01900000-0000-7000-8000-0000000b0001',
  name: 'Finance laptops',
  filter: { field: 'name', op: 'contains', value: 'Finance' },
  columns: [],
  sort: null,
  page_size: 50,
  favourite: false,
  version: 1,
  updated_at: '2026-11-11T00:00:00Z',
};
const noSetting = (key: string) => ({
  view_key: key,
  columns: [],
  sort: null,
  page_size: 50,
  favourite: false,
  version: null,
});
const grant = (key: string) => ({ key, scope: 'all', scopes: ['all'], conditional: false });

function listApi(routes: Record<string, FakeRoute> = {}, fields: CustomField[] = FIELDS) {
  return consoleApi({
    me: fakeSession(
      { roles: ['tenant_admin'] },
      {
        permissions: ['assets.view', 'assets.manage', 'reports.export'].map(grant) as never,
      },
    ),
    routes: {
      'GET /api/v1/assets': { body: PAGE },
      'GET /api/v1/assets/product-types': { body: [] },
      'GET /api/v1/assets/states': { body: [] },
      'GET /api/v1/assets/type-counts': { body: { view: 'all', total: 1, types: [] } },
      'GET /api/v1/custom-fields': { body: fields },
      'GET /api/v1/list-settings/assets': { body: { list_key: 'assets', views: [SAVED] } },
      'GET /api/v1/list-settings/assets/views/all': { body: noSetting('all') },
      [`GET /api/v1/list-settings/assets/views/${SAVED.view_key}`]: { body: SAVED },
      ...routes,
    },
  });
}

function selectorOf(select: HTMLElement): Element {
  const found = select.querySelector('.ant-select-selector');
  if (found === null) throw new Error('not an Ant Design Select');
  return found;
}

async function pickField(name: string) {
  fireEvent.mouseDown(selectorOf(await screen.findByTestId('assets-custom-filter-field')));
  fireEvent.click(
    (
      await screen.findAllByText(name, { selector: '.ant-select-item-option-content' })
    )[0] as Element,
  );
}

/** Every `filter` the list was asked for, parsed. */
const filtersSent = (fake: ReturnType<typeof listApi>) =>
  fake
    .find('GET', '/api/v1/assets')
    .map((call) => call.url.searchParams.get('filter'))
    .map((raw) => (raw === null ? null : (JSON.parse(raw) as unknown)));

const RACK_CONTAINS = { field: 'custom.rack_label', op: 'contains', value: 'B-4' };

describe('the asset list: custom field = value (REQ-AST-004 AC3)', () => {
  it('offers live, plain fields only: never retired, sealed or person fields', () => {
    expect(filterableFields(FIELDS).map((f) => f.key)).toEqual([
      'rack_label',
      'floor',
      'systems',
      'spare',
    ]);
    expect(filterableFields(undefined)).toEqual([]);
  });

  it('makes one condition per type, and none until a value is chosen', () => {
    const day = (d: string): [string, string] => [`${d}T00:00`, `${d}T23:59`];
    const cases: [CustomField, CustomFilterValue, unknown][] = [
      [RACK, '  B-4 ', RACK_CONTAINS],
      [FLOOR, ['first'], { field: 'custom.floor', op: 'in', value: ['first'] }],
      [SYSTEMS, ['mail'], { field: 'custom.systems', op: 'in', value: ['mail'] }],
      [SPARE, false, { field: 'custom.spare', op: 'eq', value: false }],
      [SEATS, 0, { field: 'custom.seats', op: 'eq', value: 0 }],
      [LEASE, '2026-12-01', { field: 'custom.lease', op: 'eq', value: '2026-12-01' }],
      [
        SEEN,
        '2026-12-01',
        { field: 'custom.seen', op: 'between', value: ['2026-12-01T00:00', '2026-12-01T23:59'] },
      ],
    ];
    for (const [f, value, expected] of cases) {
      expect(conditionOf(f, value, day), f.key).toEqual(expected);
    }
    for (const empty of [undefined, null, '', '   ', []] as CustomFilterValue[]) {
      expect(conditionOf(RACK, empty)).toBeNull();
      expect(conditionOf(FLOOR, empty)).toBeNull();
    }
    expect(conditionOf(undefined, 'x')).toBeNull();
    expect(conditionOf(FLOOR, 'first')).toBeNull(); // a value of the wrong shape is no condition
  });

  it("is ANDed with the list's filter, and leaves it alone when unset", () => {
    const cond = { field: 'custom.spare', op: 'eq' as const, value: true };
    expect(withCondition(SAVED.filter, cond)).toEqual({ and: [SAVED.filter, cond] });
    expect(withCondition(null, cond)).toEqual(cond);
    expect(withCondition(undefined, null)).toBeNull();
    expect(withCondition(SAVED.filter, null)).toBe(SAVED.filter);
  });

  it('knows a 422 unknown_field on its own field, and nothing else', () => {
    const gone = new ApiError(
      422,
      {
        ...problem(422, 'invalid_filter'),
        errors: [
          {
            field: 'filter.field',
            code: 'unknown_field',
            message_key: 'errors.field.unknown_field',
            params: { field: 'custom.floor' },
          },
        ],
      },
      null,
    );
    expect(isGoneField(gone, 'floor')).toBe(true);
    expect(isGoneField(gone, 'spare')).toBe(false);
    expect(isGoneField(gone, undefined)).toBe(false);
    expect(isGoneField(new ApiError(500, null, null), 'floor')).toBe(false);
    expect(isGoneField(new Error('x'), 'floor')).toBe(false);
  });

  it('the list sends the condition, ANDed with the saved view, and save-as-view keeps it', async () => {
    window.history.pushState({}, '', `/assets?view=${SAVED.view_key}`);
    const fake = listApi({
      'POST /api/v1/list-settings/assets/saved-views': {
        status: 201,
        body: { ...SAVED, view_key: 'custom:01900000-0000-7000-8000-0000000b0002' },
      },
    });
    restore = fake.restore;
    render(<App />);
    await pickField('Rack label');
    fireEvent.change(await screen.findByTestId('assets-custom-filter-value'), {
      target: { value: '  B-4 ' },
    });
    await waitFor(() => {
      expect(filtersSent(fake)).toContainEqual({ and: [SAVED.filter, RACK_CONTAINS] });
    });
    fireEvent.click(screen.getByTestId('assets-views-open'));
    const drawer = await screen.findByTestId('assets-views-drawer');
    fireEvent.change(within(drawer).getByTestId('assets-view-name'), {
      target: { value: 'Rack B-4' },
    });
    fireEvent.click(within(drawer).getByTestId('assets-view-save'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/list-settings/assets/saved-views')).toHaveLength(1);
    });
    const body = fake.find('POST', '/api/v1/list-settings/assets/saved-views')[0]?.body as {
      filter: unknown;
    };
    expect(JSON.stringify(body.filter)).toContain(JSON.stringify(RACK_CONTAINS));
  });

  it('a choice is picked by its label, and the export carries the condition and custom columns', async () => {
    window.history.pushState({}, '', '/assets');
    const fake = listApi({ 'POST /api/v1/reports/exports': { status: 202, body: {} } });
    restore = fake.restore;
    render(<App />);
    await pickField('Floor');
    fireEvent.mouseDown(selectorOf(await screen.findByTestId('assets-custom-filter-value')));
    fireEvent.click(
      (
        await screen.findAllByText('First', { selector: '.ant-select-item-option-content' })
      )[0] as Element,
    );
    const condition = { field: 'custom.floor', op: 'in', value: ['first'] };
    await waitFor(() => {
      expect(filtersSent(fake)).toContainEqual(condition);
    });
    expect(screen.getByTestId('assets-custom-filter').textContent).not.toContain('first');
    fireEvent.click(screen.getByTestId('assets-export'));
    expect(screen.queryByTestId('assets-export-left-out')).toBeNull(); // every field fits
    fireEvent.click(await screen.findByTestId('assets-export-start'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/reports/exports')).toHaveLength(1);
    });
    const body = fake.find('POST', '/api/v1/reports/exports')[0]?.body as {
      definition: { filter: unknown; columns: string[] };
    };
    expect(body.definition.filter).toEqual(condition);
    // Live, plain custom fields: retired and sealed ones stay out; a person is named by the file.
    expect(body.definition.columns).toEqual([
      ...EXPORT_COLUMNS,
      'custom.rack_label',
      'custom.floor',
      'custom.systems',
      'custom.spare',
      'custom.custodian',
    ]);
  });

  it('a removed field clears its condition with a notice in words', async () => {
    window.history.pushState({}, '', '/assets');
    const refused = {
      status: 422,
      body: {
        ...problem(422, 'invalid_filter'),
        errors: [
          {
            field: 'filter.field',
            code: 'unknown_field',
            message_key: 'errors.field.unknown_field',
            params: { field: 'custom.spare' },
          },
        ],
      },
    };
    const fake = listApi({
      'GET /api/v1/assets': (call) =>
        (call.url.searchParams.get('filter') ?? '').includes('custom.spare')
          ? refused
          : { body: PAGE },
    });
    restore = fake.restore;
    render(<App />);
    await pickField('Spare');
    fireEvent.mouseDown(selectorOf(await screen.findByTestId('assets-custom-filter-value')));
    fireEvent.click(
      (
        await screen.findAllByText('Yes', { selector: '.ant-select-item-option-content' })
      )[0] as Element,
    );
    expect(
      await screen.findByText(
        'That custom field is no longer available, so its filter was cleared.',
      ),
    ).toBeTruthy();
    await waitFor(() => {
      expect(screen.queryByTestId('assets-custom-filter-value')).toBeNull();
    });
    // The list without it: its rows are back.
    expect(await screen.findByTestId(`asset-row-${ASSET.id}`)).toBeTruthy();
    expect(filtersSent(fake).at(-1)).not.toEqual({
      field: 'custom.spare',
      op: 'eq',
      value: true,
    });
  });

  it('the export keeps within the column limit and names the custom fields left out', async () => {
    const own = exportColumns(true).columns;
    expect(own).toEqual([...EXPORT_COLUMNS, ...MONEY_COLUMNS]);
    const keys = Array.from({ length: 30 }, (_, n) => `f${String(n)}`);
    const withMoney = exportColumns(true, keys);
    expect(withMoney.columns).toHaveLength(EXPORT_MAX_COLUMNS);
    expect(withMoney.leftOut).toEqual(keys.slice(EXPORT_MAX_COLUMNS - own.length));
    const without = exportColumns(false, keys);
    expect(without.columns).toHaveLength(EXPORT_MAX_COLUMNS);
    expect(without.columns.some((c) => MONEY_COLUMNS.includes(c))).toBe(false);
    expect(without.leftOut).toHaveLength(
      keys.length - (EXPORT_MAX_COLUMNS - EXPORT_COLUMNS.length),
    );
    expect(exportColumns(false, ['a']).leftOut).toEqual([]);

    window.history.pushState({}, '', '/assets');
    const many = keys.map((key, n) =>
      field({ id: `cf-${key}`, key, labels: { en: `Field ${String(n)}` }, sort_order: n }),
    );
    const fake = listApi({}, many);
    restore = fake.restore;
    render(<App />);
    fireEvent.click(await screen.findByTestId('assets-export'));
    const note = await screen.findByTestId('assets-export-left-out');
    expect(note.textContent).toContain(`at most ${String(EXPORT_MAX_COLUMNS)} columns`);
    expect(note.textContent).toContain('Field 29');
    expect(note.textContent).not.toContain('Field 0,');
    expect(note.textContent).not.toContain('f29');
  });
});
