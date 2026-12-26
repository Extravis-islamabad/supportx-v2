import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { afterEach, describe, expect, it } from 'vitest';

import type { ImportSource } from '@supportx/api-client';
import { fakePermissions, fakeSession } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';

import { App } from '../../../App';
import { consoleApi } from '../../../test/api';

// WP-065 I1 (ADR-059): Admin › Import sources. A source's credential goes in and never comes
// out; its runs act as its own identity; a viewer reads, never changes.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

const PAGE = '/admin/import-sources';
const SOURCES = '/api/v1/discovery/sources';
const ID = '01900000-0000-7000-8000-00000000a001';
const IDENTITY = '01900000-0000-7000-8000-00000000a002';
const SECRET = 'epm-token-never-shown';

const grant = (key: string) => ({
  key,
  scope: 'all' as const,
  scopes: ['all' as const],
  conditional: false,
});
const MANAGER = fakeSession(
  { roles: ['tenant_admin'] },
  {
    permissions: [
      ...fakePermissions('tenant_admin'),
      grant('discovery.view'),
      grant('discovery.manage'),
    ],
  },
);
const VIEWER = fakeSession(
  { roles: ['technician'] },
  { permissions: [...fakePermissions('technician'), grant('discovery.view')] },
);

function source(over: Partial<ImportSource> = {}): ImportSource {
  return {
    id: ID,
    name: 'Bank EPM',
    connector: 'rest',
    target: 'assets.asset',
    mode: 'add_update',
    match_key: 'serial_number',
    mapping: ['serial_number', 'name'],
    scope: {},
    settings: {},
    schedule_minutes: 60,
    enabled: true,
    next_run_at: '2027-01-04T10:00:00Z',
    service_identity_id: IDENTITY,
    has_credential: false,
    version: 3,
    created_at: '2026-12-22T09:00:00Z',
    updated_at: '2026-12-22T09:00:00Z',
    ...over,
  };
}

function api(me = MANAGER, row = source(), extra: Record<string, unknown> = {}) {
  const fake = consoleApi({
    me,
    routes: {
      [`GET ${SOURCES}`]: { body: [row] },
      'GET /api/v1/imports/targets': {
        body: [
          {
            code: 'assets.asset',
            fields: [
              {
                key: 'serial_number',
                label_key: 'asset_import_column.serial_number',
                required: false,
                match_key: true,
              },
              {
                key: 'name',
                label_key: 'asset_import_column.name',
                required: false,
                match_key: false,
              },
            ],
          },
        ],
      },
      [`GET ${SOURCES}/${ID}/credential`]: {
        status: 404,
        body: { code: 'import_source_no_credential' },
      },
      [`PUT ${SOURCES}/${ID}`]: { body: { ...row, version: row.version + 1 } },
      [`PUT ${SOURCES}/${ID}/credential`]: {
        body: source({ ...row, has_credential: true, version: 4 }),
      },
      [`GET ${SOURCES}/${ID}/run-as`]: {
        body: { made: true, name: 'Import: Bank EPM', active: true, roles: [], offered: [] },
      },
      [`GET ${SOURCES}/${ID}/runs`]: {
        body: {
          items: [
            {
              id: '01900000-0000-7000-8000-00000000a003',
              status: 'failed',
              dry_run: false,
              total: null,
              processed: 0,
              created: 0,
              updated: 0,
              unchanged: 0,
              skipped: 0,
              failed: 0,
              needs_review: 0,
              failure: 'import_connector_unavailable',
              created_at: '2026-12-22T09:05:00Z',
              started_at: '2026-12-22T09:05:01Z',
              finished_at: '2026-12-22T09:05:01Z',
            },
          ],
          before: null,
        },
      },
      [`POST ${SOURCES}/${ID}/runs`]: {
        status: 202,
        body: {
          id: '01900000-0000-7000-8000-00000000a004',
          status: 'queued',
          dry_run: true,
          total: null,
          processed: 0,
          created: 0,
          updated: 0,
          unchanged: 0,
          skipped: 0,
          failed: 0,
          needs_review: 0,
          failure: null,
          created_at: '2026-12-22T09:10:00Z',
          started_at: null,
          finished_at: null,
        },
      },
      ...(extra as Record<string, never>), // a test's own answers win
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

describe('console: import sources', () => {
  it('lists sources by name, connection, target and schedule, never a raw code', async () => {
    setDefaultClientFactory(inertClientFactory);
    api();
    window.history.pushState({}, '', PAGE);
    render(<Shown />);
    const link = await screen.findByTestId(`import-source-${ID}`);
    const table = link.closest('table');
    if (table === null) throw new Error('no table');
    expect(table.textContent).toContain('Bank EPM');
    expect(table.textContent).toContain('REST API');
    expect(table.textContent).toContain('Assets');
    expect(table.textContent).toContain('Every hour');
    expect(table.textContent).toContain('Not set');
    expect(table.textContent).not.toContain('assets.asset');
  });

  it('sets the credential write-only and runs the source as its identity', async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = api();
    window.history.pushState({}, '', PAGE);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId(`import-source-${ID}`));
    const drawer = await screen.findByTestId('import-source-drawer');
    // The run history names a failure by its label, never its code.
    const runs = await within(drawer).findByTestId('import-source-runs');
    await waitFor(() => {
      expect(runs.textContent).toContain("This source's connection can't read yet.");
    });
    expect(runs.textContent).not.toContain('import_connector_unavailable');
    expect(drawer.textContent).toContain('Runs act as this identity');
    fireEvent.change(within(drawer).getByTestId('import-source-credential-value'), {
      target: { value: SECRET },
    });
    fireEvent.click(within(drawer).getByTestId('import-source-credential-save'));
    await waitFor(() => {
      const sent = fake.find('PUT', `${SOURCES}/${ID}/credential`)[0];
      expect(sent?.body).toEqual({ secret_type: 'api_token', value: SECRET });
      expect(sent?.headers.get('If-Match')).toBe('"3"');
    });
    await waitFor(() => {
      expect(
        within(drawer).getByTestId<HTMLInputElement>('import-source-credential-value').value,
      ).toBe(''); // cleared once stored: the value leaves the screen
    });
    fireEvent.click(within(drawer).getByRole('checkbox'));
    fireEvent.click(within(drawer).getByTestId('import-source-run'));
    await waitFor(() => {
      const asked = fake.find('POST', `${SOURCES}/${ID}/runs`)[0];
      expect(asked?.url.searchParams.get('dry_run')).toBe('true');
    });
  });

  it('a scheduled file asks only its address, type, header row and encoding (WP-065 I2)', async () => {
    setDefaultClientFactory(inertClientFactory);
    const drop = {
      url: 'https://epm.example.com/export/assets.csv',
      format: 'csv',
      header_row: 1,
      encoding: 'utf-8',
    };
    const fake = api(MANAGER, source({ connector: 'file_drop', settings: drop }));
    window.history.pushState({}, '', PAGE);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId(`import-source-${ID}`));
    fireEvent.click(await screen.findByTestId('import-source-edit'));
    const fields = await screen.findByTestId('import-source-file-drop');
    // The shared reader takes the first sheet and finds a CSV's separator: neither is asked.
    expect(fields.textContent).toContain('The first sheet of an Excel file is read');
    expect(within(fields).queryByText(/sheet name|delimiter/i)).toBeNull();
    expect(fields.textContent).toContain('forgets the saved credential');
    const url = within(fields).getByTestId<HTMLInputElement>('import-source-url');
    expect(url.value).toBe(drop.url);
    expect(url.getAttribute('dir')).toBe('ltr');
    fireEvent.change(url, { target: { value: ' https://epm.example.com/export/all.csv ' } });
    fireEvent.change(within(fields).getByTestId('import-source-header-row'), {
      target: { value: '3' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      const sent = fake.find('PUT', `${SOURCES}/${ID}`)[0];
      expect(sent?.body).toMatchObject({
        connector: 'file_drop',
        settings: { ...drop, url: 'https://epm.example.com/export/all.csv', header_row: 3 },
      });
      expect(sent?.headers.get('If-Match')).toBe('"3"');
    });
  });

  it('a REST source asks its address, sign-in and paths, and sends only its own keys (WP-065 I3)', async () => {
    setDefaultClientFactory(inertClientFactory);
    const rest = {
      url: 'https://graph.example.test/v1.0/deviceManagement/managedDevices?$top=100',
      auth: 'oauth_client_credentials',
      token_url: 'https://login.example.test/t/oauth2/v2.0/token',
      client_id: 'client-for-tests',
      scope: 'https://graph.example.test/.default',
      items_path: ['value'],
      paging: 'next_link',
      next_link_path: ['@odata.nextLink'],
    };
    const fake = api(MANAGER, source({ connector: 'rest', settings: rest }));
    window.history.pushState({}, '', PAGE);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId(`import-source-${ID}`));
    fireEvent.click(await screen.findByTestId('import-source-edit'));
    const fields = await screen.findByTestId('import-source-rest');
    expect(screen.queryByTestId('import-source-file-drop')).toBeNull();
    expect(fields.textContent).toContain('$select, $filter, $top, $orderby and $count');
    expect(fields.textContent).toContain('never shown again');
    // No secret field here: the client secret goes in through the credential, write-only.
    expect(within(fields).queryByText(/client secret$/i)).toBeNull();
    const url = within(fields).getByTestId<HTMLInputElement>('import-source-url');
    expect(url.value).toBe(rest.url);
    expect(url.getAttribute('dir')).toBe('ltr');
    expect(within(fields).getByTestId<HTMLInputElement>('import-source-items-path').value).toBe(
      'value',
    );
    expect(within(fields).queryByTestId('import-source-api-key-header')).toBeNull();
    fireEvent.change(within(fields).getByTestId('import-source-client-id'), {
      target: { value: ' another-client ' },
    });
    fireEvent.change(within(fields).getByTestId('import-source-items-path'), {
      target: { value: 'data / items' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      const sent = fake.find('PUT', `${SOURCES}/${ID}`)[0];
      expect((sent?.body as { settings?: unknown } | undefined)?.settings).toEqual({
        ...rest,
        client_id: 'another-client',
        items_path: ['data', 'items'],
      });
    });
  });

  it('an API-key REST source on one page sends no OAuth keys and no next-page path', async () => {
    setDefaultClientFactory(inertClientFactory);
    const rest = {
      url: 'https://epm.example.test/api/devices',
      auth: 'api_key',
      api_key_header: 'x_api_key',
      items_path: ['devices'],
      paging: 'none',
    };
    const fake = api(MANAGER, source({ connector: 'rest', settings: rest }));
    window.history.pushState({}, '', PAGE);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId(`import-source-${ID}`));
    fireEvent.click(await screen.findByTestId('import-source-edit'));
    const fields = await screen.findByTestId('import-source-rest');
    expect(within(fields).queryByTestId('import-source-token-url')).toBeNull();
    expect(within(fields).queryByTestId('import-source-next-link-path')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      const sent = fake.find('PUT', `${SOURCES}/${ID}`)[0];
      expect((sent?.body as { settings?: unknown } | undefined)?.settings).toEqual(rest);
    });
  });

  it('a folder source picks a folder by name, never a path, and holds no credential (D-248)', async () => {
    setDefaultClientFactory(inertClientFactory);
    const settings = { folder: 'EPM exports', format: 'csv', header_row: 1, encoding: 'utf-8' };
    const queued = {
      id: '01900000-0000-7000-8000-00000000a005',
      status: 'queued',
      dry_run: false,
      total: null,
      processed: 0,
      created: 0,
      updated: 0,
      unchanged: 0,
      skipped: 0,
      failed: 0,
      needs_review: 0,
      failure: null,
      created_at: '2026-12-26T09:10:00Z',
      started_at: null,
      finished_at: null,
    };
    const fake = api(MANAGER, source({ connector: 'folder', settings }), {
      [`GET ${SOURCES}/pickup-folders`]: { body: { names: ['EPM exports', 'HR exports'] } },
      [`GET ${SOURCES}/${ID}/runs`]: { body: { items: [queued], before: null } },
      [`GET ${SOURCES}/${ID}/pickup-files`]: {
        body: [
          {
            id: '01900000-0000-7000-8000-00000000a006',
            name: 'assets-2026-12-26.csv',
            size: 120,
            sha256: 'a'.repeat(64),
            outcome: 'duplicate',
            code: null,
            run_id: null,
            duplicate_of: '01900000-0000-7000-8000-00000000a007',
            archived_at: null,
            created_at: '2026-12-26T09:00:00Z',
            version: 1,
          },
        ],
      },
    });
    window.history.pushState({}, '', PAGE);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId(`import-source-${ID}`));
    const drawer = await screen.findByTestId('import-source-drawer');
    // A queued folder run says what it waits for (the worker looks within 30 s).
    const runs = await within(drawer).findByTestId('import-source-runs');
    await waitFor(() => {
      expect(runs.textContent).toContain('Waiting for the folder check');
    });
    const files = await within(drawer).findByTestId('import-source-pickup-files');
    await waitFor(() => {
      expect(files.textContent).toContain('assets-2026-12-26.csv');
    });
    expect(files.textContent).toContain('Already imported');
    expect(files.textContent).not.toContain('duplicate');
    expect(within(drawer).queryByTestId('import-source-credential')).toBeNull();

    fireEvent.click(within(drawer).getByTestId('import-source-edit'));
    const fields = await screen.findByTestId('import-source-file-drop');
    expect(within(fields).queryByTestId('import-source-url')).toBeNull(); // no address, no path
    await screen.findByTestId('import-source-folder');
    fireEvent.change(within(fields).getByTestId('import-source-header-row'), {
      target: { value: '2' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      const sent = fake.find('PUT', `${SOURCES}/${ID}`)[0];
      expect((sent?.body as { settings?: unknown } | undefined)?.settings).toEqual({
        ...settings,
        header_row: 2,
      });
    });
  });

  it('with no folders set up, a folder source says to ask the administrator (D-248)', async () => {
    setDefaultClientFactory(inertClientFactory);
    api(MANAGER, source({ connector: 'folder', settings: { format: 'csv' } }), {
      [`GET ${SOURCES}/pickup-folders`]: { body: { names: [] } },
      [`GET ${SOURCES}/${ID}/pickup-files`]: { body: [] },
    });
    window.history.pushState({}, '', PAGE);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId(`import-source-${ID}`));
    fireEvent.click(await screen.findByTestId('import-source-edit'));
    const none = await screen.findByTestId('import-source-no-folders');
    expect(none.textContent).toContain('Ask your administrator');
    expect(screen.queryByTestId('import-source-folder')).toBeNull();
  });

  it('a failed read says why: never an empty picker or "no files yet" (D-248)', async () => {
    setDefaultClientFactory(inertClientFactory);
    api(MANAGER, source({ connector: 'folder', settings: { format: 'csv' } }), {
      [`GET ${SOURCES}/pickup-folders`]: {
        status: 503,
        // As the server sends it (RFC 9457): the code and its label key.
        body: {
          code: 'import_pickup_unavailable',
          message_key: 'errors.import_pickup_unavailable',
          params: {},
        },
      },
      [`GET ${SOURCES}/${ID}/pickup-files`]: { status: 500, body: { code: 'internal_error' } },
    });
    window.history.pushState({}, '', PAGE);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId(`import-source-${ID}`));
    const drawer = await screen.findByTestId('import-source-drawer');
    await within(drawer).findByTestId('import-source-pickup-files-error');
    expect(within(drawer).queryByText('No files picked up yet')).toBeNull();
    fireEvent.click(within(drawer).getByTestId('import-source-edit'));
    const error = await screen.findByTestId('import-source-folders-error');
    expect(error.textContent).toContain("Folder pickup isn't set up on this installation.");
    expect(screen.queryByTestId('import-source-folder')).toBeNull();
  });

  it('a viewer reads sources and their runs, and changes nothing', async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = api(VIEWER);
    window.history.pushState({}, '', PAGE);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId(`import-source-${ID}`));
    const drawer = await screen.findByTestId('import-source-drawer');
    await within(drawer).findByTestId('import-source-runs');
    expect(screen.queryByTestId('import-source-add')).toBeNull();
    expect(within(drawer).queryByTestId('import-source-edit')).toBeNull();
    expect(within(drawer).queryByTestId('import-source-run')).toBeNull();
    expect(within(drawer).queryByTestId('import-source-credential')).toBeNull();
    expect(fake.find('GET', `${SOURCES}/${ID}/run-as`)).toHaveLength(0);
  });
});
