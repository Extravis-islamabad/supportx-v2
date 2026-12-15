import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import type { AssetBulkJob, AssetImport, AssetRecord } from '@supportx/api-client';
import type { FakeRoute } from '@supportx/api-client/testing';
import { en, label } from '@supportx/labels';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from '../../App';
import { consoleApi, fakeSession, problem } from '../../test/api';
import type { AssetImportPreview } from '@supportx/api-client';

import {
  bulkChanges,
  chooseField,
  columnText,
  exportColumns,
  failureText,
  initialMapping,
  LIST_TOTAL_CAP,
  mergeMovingText,
  mergeRefusalText,
  missingRequired,
  MONEY_COLUMNS,
  problemColumn,
  problemsCsv,
  reasonText,
  selectAllOffer,
} from './batch';

// The select's option, not a list cell with the same text (cells carry a title for their ellipsis).
async function optionTitled(title: string): Promise<HTMLElement> {
  const found = await screen.findAllByTitle(title);
  const option = found.find((el) => el.closest('.ant-select-dropdown') !== null);
  if (option === undefined) throw new Error(`no option titled ${title}`);
  return option;
}

// WP-049b S4b: bulk actions as a job with live progress (REQ-AST-051), merging duplicates with a
// field-by-field choice and the restore warning (052), the import wizard (dry run, problems,
// run) and the export with money only for those who may see it (053).

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

// A plain `t` for the pure helpers: the English label with its values filled in.
const t = ((key: string, params: Record<string, string | number> = {}) =>
  ((en as Record<string, string>)[key] ?? key).replace(/\{\{(\w+)\}\}/g, (_, name: string) =>
    String(params[name] ?? ''),
  )) as never;

const ME = '01900000-0000-7000-8000-000000000101';
const STATE = '01900000-0000-7000-8000-00000000a001';
const record = (n: number, tag: string): AssetRecord => ({
  id: `01900000-0000-7000-8000-00000000d00${String(n)}`,
  name: `Laptop ${String(n)}`,
  loanable: false,
  product_id: '01900000-0000-7000-8000-00000000e001',
  product_type_id: '01900000-0000-7000-8000-0000000c0003',
  state_id: STATE,
  tag,
  serial_number: `SN-${String(n)}`,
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
  version: 3,
});
const ONE = record(1, 'AST-1');
const TWO = record(2, 'AST-2');
const page = (items: AssetRecord[]) => ({
  items,
  next_cursor: null,
  has_more: false,
  estimated_total: items.length,
  people: {},
  parents: {},
  products: {},
});
// A file's preview: renamed, extra and reordered headings, one custom field (REQ-AST-053).
const PREVIEW: AssetImportPreview = {
  headings: ['Serial number', 'Name', 'Product', 'Notes'],
  samples: [['SN-1', 'SN-2'], ['Laptop 1'], ['ThinkPad'], []],
  suggested: ['serial_number', 'name', 'product', ''],
  fields: ['name', 'product', 'tag', 'serial_number', 'site', 'location'],
  custom_fields: [{ key: 'branch', labels: { en: 'Branch code', ar: 'رمز الفرع' } }],
  required: ['name', 'product', 'serial_number'],
};
const grant = (key: string) => ({ key, scope: 'all', scopes: ['all'], conditional: false });

function assetsApi({
  permissions = ['assets.view', 'assets.manage', 'reports.export', 'vendors.create'],
  routes = {},
  locale = 'en',
}: {
  permissions?: string[];
  routes?: Record<string, FakeRoute>;
  locale?: 'en' | 'ar' | 'ur';
} = {}) {
  return consoleApi({
    me: fakeSession(
      { roles: ['tenant_admin'], locale },
      { permissions: permissions.map(grant) as never },
    ),
    routes: {
      'GET /api/v1/assets': { body: page([ONE, TWO]) },
      'GET /api/v1/assets/trash': { body: page([TWO]) },
      'GET /api/v1/assets/product-types': { body: [] },
      'GET /api/v1/assets/states': {
        body: [
          {
            id: STATE,
            code: 'in_use',
            names: { en: 'In use' },
            category: 'in_use',
            reason_required: false,
            is_default_for_category: true,
            system: false,
            sort: 0,
            version: 1,
          },
        ],
      },
      'GET /api/v1/assets/type-counts': { body: { view: 'all', total: 2, types: [] } },
      'GET /api/v1/list-settings/assets': { body: { list_key: 'assets', views: [] } },
      'GET /api/v1/list-settings/assets/views/all': {
        body: {
          view_key: 'all',
          columns: [],
          sort: null,
          page_size: 50,
          favourite: false,
          version: null,
        },
      },
      ...routes,
    },
  });
}

async function pickBoth() {
  await screen.findByTestId(`asset-row-${ONE.id}`);
  for (const asset of [ONE, TWO]) {
    const row = screen.getByTestId(`asset-row-${asset.id}`).closest('tr');
    if (row === null) throw new Error('no row');
    fireEvent.click(within(row).getByRole('checkbox'));
  }
  await screen.findByTestId('assets-selection');
}

const job = (over: Partial<AssetBulkJob> = {}): AssetBulkJob => ({
  id: '01900000-0000-7000-8000-0000000b1001',
  action: 'move',
  status: 'queued',
  total: 2,
  processed: 0,
  done_count: 0,
  skipped_count: 0,
  results: [],
  created_at: '2026-11-11T00:00:00Z',
  started_at: null,
  finished_at: null,
  ...over,
});

describe('console: asset bulk jobs, merges, imports and export (WP-049b S4b)', () => {
  it('the job takes only what the person filled in, per action', () => {
    const empty = {
      location: '',
      costCentre: '',
      glCode: '',
      reason: '',
      holderKind: 'none' as const,
    };
    expect(bulkChanges('edit', empty)).toBeNull();
    expect(bulkChanges('edit', { ...empty, location: ' Shelf 4 ', siteId: 's1' })).toEqual({
      location: 'Shelf 4',
      site_id: 's1',
    });
    expect(bulkChanges('move', empty)).toBeNull();
    expect(bulkChanges('move', { ...empty, stateId: 'x', reason: 'Audit' })).toEqual({
      to_state_id: 'x',
      reason: 'Audit',
    });
    expect(bulkChanges('assign', empty)).toEqual({}); // back to no one
    expect(bulkChanges('assign', { ...empty, holderKind: 'user', holderId: null })).toBeNull();
    expect(bulkChanges('assign', { ...empty, holderKind: 'user', holderId: 'u' })).toEqual({
      holder_kind: 'user',
      holder_id: 'u',
    });
    expect(bulkChanges('delete', empty)).toEqual({});
  });

  it('reasons, columns and failures are words, never codes', () => {
    expect(reasonText(t, 'permission_denied', null)).toBe(en['errors.permission_denied']);
    expect(reasonText(t, 'required', 'serial_number')).toBe(en['errors.field.required']);
    expect(reasonText(t, 'asset_import_exists', 'name')).toBe(en['errors.asset_import_exists']);
    expect(reasonText(t, 'no_such_code', null)).toBe(en['errors.internal_error']);
    expect(columnText(t, 'serial_number')).toBe('Serial number');
    expect(columnText(t, 'row')).toBe('Whole row');
    expect(columnText(t, 'unheard_of')).toBe('Whole row');
    const failed = { failure: 'no_key_column', failure_detail: 'serial_number' } as AssetImport;
    expect(failureText(t, failed)).toBe('The file needs a column to match rows by: Serial number.');
    // The interim 25 MB cap (coordinator, 2026-11-11), the same number the dialog shows.
    const big = { failure: 'file_too_large', failure_detail: null } as AssetImport;
    expect(failureText(t, big)).toBe('The file is larger than 25 MB.');
    const csv = problemsCsv(t, [{ row: 4, field: 'site', code: 'site_not_found' }]);
    expect(csv.charCodeAt(0)).toBe(0xfeff); // Excel opens it as UTF-8
    expect(csv).toContain('"Row","Column","Problem"');
    expect(csv).toContain('"4","Site"');
    expect(csv).not.toContain('site_not_found');
  });

  it('money columns are exported only for those who may see money (D-157)', () => {
    expect(exportColumns(false).columns.some((c) => MONEY_COLUMNS.includes(c))).toBe(false);
    expect(exportColumns(true).columns).toEqual(expect.arrayContaining(MONEY_COLUMNS));
  });

  it('a bulk move runs as a job and its progress follows live on the personal channel', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    window.history.pushState({}, '', '/assets');
    let current = job();
    const fake = assetsApi({
      routes: {
        'POST /api/v1/assets/bulk-jobs': { status: 202, body: job() },
        [`GET /api/v1/assets/bulk-jobs/${job().id}`]: () => ({ body: current }),
      },
    });
    restore = fake.restore;
    render(<App />);
    await pickBoth();
    fireEvent.click(screen.getByTestId('assets-bulk-open'));
    const dialog = await screen.findByTestId('asset-bulk-dialog');
    fireEvent.click(within(dialog).getByText('Change state'));
    fireEvent.mouseDown(within(dialog).getByRole('combobox'));
    fireEvent.click(await optionTitled('In use'));
    fireEvent.click(screen.getByTestId('asset-bulk-start'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/assets/bulk-jobs')).toHaveLength(1);
    });
    const sent = fake.find('POST', '/api/v1/assets/bulk-jobs')[0];
    expect(sent?.body).toEqual({
      action: 'move',
      asset_ids: [ONE.id, TWO.id],
      all_matching: false,
      changes: { to_state_id: STATE },
    });
    expect([...(sent?.url.searchParams.keys() ?? [])]).toEqual([]); // picked rows: no list query
    expect(sent?.headers.get('Idempotency-Key')).not.toBeNull();
    await screen.findByTestId('asset-bulk-progress');
    current = job({
      status: 'done',
      processed: 2,
      done_count: 1,
      skipped_count: 1,
      results: [
        { id: ONE.id, tag: 'AST-1', outcome: 'done', params: {} },
        {
          id: TWO.id,
          tag: 'AST-2',
          outcome: 'skipped',
          code: 'asset_move_not_allowed',
          field: null,
          params: { allowed: 0 },
        },
      ],
    });
    act(() => {
      realtime.publish(`:user:${ME}`, { type: 'assets.bulk_progress', ids: [job().id] });
    });
    await waitFor(() => {
      expect(screen.getByTestId('asset-bulk-summary').textContent).toBe('Done: 1. Skipped: 1.');
    });
    const skipped = screen.getByTestId('asset-bulk-skipped');
    expect(skipped.textContent).toContain('AST-2');
    expect(skipped.textContent).not.toContain('asset_move_not_allowed');
  });

  it('merging two shows each field side by side and sends the choice', async () => {
    window.history.pushState({}, '', '/assets');
    const fields = [
      { field: 'name', survivor: 'Laptop 1', merged: 'Laptop 2', side: 'survivor', hidden: false },
      { field: 'location', survivor: null, merged: 'Store', side: 'merged', hidden: false },
      { field: 'purchase_price', survivor: null, merged: null, side: 'survivor', hidden: true },
    ];
    const fake = assetsApi({
      routes: {
        'GET /api/v1/assets/merge-preview': {
          body: { survivor: ONE, merged: TWO, swapped: false, fields },
        },
        'GET /api/v1/procurement/vendors': {
          body: { items: [], next_cursor: null, has_more: false },
        },
        'POST /api/v1/assets/merges': {
          status: 201,
          body: { merge_id: 'm1', survivor: ONE, mapping: [], moved: {} },
        },
        [`GET /api/v1/assets/${ONE.id}`]: { body: ONE },
      },
    });
    restore = fake.restore;
    render(<App />);
    await pickBoth();
    fireEvent.click(screen.getByTestId('assets-merge-open'));
    const table = await screen.findByTestId('asset-merge-fields');
    expect(table.textContent).toContain('Store');
    expect(table.textContent).toContain('Hidden'); // money without the right
    expect(table.textContent).not.toContain('purchase_price');
    fireEvent.click(screen.getByTestId('asset-merge-name-merged'));
    fireEvent.click(screen.getByTestId('asset-merge-confirm'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/assets/merges')).toHaveLength(1);
    });
    expect(fake.find('POST', '/api/v1/assets/merges')[0]?.body).toEqual({
      survivor_id: ONE.id,
      survivor_version: 3,
      merged_id: TWO.id,
      merged_version: 3,
      choices: { name: 'merged' },
    });
  });

  it('the merge preview says what moves, in words (R1: loans and bookings)', () => {
    // English plurals as i18next picks them: `_one` for 1, `_other` otherwise.
    const plural = ((key: string, params: Record<string, string | number> = {}) => {
      const words = en as Record<string, string>;
      const count = params.count;
      const found =
        words[key] ??
        (typeof count === 'number' ? words[`${key}_${count === 1 ? 'one' : 'other'}`] : undefined);
      return (found ?? key).replace(/\{\{(\w+)\}\}/g, (_, name: string) =>
        String(params[name] ?? ''),
      );
    }) as never;
    expect(mergeMovingText(plural, undefined)).toBeNull();
    expect(mergeMovingText(plural, { loans: 0, bookings: 0 })).toBeNull();
    expect(mergeMovingText(plural, { loans: 1, bookings: 2 })).toBe(
      '1 open loan and 2 bookings will move to the asset you keep.',
    );
    expect(mergeMovingText(plural, { loans: 1, bookings: 0 })).toBe(
      '1 open loan will move to the asset you keep.',
    );
    expect(mergeMovingText(plural, { loans: 0, bookings: 1 })).toBe(
      '1 booking will move to the asset you keep.',
    );
    const text = mergeRefusalText(
      t,
      {
        code: 'asset_merge_booking_clash',
        params: {
          asset: 'AST-1',
          starts_at: '2026-12-07T09:00:00Z',
          ends_at: '2026-12-08T09:00:00Z',
        },
      },
      (iso) => `<${iso.slice(0, 10)}>`,
    );
    expect(text).toContain('AST-1 is already booked from <2026-12-07> to <2026-12-08>');
    expect(text).not.toContain('asset_merge');
    const held = mergeRefusalText(
      t,
      { code: 'asset_merge_survivor_held', params: { asset: 'AST-1', holder_kind: 'user' } },
      String,
    );
    expect(held).toContain('AST-1 is already held by someone else');
    expect(held).not.toContain('user');
    expect(mergeRefusalText(t, { code: 'asset_merge_no_such_code' }, String)).toBe(
      en['errors.bad_request'],
    );
  });

  it('the merge dialog shows what will move, and a refusal holds the merge back', async () => {
    window.history.pushState({}, '', '/assets');
    const fields = [
      { field: 'name', survivor: 'Laptop 1', merged: 'Laptop 2', side: 'survivor', hidden: false },
    ];
    let refusal: { code: string; params: Record<string, string> } | null = null;
    const fake = assetsApi({
      routes: {
        'GET /api/v1/assets/merge-preview': () => ({
          body: {
            survivor: ONE,
            merged: TWO,
            swapped: false,
            fields,
            moving: { loans: 1, bookings: 2 },
            refusal,
          },
        }),
        'GET /api/v1/procurement/vendors': {
          body: { items: [], next_cursor: null, has_more: false },
        },
      },
    });
    restore = fake.restore;
    render(<App />);
    await pickBoth();
    fireEvent.click(screen.getByTestId('assets-merge-open'));
    const moving = await screen.findByTestId('asset-merge-moving');
    expect(moving.textContent).toBe('1 open loan and 2 bookings will move to the asset you keep.');
    expect(screen.queryByTestId('asset-merge-refusal')).toBeNull();
    refusal = {
      code: 'asset_merge_both_on_loan',
      params: { asset: 'AST-2', merged: 'AST-1' },
    };
    fireEvent.click(screen.getByTestId('asset-merge-swap')); // the other way round: refused
    const refused = await screen.findByTestId('asset-merge-refusal');
    expect(refused.textContent).toContain('AST-2 and AST-1 are both on loan');
    expect(refused.textContent).not.toContain('asset_merge');
    expect(screen.queryByTestId('asset-merge-moving')).toBeNull();
    const ok = screen.getByTestId('asset-merge-confirm');
    expect(ok.hasAttribute('disabled') || ok.getAttribute('aria-disabled') === 'true').toBe(true);
  });

  it('merge needs exactly two assets picked', async () => {
    window.history.pushState({}, '', '/assets');
    const fake = assetsApi();
    restore = fake.restore;
    render(<App />);
    await screen.findByTestId(`asset-row-${ONE.id}`);
    const row = screen.getByTestId(`asset-row-${ONE.id}`).closest('tr');
    if (row === null) throw new Error('no row');
    fireEvent.click(within(row).getByRole('checkbox'));
    const merge = await screen.findByTestId('assets-merge-open');
    expect(merge.hasAttribute('disabled') || merge.getAttribute('aria-disabled') === 'true').toBe(
      true,
    );
  });

  it('restoring a merged asset warns first, then restores on confirmation', async () => {
    window.history.pushState({}, '', '/assets?view=trash');
    const fake = assetsApi({
      routes: {
        [`POST /api/v1/assets/${TWO.id}/restore`]: (call) =>
          call.url.searchParams.get('confirm_merged') === 'true'
            ? { body: TWO }
            : {
                status: 409,
                body: problem(409, 'asset_restore_merged', { params: { asset: 'AST-1' } }),
              },
      },
    });
    restore = fake.restore;
    render(<App />);
    fireEvent.click(await screen.findByTestId(`asset-restore-${TWO.id}`));
    const ok = await screen.findByTestId('asset-restore-merged-ok');
    expect(document.body.textContent).toContain('This asset was merged into');
    fireEvent.click(ok);
    await waitFor(() => {
      const calls = fake.find('POST', `/api/v1/assets/${TWO.id}/restore`);
      expect(calls.map((c) => c.url.searchParams.get('confirm_merged'))).toEqual(['false', 'true']);
    });
  });

  it('the import wizard: a dry run with its problems, then the run with If-Match', async () => {
    window.history.pushState({}, '', '/assets');
    const checked: AssetImport = {
      id: '01900000-0000-7000-8000-0000000a1001',
      kind: 'assets',
      mode: 'add_update',
      match_on: 'serial_number',
      dry_run: true,
      file_name: 'assets.csv',
      file_format: 'csv',
      status: 'checked',
      total: 3,
      processed: 3,
      created_count: 1,
      updated_count: 1,
      failed_count: 1,
      problems: [{ row: 4, field: 'site', code: 'site_not_found' }],
      failure: null,
      failure_detail: null,
      created_at: '2026-11-11T00:00:00Z',
      checked_at: '2026-11-11T00:00:01Z',
      finished_at: null,
      version: 4,
    };
    const fake = assetsApi({
      routes: {
        'POST /api/v1/assets/imports': {
          status: 201,
          body: { ...checked, status: 'queued', version: 1 },
        },
        'POST /api/v1/assets/imports/preview': { body: PREVIEW },
        'GET /api/v1/assets/imports': { body: [] },
        [`GET /api/v1/assets/imports/${checked.id}`]: { body: checked },
        [`POST /api/v1/assets/imports/${checked.id}/run`]: {
          body: { ...checked, dry_run: false, status: 'queued', version: 5 },
        },
      },
    });
    restore = fake.restore;
    render(<App />);
    fireEvent.click(await screen.findByTestId('assets-header-actions-more')); // template C: in "More"
    fireEvent.click(await screen.findByTestId('assets-import-open'));
    const input = await screen.findByTestId('asset-import-file');
    // The limits are shown before the person picks a file.
    expect(document.body.textContent).toContain('up to 25 MB and 20,000 rows');
    fireEvent.change(input, { target: { files: [new File(['1'], 'assets.csv')] } });
    fireEvent.click(screen.getByTestId('asset-import-next'));
    fireEvent.click(await screen.findByTestId('asset-import-check'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/assets/imports')).toHaveLength(1);
    });
    const upload = fake.find('POST', '/api/v1/assets/imports')[0];
    expect(upload?.url.searchParams.get('dry_run')).toBe('true');
    expect(upload?.url.searchParams.get('kind')).toBe('assets');
    expect(upload?.url.searchParams.get('match_on')).toBe('serial_number');
    // The mapping travels by position, one field per column ('' : not imported).
    expect(JSON.parse(upload?.url.searchParams.get('mapping') ?? '[]')).toEqual([
      'serial_number',
      'name',
      'product',
      '',
    ]);
    expect((await screen.findByTestId('asset-import-would')).textContent).toBe(
      'Would add 1 and update 1. Rows with problems: 1.',
    );
    const problems = screen.getByTestId('asset-import-problems');
    expect(problems.textContent).toContain('Site');
    expect(problems.textContent).not.toContain('site_not_found');
    fireEvent.click(screen.getByTestId('asset-import-run'));
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/assets/imports/${checked.id}/run`)).toHaveLength(1);
    });
    expect(
      fake.find('POST', `/api/v1/assets/imports/${checked.id}/run`)[0]?.headers.get('If-Match'),
    ).toBe('"4"');
  });

  it('a file over the 25 MB cap is refused in words before any upload', async () => {
    window.history.pushState({}, '', '/assets');
    const fake = assetsApi({ routes: { 'GET /api/v1/assets/imports': { body: [] } } });
    restore = fake.restore;
    render(<App />);
    fireEvent.click(await screen.findByTestId('assets-header-actions-more')); // template C: in "More"
    fireEvent.click(await screen.findByTestId('assets-import-open'));
    const huge = new File(['1'], 'huge.csv');
    Object.defineProperty(huge, 'size', { value: 25 * 1024 * 1024 + 1 });
    fireEvent.change(await screen.findByTestId('asset-import-file'), {
      target: { files: [huge] },
    });
    fireEvent.click(screen.getByTestId('asset-import-next'));
    const shown = await screen.findByTestId('asset-import-problem');
    expect(shown.textContent).toContain('The file is larger than 25 MB.');
    expect(shown.textContent).not.toContain('{{');
    expect(fake.find('POST', '/api/v1/assets/imports/preview')).toHaveLength(0);
    expect(fake.find('POST', '/api/v1/assets/imports')).toHaveLength(0);
  });

  it('the export sends the list as shown, with money only when the person may see it', async () => {
    window.history.pushState({}, '', '/assets');
    const fake = assetsApi({
      permissions: ['assets.view', 'assets.manage', 'reports.export'],
      routes: { 'POST /api/v1/reports/exports': { status: 202, body: {} } },
    });
    restore = fake.restore;
    render(<App />);
    fireEvent.click(await screen.findByTestId('assets-export'));
    expect((await screen.findByTestId('assets-export-money')).textContent).toBe(
      'Costs are left out.',
    );
    fireEvent.click(screen.getByTestId('assets-export-start'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/reports/exports')).toHaveLength(1);
    });
    const body = fake.find('POST', '/api/v1/reports/exports')[0]?.body as {
      definition: { entity: string; columns: string[] };
    };
    expect(body.definition.entity).toBe('asset');
    expect(body.definition.columns.some((c) => MONEY_COLUMNS.includes(c))).toBe(false);
  });

  it('a built-in view that is no filter is not exported, and says why', async () => {
    window.history.pushState({}, '', '/assets?view=loanable');
    const fake = assetsApi();
    restore = fake.restore;
    render(<App />);
    const button = await screen.findByTestId('assets-export');
    expect(button.hasAttribute('disabled')).toBe(true);
  });

  it('field mapping: the suggestion, names in any language, one heading per field', () => {
    const preview: AssetImportPreview = {
      ...PREVIEW,
      headings: ['S/N', 'Asset tag', 'الموقع', '', 'Notes'],
      suggested: ['serial_number', '', '', '', ''],
    };
    const names = (field: string) =>
      field === 'location' ? ['Location', 'الموقع'] : [columnText(t, field)];
    const mapping = initialMapping(preview, names);
    expect(mapping).toEqual(['serial_number', 'tag', 'location', '', '']);
    expect(missingRequired(preview, mapping)).toEqual(['name', 'product']);
    // A field chosen again moves: the column that had it goes back to "Don't import".
    const moved = chooseField(mapping, 4, 'tag');
    expect(moved).toEqual(['serial_number', '', 'location', '', 'tag']);
    expect(chooseField(moved, 4, '')).toEqual(['serial_number', '', 'location', '', '']);
    // A mapped import's problem names the file's own heading, or the column's position.
    expect(problemColumn(t, { row: 2, field: 'product', code: 'x', heading: 'Model' })).toBe(
      'Model',
    );
    expect(problemColumn(t, { row: 2, field: 'product', code: 'x', column: 4 })).toBe('Column 4');
    expect(problemColumn(t, { row: 2, field: 'product', code: 'x' })).toBe('Product');
  });

  it('match columns: prefilled, required fields block the check, "Don\'t import" skips', async () => {
    window.history.pushState({}, '', '/assets');
    const fake = assetsApi({
      routes: {
        'POST /api/v1/assets/imports/preview': {
          body: {
            ...PREVIEW,
            headings: ['Serial number', 'Name', 'Model', 'Notes', ''],
            samples: [...PREVIEW.samples, ['blank heading']],
            suggested: ['serial_number', 'name', '', '', ''],
          },
        },
        'GET /api/v1/assets/imports': { body: [] },
      },
    });
    restore = fake.restore;
    render(<App />);
    fireEvent.click(await screen.findByTestId('assets-header-actions-more'));
    fireEvent.click(await screen.findByTestId('assets-import-open'));
    fireEvent.change(await screen.findByTestId('asset-import-file'), {
      target: { files: [new File(['1'], 'register.csv')] },
    });
    fireEvent.click(screen.getByTestId('asset-import-next'));
    const step = await screen.findByTestId('asset-import-match-step');
    const preview = fake.find('POST', '/api/v1/assets/imports/preview')[0];
    expect(preview?.url.searchParams.get('kind')).toBe('assets');
    // Headings with their samples; the suggestion is chosen; "Model" names no field yet.
    expect(step.textContent).toContain('Serial number');
    expect(step.textContent).toContain('SN-1');
    expect(screen.getByTestId('asset-import-field-0').textContent).toContain('Serial number');
    expect(screen.getByTestId('asset-import-field-3').textContent).toContain("Don't import");
    const missing = screen.getByTestId('asset-import-required-missing');
    expect(missing.textContent).toContain('Product');
    expect(missing.textContent).not.toContain('product');
    expect(screen.getByTestId('asset-import-check').hasAttribute('disabled')).toBe(true);
    // Each field select is named for its column (keyboard and screen readers).
    expect(screen.getAllByLabelText('Field for the column Model').length).toBeGreaterThan(0);
    // A blank heading is named by its position.
    expect(step.textContent).toContain('Column 5');
    expect(step.textContent).toContain('blank heading');
    // No import was made yet.
    expect(fake.find('POST', '/api/v1/assets/imports')).toHaveLength(0);
    // Back returns to the file, keeping it.
    fireEvent.click(screen.getByTestId('asset-import-back'));
    expect((await screen.findByTestId('asset-import-file-name')).textContent).toBe('register.csv');
  });

  it('match columns reads right to left in Arabic, with the custom field in Arabic', async () => {
    window.history.pushState({}, '', '/assets');
    const fake = assetsApi({
      locale: 'ar',
      routes: {
        'POST /api/v1/assets/imports/preview': {
          body: { ...PREVIEW, suggested: ['serial_number', 'name', 'product', 'custom.branch'] },
        },
        'GET /api/v1/assets/imports': { body: [] },
      },
    });
    restore = fake.restore;
    render(<App />);
    fireEvent.click(await screen.findByTestId('assets-header-actions-more'));
    fireEvent.click(await screen.findByTestId('assets-import-open'));
    fireEvent.change(await screen.findByTestId('asset-import-file'), {
      target: { files: [new File(['1'], 'register.csv')] },
    });
    fireEvent.click(screen.getByTestId('asset-import-next'));
    const step = await screen.findByTestId('asset-import-match-step');
    await waitFor(() => {
      expect(document.documentElement.getAttribute('dir')).toBe('rtl');
    });
    expect(step.textContent).toContain('العمود في ملفك');
    expect(screen.getByTestId('asset-import-field-3').textContent).toContain('رمز الفرع');
    expect(step.textContent).not.toContain('custom.');
    expect(step.textContent).not.toContain('serial_number');
    expect(screen.queryByTestId('asset-import-required-missing')).toBeNull();
  });

  it('the import wizard and the bulk dialog read right to left in Arabic and Urdu', async () => {
    for (const locale of ['ar', 'ur'] as const) {
      window.history.pushState({}, '', '/assets');
      const fake = assetsApi({ locale });
      restore = fake.restore;
      const { unmount } = render(<App />);
      fireEvent.click(await screen.findByTestId('assets-header-actions-more')); // template C: in "More"
      fireEvent.click(await screen.findByTestId('assets-import-open'));
      const drawer = await screen.findByTestId('asset-import-drawer');
      await waitFor(() => {
        expect(document.documentElement.getAttribute('dir')).toBe('rtl');
      });
      expect(drawer.textContent).toContain(locale === 'ar' ? 'استيراد من ملف' : 'فائل سے درآمد');
      expect(drawer.textContent).not.toContain('asset_import');
      unmount();
      fake.restore();
    }
  });
});

// REQ-AST-051, Release 1: "select all N". Once every row shown is ticked and the list counts more,
// the bar offers every matching asset; choosing it asks the bulk job for the list's own query
// (the server resolves the assets as the list shows them). Over the cap the link says the limit
// and is disabled with the reason.
describe('console: select all matching assets for a bulk job (REQ-AST-051)', () => {
  const TYPE = ONE.product_type_id;
  const counted = (total: number) => ({ ...page([ONE, TWO]), estimated_total: total });

  it('offers all N only when every row shown is ticked and more match', () => {
    const base = { max: 1000 };
    expect(selectAllOffer({ ...base, selected: 2, shown: 2, total: 120 })).toEqual({
      kind: 'offer',
      count: 120,
    });
    expect(selectAllOffer({ ...base, selected: 1, shown: 2, total: 120 }).kind).toBe('none');
    expect(selectAllOffer({ ...base, selected: 2, shown: 2, total: 2 }).kind).toBe('none');
    expect(selectAllOffer({ ...base, selected: 2, shown: 2, total: undefined }).kind).toBe('none');
    expect(selectAllOffer({ ...base, selected: 0, shown: 0, total: 5 }).kind).toBe('none');
    expect(selectAllOffer({ ...base, selected: 2, shown: 2, total: 1000 }).kind).toBe('offer');
    expect(selectAllOffer({ ...base, selected: 2, shown: 2, total: 1001 })).toEqual({
      kind: 'too_many',
      count: 1001,
      capped: false,
    });
    expect(selectAllOffer({ ...base, selected: 2, shown: 2, total: LIST_TOTAL_CAP })).toEqual({
      kind: 'too_many',
      count: LIST_TOTAL_CAP,
      capped: true,
    });
  });

  it('choosing all N sends the list query as a filter job, and Clear selection returns', async () => {
    window.history.pushState({}, '', `/assets?type=${TYPE}`);
    const fake = assetsApi({
      routes: {
        'GET /api/v1/assets': { body: counted(120) },
        'POST /api/v1/assets/bulk-jobs': { status: 202, body: job({ action: 'edit', total: 120 }) },
        [`GET /api/v1/assets/bulk-jobs/${job().id}`]: { body: job({ action: 'edit', total: 120 }) },
      },
    });
    restore = fake.restore;
    render(<App />);
    await pickBoth();
    const offer = await screen.findByTestId('assets-select-all-offer');
    expect(offer.textContent).toContain('Every asset on this page is selected (2).');
    fireEvent.click(within(offer).getByTestId('assets-select-all'));
    expect(screen.getByTestId('assets-selected-count').textContent).toBe(
      'All matching assets are selected (120).',
    );
    expect(screen.queryByTestId('assets-select-all-offer')).toBeNull();
    expect(screen.queryByTestId('assets-merge-open')).toBeNull(); // ticked-row actions step aside
    // Clear selection drops the whole choice.
    fireEvent.click(screen.getByTestId('assets-selection-clear'));
    expect(screen.queryByTestId('assets-selection')).toBeNull();
    // Again, and this time run a job on all 120.
    await pickBoth();
    fireEvent.click(
      within(await screen.findByTestId('assets-select-all-offer')).getByRole('button'),
    );
    fireEvent.click(screen.getByTestId('assets-bulk-open'));
    const dialog = await screen.findByTestId('asset-bulk-dialog');
    expect(within(dialog).getByTestId('asset-bulk-chosen').textContent).toContain(
      'Every asset matching the list: 120.',
    );
    fireEvent.change(within(dialog).getByTestId('asset-bulk-location'), {
      target: { value: 'Shelf 2' },
    });
    fireEvent.click(screen.getByTestId('asset-bulk-start'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/assets/bulk-jobs')).toHaveLength(1);
    });
    const sent = fake.find('POST', '/api/v1/assets/bulk-jobs')[0];
    expect(sent?.body).toEqual({
      action: 'edit',
      asset_ids: [],
      all_matching: true,
      changes: { location: 'Shelf 2' },
    });
    // The list's own query, as the list sends it: here the tree node.
    expect(sent?.url.searchParams.get('product_type')).toBe(TYPE);
    expect(sent?.headers.get('Idempotency-Key')).not.toBeNull();
    await screen.findByTestId('asset-bulk-progress');
  });

  it('over the cap the link says the limit and is disabled with the reason', async () => {
    window.history.pushState({}, '', '/assets');
    const fake = assetsApi({ routes: { 'GET /api/v1/assets': { body: counted(1500) } } });
    restore = fake.restore;
    render(<App />);
    await pickBoth();
    const offer = await screen.findByTestId('assets-select-all-offer');
    const link = within(offer).getByTestId('assets-select-all');
    expect(link.textContent).toBe('Select all matching assets (at most 1000)');
    expect(link.hasAttribute('disabled')).toBe(true);
    const why = within(offer).getByTestId('assets-select-all-why');
    expect(link.getAttribute('aria-describedby')).toBe(why.id);
    expect(why.textContent).toContain('1500 assets match, and one change takes at most 1000.');
    fireEvent.click(link);
    expect(screen.getByTestId('assets-selected-count').textContent).toBe('2 selected');
  });

  it('a page not fully ticked is not offered all N', async () => {
    window.history.pushState({}, '', '/assets');
    const fake = assetsApi({ routes: { 'GET /api/v1/assets': { body: counted(120) } } });
    restore = fake.restore;
    render(<App />);
    const row = (await screen.findByTestId(`asset-row-${ONE.id}`)).closest('tr');
    if (row === null) throw new Error('no row');
    fireEvent.click(within(row).getByRole('checkbox'));
    await screen.findByTestId('assets-selection');
    expect(screen.queryByTestId('assets-select-all-offer')).toBeNull();
  });

  it('the offer reads right to left in Arabic and Urdu, in words', async () => {
    for (const locale of ['ar', 'ur'] as const) {
      window.history.pushState({}, '', '/assets');
      const fake = assetsApi({ locale, routes: { 'GET /api/v1/assets': { body: counted(120) } } });
      restore = fake.restore;
      const { unmount } = render(<App />);
      await pickBoth();
      const offer = await screen.findByTestId('assets-select-all-offer');
      await waitFor(() => {
        expect(document.documentElement.getAttribute('dir')).toBe('rtl');
      });
      expect(offer.textContent).toContain(
        locale === 'ar' ? 'تحديد كل الأصول المطابقة' : 'تمام مماثل اثاثے منتخب کریں',
      );
      expect(offer.textContent).not.toContain('assets.bulk');
      unmount();
      fake.restore();
    }
  });
});

// QA 2026-11-12 V-03: the list header keeps to template C, the type tree waits behind a button
// on a phone, and the table scrolls inside its box with the tag and the state pinned at its
// sides (Ant Design pins the start side on the right in Arabic).
describe('console: the asset list fits its box (QA 2026-11-12 V-03)', () => {
  // The setup's matchMedia (every query false: a phone); `wide` matches every min-width.
  const narrowMedia = Object.getOwnPropertyDescriptor(window, 'matchMedia');
  afterEach(() => {
    if (narrowMedia !== undefined) Object.defineProperty(window, 'matchMedia', narrowMedia);
  });
  const wide = () => {
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      value: (query: string) => ({
        matches: query.includes('min-width'),
        media: query,
        onchange: null,
        addListener: () => undefined,
        removeListener: () => undefined,
        addEventListener: () => undefined,
        removeEventListener: () => undefined,
        dispatchEvent: () => false,
      }),
    });
  };
  const headerCell = (text: string) => {
    const cell = screen.getAllByRole('columnheader').find((th) => th.textContent === text);
    if (cell === undefined) throw new Error(`no column ${text}`);
    return cell;
  };

  it('the header shows Export, More and Add asset; the registers and the import are in More', async () => {
    window.history.pushState({}, '', '/assets');
    const fake = assetsApi();
    restore = fake.restore;
    render(<App />);
    const actions = await screen.findByTestId('assets-header-actions');
    await screen.findByTestId('asset-add');
    const buttons = within(actions).getAllByRole('button');
    expect(buttons.map((b) => b.textContent.trim())).toEqual(['Export', 'More', 'Add asset']);
    expect(screen.queryByTestId('assets-vendors-link')).toBeNull();
    fireEvent.click(screen.getByTestId('assets-header-actions-more'));
    for (const id of [
      'assets-import-open',
      'report-my-exports',
      'assets-vendors-link',
      'assets-groups-link',
      'assets-loans-link',
      'assets-consumables-link',
      'assets-audits-link',
    ]) {
      expect(await screen.findByTestId(id)).toBeTruthy();
    }
    fireEvent.click(screen.getByTestId('report-my-exports'));
    expect(await screen.findByTestId('report-exports-drawer')).toBeTruthy();
  });

  it('on a phone the type tree opens from its button, which names the chosen type', async () => {
    window.history.pushState({}, '', '/assets');
    const fake = assetsApi();
    restore = fake.restore;
    render(<App />);
    const toggle = await screen.findByTestId('asset-tree-toggle');
    await screen.findByTestId(`asset-row-${ONE.id}`);
    expect(screen.queryByRole('tree')).toBeNull();
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    expect(toggle.textContent).toBe('Product types');
    fireEvent.click(toggle);
    expect(await screen.findByRole('tree', { name: 'Product types' })).toBeTruthy();
    expect(toggle.getAttribute('aria-expanded')).toBe('true');
    // Nothing is pinned on a phone: the pinned columns would take most of its width.
    expect(headerCell('Asset tag').className).not.toContain('ant-table-cell-fix');
  });

  // The pane the table scrolls in, at a given width: State is pinned only while the table fits
  // it (QA 12-14 R4-17). jsdom has no ResizeObserver; this one reports `width` for what it sees.
  const paneAt = (width: number) => {
    const before = globalThis.ResizeObserver;
    // DOMRect's fields are getters, so the rect is a plain one with the same fields.
    const rect = () => {
      const { x, y, top, left, right, bottom, height } = new DOMRect(0, 0, width, 40);
      return { x, y, top, left, right, bottom, height, width, toJSON: () => ({}) };
    };
    function Fixed(callback: ResizeObserverCallback) {
      const observer = {
        observe: (element: Element) => {
          element.getBoundingClientRect = rect;
          callback([], observer);
        },
        unobserve: () => undefined,
        disconnect: () => undefined,
      };
      return observer;
    }
    globalThis.ResizeObserver = Fixed as unknown as typeof ResizeObserver;
    return () => {
      globalThis.ResizeObserver = before;
    };
  };

  it('wide: the tree sits beside the list, the table knows its width, tag and state are pinned', async () => {
    wide();
    const unpane = paneAt(1600);
    window.history.pushState({}, '', '/assets');
    const fake = assetsApi();
    restore = fake.restore;
    render(<App />);
    expect(await screen.findByRole('tree', { name: 'Product types' })).toBeTruthy();
    expect(screen.queryByTestId('asset-tree-toggle')).toBeNull();
    await screen.findByTestId(`asset-row-${ONE.id}`);
    const table = screen.getByTestId(`asset-row-${ONE.id}`).closest('table');
    // 48 (boxes) + the spec's nine columns' own widths (REQ-AST-047; the parent column is 160,
    // QA 12-13 C-10). The pane is wider here, so the State column is pinned at the end.
    expect(table?.style.width).toBe('1548px');
    expect(headerCell('Asset tag').className).toContain('ant-table-cell-fix-left');
    const state = headerCell('State');
    expect(state.className).toContain('ant-table-cell-fix-right');
    // The state is the last column (pinned at the end side, the sideways-scroll cue).
    expect(state.nextElementSibling).toBeNull();
    unpane();
  });

  it('a pane narrower than the table (1470 px window): State scrolls, only the tag is pinned', async () => {
    wide();
    const unpane = paneAt(946);
    window.history.pushState({}, '', '/assets');
    const fake = assetsApi();
    restore = fake.restore;
    render(<App />);
    await screen.findByTestId(`asset-row-${ONE.id}`);
    expect(headerCell('Asset tag').className).toContain('ant-table-cell-fix-left');
    // A pinned end column would cover Parent asset at rest (QA 12-14 R4-17).
    expect(headerCell('State').className).not.toContain('ant-table-cell-fix');
    // The serial number left the default set (REQ-AST-047's nine); it is in the chooser.
    expect(
      screen.getAllByRole('columnheader').some((th) => th.textContent === 'Serial number'),
    ).toBe(false);
    unpane();
  });

  it('wide, in Arabic: the tag stays pinned at the start side, now the right one', async () => {
    wide();
    const unpane = paneAt(1600);
    window.history.pushState({}, '', '/assets');
    const fake = assetsApi({ locale: 'ar' });
    restore = fake.restore;
    render(<App />);
    await screen.findByTestId(`asset-row-${ONE.id}`);
    await waitFor(() => {
      expect(document.documentElement.getAttribute('dir')).toBe('rtl');
    });
    const tag = await waitFor(() => {
      const cell = screen
        .getAllByRole('columnheader')
        .find((th) => th.textContent === label('assets.record.tag', 'ar'));
      if (cell === undefined) throw new Error('no tag column');
      expect(cell.className).toContain('ant-table-cell-fix-right');
      return cell;
    });
    expect(tag.className).not.toContain('ant-table-cell-fix-left');
    const state = screen
      .getAllByRole('columnheader')
      .find((th) => th.textContent === label('assets.record.state', 'ar'));
    expect(state?.className).toContain('ant-table-cell-fix-left');
    unpane();
  });
});

// QA 2026-11-12 F-03: one control for the file. The browser's own input never shows (Ant
// Design's form styles once overrode its `hidden`); the styled button says what is chosen.
describe('console: the import drawer has one file control (QA 2026-11-12 F-03)', () => {
  it('the native input stays hidden; the chosen file shows in the styled control, in every language', async () => {
    const empty = {
      en: 'No file chosen',
      ar: 'لم يُختر أي ملف',
      ur: 'کوئی فائل منتخب نہیں کی گئی',
    };
    for (const locale of ['en', 'ar', 'ur'] as const) {
      window.history.pushState({}, '', '/assets');
      const fake = assetsApi({ locale, routes: { 'GET /api/v1/assets/imports': { body: [] } } });
      restore = fake.restore;
      const { unmount } = render(<App />);
      fireEvent.click(await screen.findByTestId('assets-header-actions-more'));
      fireEvent.click(await screen.findByTestId('assets-import-open'));
      const input = await screen.findByTestId('asset-import-file');
      expect(input.style.display).toBe('none');
      expect(input.getAttribute('tabindex')).toBe('-1');
      expect(input.getAttribute('aria-hidden')).toBe('true');
      const name = screen.getByTestId('asset-import-file-name');
      expect(name.textContent).toBe(empty[locale]);
      fireEvent.change(input, { target: { files: [new File(['1'], 'أصول-2026.csv')] } });
      expect(name.textContent).toBe('أصول-2026.csv');
      expect(name.querySelector('bdi')?.getAttribute('dir')).toBe('auto');
      unmount();
      fake.restore();
    }
  });
});
