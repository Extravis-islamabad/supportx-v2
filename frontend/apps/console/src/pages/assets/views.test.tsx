import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import type { AssetProductType, AssetRecord, AssetState } from '@supportx/api-client';

import { App } from '../../App';
import { consoleApi, fakeSession, problem } from '../../test/api';
import {
  columnCatalogue,
  DEFAULT_COLUMNS,
  isMoneyColumn,
  MONEY_COLUMNS,
  shownColumns,
} from './columns';
import { raisePath } from './raise';
import { branchCounts, startsWith } from './typeCounts';

// WP-049b s4a: the product type tree (keyboard, counts, a node and its types), built-in and
// saved views with favourites, widths kept per view, the linked records panel, raising a work
// item from an asset.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

const typeOf = (id: string, apiName: string, en: string, parent: string | null, sort = 0) =>
  ({
    id,
    parent_id: parent,
    api_name: apiName,
    names: { en },
    icon: null,
    category: 'it',
    kind: 'asset',
    description: null,
    life_cycle_id: null,
    tag_pattern: null,
    ack_required: false,
    holds_data: null,
    depreciation_factor: '2',
    sort,
    version: 1,
  }) satisfies AssetProductType;
const COMPUTER = '01900000-0000-7000-8000-0000000c0001';
const STATION = '01900000-0000-7000-8000-0000000c0002';
const LAPTOP = '01900000-0000-7000-8000-0000000c0003';
const PHONE = '01900000-0000-7000-8000-0000000c0004';
const types = [
  typeOf(COMPUTER, 'computer', 'Computer', null, 0),
  typeOf(STATION, 'workstation', 'Workstation', COMPUTER, 0),
  typeOf(LAPTOP, 'laptop', 'Laptop', COMPUTER, 1),
  typeOf(PHONE, 'phone', 'Phone', null, 1),
];
const state: AssetState = {
  id: '01900000-0000-7000-8000-00000000a001',
  code: 'in_stock',
  names: { en: 'In stock' },
  category: 'in_stock',
  reason_required: false,
  is_default_for_category: true,
  system: false,
  sort: 0,
  version: 1,
};
const asset: AssetRecord = {
  id: '01900000-0000-7000-8000-00000000d001',
  name: 'Station one',
  loanable: false,
  product_id: '01900000-0000-7000-8000-00000000e001',
  product_type_id: STATION,
  state_id: state.id,
  tag: 'AST-1',
  serial_number: 'SN-1',
  discovered_serial: null,
  barcode: null,
  vendor_id: null,
  site_id: null,
  owner_user_id: '01900000-0000-7000-8000-0000000f0001',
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
const listPage = {
  items: [asset],
  next_cursor: null,
  has_more: false,
  estimated_total: 1,
  people: { [asset.owner_user_id ?? '']: 'Aisha Khan' },
  parents: {},
  products: { [asset.product_id]: 'OptiPlex 7010' },
};
const savedView = {
  view_key: 'custom:01900000-0000-7000-8000-0000000b0001',
  saved_view_id: '01900000-0000-7000-8000-0000000b0001',
  name: 'Finance laptops',
  filter: { field: 'name', op: 'contains', value: 'Finance' },
  columns: [],
  sort: null,
  page_size: 50,
  favourite: true,
  version: 2,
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

function viewsApi(routes = {}, locale?: 'ar' | 'ur') {
  return consoleApi({
    me: fakeSession({ roles: ['tenant_admin'], ...(locale ? { locale } : {}) }),
    routes: {
      'GET /api/v1/assets': { body: listPage },
      'GET /api/v1/assets/product-types': { body: types },
      'GET /api/v1/assets/states': { body: [state] },
      'GET /api/v1/assets/type-counts': {
        body: {
          view: 'all',
          total: 6,
          types: [
            { product_type_id: STATION, count: 2 },
            { product_type_id: LAPTOP, count: 3 },
            { product_type_id: PHONE, count: 1 },
          ],
        },
      },
      'GET /api/v1/list-settings/assets': { body: { list_key: 'assets', views: [savedView] } },
      'GET /api/v1/list-settings/assets/views/all': { body: noSetting('all') },
      ...routes,
    },
  });
}

describe('console: asset views and tree (WP-049b s4a)', () => {
  it('a branch counts its own types and every type below it', () => {
    const counts = branchCounts(
      [{ ...types[0], children: [types[1], types[2]] }, { ...types[3] }] as never,
      new Map([
        [STATION, 2],
        [LAPTOP, 3],
        [PHONE, 1],
      ]),
    );
    expect(counts.get(COMPUTER)).toBe(5);
    expect(counts.get(STATION)).toBe(2);
    expect(counts.get(PHONE)).toBe(1);
  });

  it('the tree is a WAI-ARIA tree: arrows, Home/End, Enter lists a node and its types', async () => {
    window.history.pushState({}, '', '/assets');
    const fake = viewsApi();
    restore = fake.restore;
    render(<App />);
    // jsdom has no wide screen: the tree waits behind its button, as on a phone (V-03).
    fireEvent.click(await screen.findByTestId('asset-tree-toggle'));
    const tree = await screen.findByRole('tree', { name: 'Product types' });
    const all = within(tree).getByTestId('asset-tree-all');
    await waitFor(() => {
      expect(within(tree).getByTestId(`asset-tree-count-${COMPUTER}`).textContent).toContain(
        '5 assets',
      );
    });
    // One row in the tab order at a time (roving tabindex).
    expect(all.getAttribute('tabindex')).toBe('0');
    const computer = within(tree).getByTestId(`asset-tree-${COMPUTER}`);
    expect(computer.getAttribute('tabindex')).toBe('-1');
    expect(computer.getAttribute('aria-expanded')).toBe('true');
    expect(computer.getAttribute('aria-level')).toBe('1');
    // An open branch is named by its own row, not its children's text too (lane C, #404).
    expect(within(tree).getByRole('treeitem', { name: 'Computer, 5 assets' })).toBe(computer);
    all.focus();
    fireEvent.keyDown(all, { key: 'ArrowDown' });
    expect(document.activeElement).toBe(computer);
    fireEvent.keyDown(computer, { key: 'ArrowRight' }); // open: to the first child
    const station = within(tree).getByTestId(`asset-tree-${STATION}`);
    expect(document.activeElement).toBe(station);
    expect(station.getAttribute('aria-level')).toBe('2');
    fireEvent.keyDown(station, { key: 'ArrowLeft' }); // a leaf: to its parent
    expect(document.activeElement).toBe(computer);
    fireEvent.keyDown(computer, { key: 'ArrowLeft' }); // close the branch
    expect(computer.getAttribute('aria-expanded')).toBe('false');
    expect(within(tree).queryByTestId(`asset-tree-${STATION}`)).toBeNull();
    fireEvent.keyDown(computer, { key: 'End' });
    expect(document.activeElement).toBe(within(tree).getByTestId(`asset-tree-${PHONE}`));
    fireEvent.keyDown(within(tree).getByTestId(`asset-tree-${PHONE}`), { key: 'Home' });
    expect(document.activeElement).toBe(all);
    fireEvent.keyDown(all, { key: 'ArrowDown' });
    fireEvent.keyDown(computer, { key: 'Enter' });
    await waitFor(() => {
      expect(
        fake
          .find('GET', '/api/v1/assets')
          .some((call) => call.url.searchParams.get('product_type') === COMPUTER),
      ).toBe(true);
    });
    expect(computer.getAttribute('aria-selected')).toBe('true');
  });

  it("a row's name and count are joined the way the language joins them (، in Arabic and Urdu)", async () => {
    for (const locale of ['ar', 'ur'] as const) {
      window.history.pushState({}, '', '/assets');
      const fake = viewsApi({}, locale);
      restore = fake.restore;
      const { unmount } = render(<App />);
      // The tree sits behind its toggle on narrow screens (QA 2026-11-12 V-03), as jsdom is.
      fireEvent.click(await screen.findByTestId('asset-tree-toggle'));
      const tree = await screen.findByRole('tree');
      const computer = await within(tree).findByTestId(`asset-tree-${COMPUTER}`);
      await waitFor(() => {
        expect(computer.getAttribute('aria-label')).toMatch(/5/);
      });
      const label = computer.getAttribute('aria-label') ?? '';
      expect(label, locale).toContain('\u060C ');
      expect(label, locale).not.toContain(', ');
      unmount();
      restore();
    }
  });

  it('typeahead: a key moves to the next row starting with it, wrapping; quick keys make a prefix', async () => {
    window.history.pushState({}, '', '/assets');
    const fake = viewsApi();
    restore = fake.restore;
    render(<App />);
    // jsdom has no wide screen: the tree waits behind its button, as on a phone (V-03).
    fireEvent.click(await screen.findByTestId('asset-tree-toggle'));
    const tree = await screen.findByRole('tree', { name: 'Product types' });
    const row = (id: string) => within(tree).getByTestId(`asset-tree-${id}`);
    await waitFor(() => {
      expect(row(PHONE)).toBeTruthy();
    });
    const all = row('all');
    all.focus();
    fireEvent.keyDown(all, { key: 'L' }); // any case
    expect(document.activeElement).toBe(row(LAPTOP));
    await new Promise((done) => setTimeout(done, 600)); // past the prefix window
    fireEvent.keyDown(row(LAPTOP), { key: 'c' }); // wraps past the end to Computer
    expect(document.activeElement).toBe(row(COMPUTER));
    await new Promise((done) => setTimeout(done, 600));
    fireEvent.keyDown(row(COMPUTER), { key: 'p' });
    fireEvent.keyDown(row(PHONE), { key: 'h' }); // "ph": still Phone
    expect(document.activeElement).toBe(row(PHONE));
    await new Promise((done) => setTimeout(done, 600));
    fireEvent.keyDown(row(PHONE), { key: 'z' }); // nothing starts with it: focus stays
    expect(document.activeElement).toBe(row(PHONE));
  });

  it("typeahead matches in the person's language: Arabic and Urdu by their first letter", () => {
    expect(startsWith('Laptop', 'LA', 'en')).toBe(true);
    expect(startsWith('Écran', 'é', 'fr')).toBe(true);
    expect(startsWith('Laptop', 'lb', 'en')).toBe(false);
    expect(startsWith('حاسوب محمول', 'ح', 'ar')).toBe(true);
    expect(startsWith('حاسوب محمول', 'حز', 'ar')).toBe(true); // first letter only
    expect(startsWith('لیپ ٹاپ', 'ل', 'ur')).toBe(true);
    expect(startsWith('لیپ ٹاپ', 'ح', 'ur')).toBe(false);
  });

  it('shows the default columns with names, and favourites first in the view picker', async () => {
    window.history.pushState({}, '', '/assets');
    const fake = viewsApi();
    restore = fake.restore;
    render(<App />);
    const row = (await screen.findByTestId(`asset-row-${asset.id}`)).closest('tr');
    const cells = within(row as HTMLElement);
    expect(cells.getByText('Aisha Khan')).toBeTruthy();
    expect(cells.getByText('OptiPlex 7010')).toBeTruthy();
    expect(cells.getByText('Workstation')).toBeTruthy();
    // Widths are kept per person and view in the shared store.
    await waitFor(() => {
      expect(fake.find('GET', '/api/v1/list-settings/assets/views/all').length).toBeGreaterThan(0);
    });
    fireEvent.mouseDown(within(screen.getByTestId('assets-view')).getByRole('combobox'));
    const options = await screen.findAllByRole('option');
    expect(options[0]?.textContent).toContain('Finance laptops'); // the starred one leads
  });

  it('a built-in view and a saved view filter the list on the server', async () => {
    window.history.pushState({}, '', '/assets?view=warranty_expiring');
    const fake = viewsApi({
      'GET /api/v1/list-settings/assets/views/warranty_expiring': {
        body: noSetting('warranty_expiring'),
      },
      [`GET /api/v1/list-settings/assets/views/${savedView.view_key}`]: { body: savedView },
    });
    restore = fake.restore;
    render(<App />);
    await waitFor(() => {
      expect(
        fake
          .find('GET', '/api/v1/assets')
          .some((call) => call.url.searchParams.get('view') === 'warranty_expiring'),
      ).toBe(true);
    });
    window.history.pushState({}, '', `/assets?view=${savedView.view_key}`);
    window.dispatchEvent(new PopStateEvent('popstate'));
    await waitFor(() => {
      expect(
        fake
          .find('GET', '/api/v1/assets')
          .some((call) => call.url.searchParams.get('filter') === JSON.stringify(savedView.filter)),
      ).toBe(true);
    });
  });

  it('saves the list as a view and stars a built-in view from the views drawer', async () => {
    window.history.pushState({}, '', '/assets');
    const fake = viewsApi({
      'POST /api/v1/list-settings/assets/saved-views': {
        status: 201,
        body: { ...savedView, view_key: 'custom:01900000-0000-7000-8000-0000000b0002' },
      },
      'GET /api/v1/list-settings/assets/views/mine': { body: noSetting('mine') },
      'PUT /api/v1/list-settings/assets/views/mine': {
        body: { ...noSetting('mine'), favourite: true, version: 1 },
      },
    });
    restore = fake.restore;
    render(<App />);
    fireEvent.click(await screen.findByTestId('assets-views-open'));
    const drawer = await screen.findByTestId('assets-views-drawer');
    fireEvent.change(within(drawer).getByTestId('assets-view-name'), {
      target: { value: 'My stations' },
    });
    fireEvent.click(within(drawer).getByTestId('assets-view-save'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/list-settings/assets/saved-views')).toHaveLength(1);
    });
    const [made] = fake.find('POST', '/api/v1/list-settings/assets/saved-views');
    expect(made?.headers.get('Idempotency-Key')).toBeTruthy();
    expect((made?.body as { name: string }).name).toBe('My stations');
    const star = within(drawer).getByTestId('assets-view-star-mine');
    expect(star.getAttribute('aria-pressed')).toBe('false');
    fireEvent.click(star);
    await waitFor(() => {
      expect(fake.find('PUT', '/api/v1/list-settings/assets/views/mine')).toHaveLength(1);
    });
    const [put] = fake.find('PUT', '/api/v1/list-settings/assets/views/mine');
    expect((put?.body as { favourite: boolean }).favourite).toBe(true);
  });

  it('raises a work item with the asset and its holder filled in', () => {
    expect(raisePath('incident', 'tpl-1', asset)).toBe(
      `/incidents/new?template=tpl-1&asset=${asset.id}&requester=${asset.owner_user_id ?? ''}`,
    );
    expect(raisePath('service_request', 'item-1', asset)).toContain('/requests/new?item=item-1');
    expect(raisePath('change', 'tpl-2', asset)).not.toContain('asset=');
  });

  it('the linked records panel stays hidden while work items offer no links', async () => {
    window.history.pushState({}, '', `/assets/${asset.id}`);
    const fake = viewsApi({
      [`GET /api/v1/assets/${asset.id}`]: { body: asset, headers: { ETag: '"1"' } },
      [`GET /api/v1/assets/${asset.id}/history`]: { body: { items: [], next_cursor: null } },
      [`GET /api/v1/assets/${asset.id}/linked`]: { body: { available: false, kinds: [] } },
    });
    restore = fake.restore;
    render(<App />);
    await screen.findByTestId('asset-heading');
    await waitFor(() => {
      expect(fake.find('GET', `/api/v1/assets/${asset.id}/linked`).length).toBeGreaterThan(0);
    });
    expect(screen.queryByTestId('asset-linked-section')).toBeNull();
  });

  it('with links available, counts what you may see per kind', async () => {
    window.history.pushState({}, '', `/assets/${asset.id}`);
    const fake = viewsApi({
      [`GET /api/v1/assets/${asset.id}`]: { body: asset, headers: { ETag: '"1"' } },
      [`GET /api/v1/assets/${asset.id}/history`]: { body: { items: [], next_cursor: null } },
      [`GET /api/v1/assets/${asset.id}/linked`]: {
        body: { available: true, kinds: [{ kind: 'incident', still_worked: 1, total: 4 }] },
      },
    });
    restore = fake.restore;
    render(<App />);
    const counter = await screen.findByTestId('asset-linked-incident');
    expect(counter.textContent).toContain('1 of 4 not yet closed');
  });

  it('kinds with nothing linked are left out; none at all says so plainly (QA 2026-11-12 F-14)', async () => {
    window.history.pushState({}, '', `/assets/${asset.id}`);
    const fake = viewsApi({
      [`GET /api/v1/assets/${asset.id}`]: { body: asset, headers: { ETag: '"1"' } },
      [`GET /api/v1/assets/${asset.id}/history`]: { body: { items: [], next_cursor: null } },
      [`GET /api/v1/assets/${asset.id}/linked`]: {
        body: {
          available: true,
          kinds: [
            { kind: 'incident', still_worked: 0, total: 0 },
            { kind: 'problem', still_worked: 0, total: 0 },
          ],
        },
      },
    });
    restore = fake.restore;
    render(<App />);
    const none = await screen.findByTestId('asset-linked-none');
    expect(none.textContent).toBe('No records you can see are linked to this asset.');
    expect(screen.queryByTestId('asset-linked-incident')).toBeNull();
    expect(document.body.textContent).not.toContain('of 0');
  });
});

// REQ-AST-047: the column chooser (per view, money only with the right) and renaming a view.
describe('console: asset columns and renaming a view (REQ-AST-047)', () => {
  const headers = () => screen.getAllByRole('columnheader').map((th) => th.textContent);

  it('shows the default set until a view keeps columns; unknown and money columns drop out', () => {
    expect(shownColumns([], true).map((c) => c.key)).toEqual([...DEFAULT_COLUMNS]);
    expect(shownColumns(undefined, false).map((c) => c.key)).toEqual([...DEFAULT_COLUMNS]);
    // A column removed since, and money for someone without assets.view_financials, go.
    const kept = shownColumns(
      [
        { key: 'barcode', width: 200 },
        { key: 'gone_field', width: null },
        { key: 'purchase_price', width: null },
        { key: 'tag', width: null },
      ],
      false,
    );
    // The tag leads (pinned at the start) and the name always shows.
    expect(kept.map((c) => c.key)).toEqual(['tag', 'barcode', 'name']);
    expect(kept[1]?.width).toBe(200);
    expect(shownColumns([{ key: 'purchase_price', width: null }], true).map((c) => c.key)).toEqual([
      'tag',
      'purchase_price',
      'name',
    ]);
    expect(columnCatalogue(false).some(isMoneyColumn)).toBe(false);
    expect(columnCatalogue(true).filter(isMoneyColumn)).toEqual([...MONEY_COLUMNS]);
  });

  it('adds, moves and removes columns with buttons, kept for the view', async () => {
    window.history.pushState({}, '', '/assets');
    let version = 0;
    const fake = viewsApi({
      // The store answers with what it kept, one version on.
      'PUT /api/v1/list-settings/assets/views/all': (call: { body: unknown }) => {
        version += 1;
        return { body: { ...noSetting('all'), ...(call.body as object), version } };
      },
    });
    restore = fake.restore;
    render(<App />);
    await screen.findByTestId(`asset-row-${asset.id}`);
    expect(headers().some((h) => h.includes('Barcode or QR value'))).toBe(false);
    fireEvent.click(screen.getByTestId('assets-columns'));
    const drawer = await screen.findByTestId('assets-columns-drawer');
    // The tag stays first: no buttons, a lock that says so.
    expect(within(drawer).queryByTestId('assets-column-up-tag')).toBeNull();
    expect(within(drawer).getByRole('img', { name: 'Asset tag always comes first' })).toBeTruthy();
    // The name always shows.
    const removeName = within(drawer).getByTestId('assets-column-remove-name');
    expect(removeName.hasAttribute('disabled')).toBe(true);
    // Nothing can move in front of the tag.
    expect(within(drawer).getByTestId('assets-column-up-name').hasAttribute('disabled')).toBe(true);
    // An admin sees money columns on offer.
    expect(within(drawer).getByTestId('assets-column-add-purchase_price')).toBeTruthy();
    fireEvent.click(within(drawer).getByRole('button', { name: 'Add Barcode or QR value' }));
    await waitFor(() => {
      expect(fake.find('PUT', '/api/v1/list-settings/assets/views/all')).toHaveLength(1);
    });
    const [added] = fake.find('PUT', '/api/v1/list-settings/assets/views/all');
    const keys = (added?.body as { columns: { key: string }[] }).columns.map((c) => c.key);
    expect(keys).toEqual([...DEFAULT_COLUMNS, 'barcode']);
    // The table shows it at once (the cache is patched before the save returns).
    await waitFor(() => {
      expect(headers().some((h) => h.includes('Barcode or QR value'))).toBe(true);
    });
    fireEvent.click(
      within(drawer).getByRole('button', { name: 'Move Barcode or QR value earlier' }),
    );
    await waitFor(() => {
      expect(fake.find('PUT', '/api/v1/list-settings/assets/views/all')).toHaveLength(2);
    });
    const moved = fake.find('PUT', '/api/v1/list-settings/assets/views/all')[1];
    expect((moved?.body as { columns: { key: string }[] }).columns.at(-2)?.key).toBe('barcode');
    expect(moved?.headers.get('If-Match')).toBe('"1"');
    fireEvent.click(within(drawer).getByTestId('assets-column-remove-department'));
    await waitFor(() => {
      expect(fake.find('PUT', '/api/v1/list-settings/assets/views/all')).toHaveLength(3);
    });
    const removed = fake.find('PUT', '/api/v1/list-settings/assets/views/all')[2];
    expect(
      (removed?.body as { columns: { key: string }[] }).columns.map((c) => c.key),
    ).not.toContain('department');
    // "Default columns" keeps an empty list: the default set.
    fireEvent.click(within(drawer).getByTestId('assets-columns-reset'));
    await waitFor(() => {
      expect(fake.find('PUT', '/api/v1/list-settings/assets/views/all')).toHaveLength(4);
    });
    const reset = fake.find('PUT', '/api/v1/list-settings/assets/views/all')[3];
    expect((reset?.body as { columns: unknown[] }).columns).toEqual([]);
  });

  it('without assets.view_financials money is never offered nor shown, even if a view kept it', async () => {
    window.history.pushState({}, '', '/assets');
    const fake = consoleApi({
      me: fakeSession(
        {},
        {
          permissions: ['assets.view'].map((key) => ({
            key,
            scope: 'all' as const,
            scopes: ['all' as const],
            conditional: false,
          })),
        },
      ),
      routes: {
        'GET /api/v1/assets': { body: listPage },
        'GET /api/v1/assets/product-types': { body: types },
        'GET /api/v1/assets/states': { body: [state] },
        'GET /api/v1/assets/type-counts': { body: { view: 'all', total: 1, types: [] } },
        'GET /api/v1/list-settings/assets': { body: { list_key: 'assets', views: [] } },
        'GET /api/v1/list-settings/assets/views/all': {
          body: {
            ...noSetting('all'),
            version: 3,
            columns: [
              { key: 'tag', width: null },
              { key: 'name', width: null },
              { key: 'purchase_price', width: null },
              { key: 'location', width: null },
            ],
          },
        },
      },
    });
    restore = fake.restore;
    render(<App />);
    await screen.findByTestId(`asset-row-${asset.id}`);
    await waitFor(() => {
      expect(headers().some((h) => h.includes('Location'))).toBe(true);
    });
    expect(headers().some((h) => h.includes('Purchase price'))).toBe(false);
    expect(headers().some((h) => h.includes('Department'))).toBe(false);
    fireEvent.click(screen.getByTestId('assets-columns'));
    const drawer = await screen.findByTestId('assets-columns-drawer');
    for (const key of MONEY_COLUMNS) {
      expect(within(drawer).queryByTestId(`assets-column-add-${key}`)).toBeNull();
      expect(within(drawer).queryByTestId(`assets-column-${key}`)).toBeNull();
    }
  });

  it("opening a saved view shows its columns; saving a view keeps the list's columns", async () => {
    const chosen = { ...savedView, columns: [{ key: 'tag' }, { key: 'name' }, { key: 'gl_code' }] };
    window.history.pushState({}, '', `/assets?view=${savedView.view_key}`);
    const fake = viewsApi({
      'GET /api/v1/list-settings/assets': { body: { list_key: 'assets', views: [chosen] } },
      [`GET /api/v1/list-settings/assets/views/${encodeURIComponent(savedView.view_key)}`]: {
        body: chosen,
      },
      'POST /api/v1/list-settings/assets/saved-views': {
        status: 201,
        body: { ...chosen, view_key: 'custom:01900000-0000-7000-8000-0000000b0003' },
      },
    });
    restore = fake.restore;
    render(<App />);
    await screen.findByTestId(`asset-row-${asset.id}`);
    await waitFor(() => {
      expect(headers().some((h) => h.includes('GL code'))).toBe(true);
    });
    expect(headers().some((h) => h.includes('Product'))).toBe(false);
    fireEvent.click(screen.getByTestId('assets-views-open'));
    const drawer = await screen.findByTestId('assets-views-drawer');
    fireEvent.change(within(drawer).getByTestId('assets-view-name'), {
      target: { value: 'GL view' },
    });
    fireEvent.click(within(drawer).getByTestId('assets-view-save'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/list-settings/assets/saved-views')).toHaveLength(1);
    });
    const [made] = fake.find('POST', '/api/v1/list-settings/assets/saved-views');
    const columns = (made?.body as { columns: { key: string }[] }).columns.map((c) => c.key);
    expect(columns).toEqual(['tag', 'name', 'gl_code']);
  });

  it("a search narrows a saved view: saving keeps the view's own filter too", async () => {
    window.history.pushState({}, '', `/assets?view=${savedView.view_key}`);
    const fake = viewsApi({
      'GET /api/v1/list-settings/assets': { body: { list_key: 'assets', views: [savedView] } },
      [`GET /api/v1/list-settings/assets/views/${encodeURIComponent(savedView.view_key)}`]: {
        body: savedView,
      },
      'POST /api/v1/list-settings/assets/saved-views': {
        status: 201,
        body: { ...savedView, view_key: 'custom:01900000-0000-7000-8000-0000000b0004' },
      },
    });
    restore = fake.restore;
    render(<App />);
    await screen.findByTestId(`asset-row-${asset.id}`);
    fireEvent.change(screen.getByTestId('assets-search'), {
      target: { value: 'Dell' },
    });
    // The search applies once its debounce settles and the list asks for it.
    await waitFor(() => {
      expect(
        fake
          .find('GET', '/api/v1/assets')
          .some((call) => [...call.url.searchParams.values()].includes('Dell')),
      ).toBe(true);
    });
    fireEvent.click(screen.getByTestId('assets-views-open'));
    const drawer = await screen.findByTestId('assets-views-drawer');
    fireEvent.change(within(drawer).getByTestId('assets-view-name'), {
      target: { value: 'Finance Dell' },
    });
    fireEvent.click(within(drawer).getByTestId('assets-view-save'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/list-settings/assets/saved-views')).toHaveLength(1);
    });
    const [made] = fake.find('POST', '/api/v1/list-settings/assets/saved-views');
    expect((made?.body as { filter: unknown }).filter).toEqual({
      and: [
        savedView.filter,
        {
          or: ['name', 'tag', 'serial_number'].map((field) => ({
            field,
            op: 'contains',
            value: 'Dell',
          })),
        },
      ],
    });
  });

  it('renames a saved view with If-Match; a change from another window first says so', async () => {
    window.history.pushState({}, '', '/assets');
    const path = `/api/v1/list-settings/assets/saved-views/${savedView.saved_view_id}`;
    let calls = 0;
    const fake = viewsApi({
      [`PATCH ${path}`]: () => {
        calls += 1;
        return calls === 1
          ? { status: 409, body: problem(409, 'version_conflict') }
          : { body: { ...savedView, name: 'Finance kit', version: 4 } };
      },
    });
    restore = fake.restore;
    render(<App />);
    fireEvent.click(await screen.findByTestId('assets-views-open'));
    const drawer = await screen.findByTestId('assets-views-drawer');
    fireEvent.click(
      await within(drawer).findByRole('button', { name: 'Rename the view Finance laptops' }),
    );
    const input = within(drawer).getByLabelText('New name for Finance laptops');
    fireEvent.change(input, { target: { value: 'Finance kit' } });
    fireEvent.click(within(drawer).getByTestId('assets-view-rename-save'));
    await waitFor(() => {
      expect(fake.find('PATCH', path)).toHaveLength(1);
    });
    const [first] = fake.find('PATCH', path);
    expect(first?.headers.get('If-Match')).toBe('"2"');
    expect(first?.body).toEqual({ name: 'Finance kit' });
    expect(
      await within(drawer).findByText(
        'This view changed in another window. Save again to rename it as it is now.',
      ),
    ).toBeTruthy();
    // The name typed is kept; saving again goes through.
    fireEvent.click(within(drawer).getByTestId('assets-view-rename-save'));
    await waitFor(() => {
      expect(fake.find('PATCH', path)).toHaveLength(2);
    });
    await waitFor(() => {
      expect(within(drawer).queryByTestId('assets-view-rename-name')).toBeNull();
    });
  });
});
