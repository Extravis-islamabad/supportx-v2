import { MutationObserver } from '@tanstack/react-query';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { MonitoringConnection, ProblemPolicy } from '@supportx/api-client';
import { fakePermissions, fakeSession } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from '../../../App';
import { consoleApi } from '../../../test/api';

type FakeRoute = NonNullable<Parameters<typeof consoleApi>[0]>['routes'] extends
  Record<string, infer R> | undefined
  ? R
  : never;

// WP-053 S7a, D-194: Admin › Integrations › Monitoring, MonetX problems into incidents (basic
// scope): the webhook address (not a secret), a new secret shown once, the two maps, the
// template, the service account (its missing rights named by label), the recovery option.
let restore: () => void = () => undefined;
function api(...args: Parameters<typeof consoleApi>) {
  const fake = consoleApi(...args);
  restore = fake.restore;
  return fake;
}

const PAGE = '/admin/integrations/monitoring';
const CONNECTIONS = '/api/v1/monitoring/connections';
const ID = 'conn-1';
const POLICY = `${CONNECTIONS}/${ID}/policy`;
const SECRET = `${CONNECTIONS}/${ID}/webhook-secret`;
const UNMAPPED = `${CONNECTIONS}/${ID}/unmapped-groups`;
const SITE_A = 'site-a';
const SITES = [
  { id: SITE_A, name: 'Karachi DC', disabled: false, member_count: 0, version: 1 },
  { id: 'site-b', name: 'Lahore DC', disabled: false, member_count: 0, version: 1 },
];
const URL = `https://desk.example.com/api/v1/monitoring/webhooks/tenant-1/${ID}`;
const MANAGER = fakeSession(
  { display_name: 'Amal Admin', roles: ['tenant_admin', 'technician'] },
  {
    permissions: [
      ...fakePermissions('tenant_admin'),
      { key: 'monitoring.manage', scope: 'all', scopes: ['all'], conditional: false },
    ],
  },
);

function connection(over: Partial<MonitoringConnection> = {}): MonitoringConnection {
  return {
    id: ID,
    name: 'MonetX HQ',
    base_url: 'https://monetx.example.com',
    enabled: true,
    has_secret: true,
    has_webhook_secret: false,
    last_error_code: null,
    last_run_at: null,
    site_map: {},
    device_kinds: {},
    link_kinds: {},
    built_in_device_kinds: { router: 'network_device', server: 'server' },
    problem_url_template: null,
    device_url_template: null,
    version: 4,
    webhook_url: URL,
    ...over,
  };
}

function policy(over: Partial<ProblemPolicy> = {}): ProblemPolicy {
  return {
    id: 'pol-1',
    connection_id: ID,
    name: 'MonetX HQ',
    enabled: false,
    service_account_id: null,
    default_requester_id: null,
    default_site_id: null,
    rules: {
      priorities: { critical: 'p1', major: 'p2', minor: 'p3', warning: 'p4' },
      group_map: {},
      fallback_group_id: null,
      template_id: null,
      resolve_on_recovery: true,
    },
    version: 2,
    ...over,
  };
}

function routes(extra: Record<string, FakeRoute> = {}): Record<string, FakeRoute> {
  return {
    [`GET ${CONNECTIONS}`]: { body: [connection()] },
    [`GET ${POLICY}`]: { body: null },
    'GET /api/v1/incidents/templates': { body: [] },
    'GET /api/v1/service-accounts': { body: [] },
    'GET /api/v1/organization/sites': { body: SITES },
    [`GET ${UNMAPPED}`]: { body: [] },
    'GET /api/v1/cmdb/ci-types': {
      body: {
        items: [
          { id: 't1', api_name: 'server', built_in: true, names: {} },
          { id: 't2', api_name: 'network_device', built_in: true, names: {} },
          { id: 't3', api_name: 'hardware', built_in: true, names: {} },
        ],
      },
    },
    'GET /api/v1/cmdb/relationship-types': {
      body: {
        items: [
          { id: 'r1', code: 'connected_to', names_forward: {}, names_inverse: {} },
          { id: 'r3', code: 'network_link', names_forward: {}, names_inverse: {} },
          { id: 'r2', code: 'depends_on', names_forward: {}, names_inverse: {} },
        ],
      },
    },
    ...extra,
  };
}

describe('Admin › Integrations › Monitoring', () => {
  afterEach(() => {
    restore();
    setDefaultClientFactory(inertClientFactory);
  });

  it('shows the webhook address as not secret, and recovery resolving by default', async () => {
    window.history.pushState({}, '', PAGE);
    api({ me: MANAGER, routes: routes() });
    render(<App />);
    const address = await screen.findByTestId('monitoring-webhook-url');
    expect(address.textContent).toContain(URL);
    expect(screen.getByText(/It isn't a secret/)).toBeTruthy();
    expect(screen.getByTestId('monitoring-secret-state').textContent).toContain(
      'No signing secret yet',
    );
    const resolve = await screen.findByTestId('monitoring-resolve');
    expect(resolve.getAttribute('aria-checked')).toBe('true'); // D-194: on by default
    // Every severity has a priority, by its label, never a code.
    expect(
      within(screen.getByTestId('monitoring-priority-critical')).getByText('P1 – Critical'),
    ).toBeTruthy();
  });

  it('shows a new secret once, with when the previous one stops', async () => {
    window.history.pushState({}, '', PAGE);
    const fake = api({
      me: MANAGER,
      routes: routes({
        [`POST ${SECRET}`]: {
          body: { secret: 'whsec-new-value', previous_valid_until: '2026-12-02T10:00:00Z' },
        },
      }),
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('monitoring-new-secret'));
    expect((await screen.findByTestId('monitoring-secret-value')).textContent).toContain(
      'whsec-new-value',
    );
    expect(screen.getByText(/shown only this once/)).toBeTruthy();
    expect(screen.getByText(/The previous secret keeps working until/)).toBeTruthy();
    expect(fake.find('POST', SECRET)[0]?.headers.get('if-match')).toBe('"4"');
  });

  it('drops the secret from the mutation state when the dialog closes', async () => {
    window.history.pushState({}, '', PAGE);
    const reset = vi.spyOn(MutationObserver.prototype, 'reset');
    api({
      me: MANAGER,
      routes: routes({
        [`POST ${SECRET}`]: { body: { secret: 'whsec-gone-after', previous_valid_until: null } },
      }),
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('monitoring-new-secret'));
    await screen.findByTestId('monitoring-secret-value');
    const before = reset.mock.calls.length;
    fireEvent.click(screen.getByText("I've copied it"));
    // The dialog's leave animation keeps its last render in jsdom; what matters is that the
    // mutation, which held the secret, is reset.
    await waitFor(() => {
      expect(reset.mock.calls.length).toBeGreaterThan(before);
    });
    reset.mockRestore();
  });

  it('saves the two maps and the recovery option, and names missing rights by label', async () => {
    window.history.pushState({}, '', PAGE);
    const fake = api({
      me: MANAGER,
      routes: routes({
        [`POST ${POLICY}`]: {
          status: 422,
          body: {
            type: 'about:blank',
            title: 'Unprocessable',
            status: 422,
            code: 'validation_failed',
            message_key: 'errors.validation_failed',
            errors: [
              {
                field: 'body.service_account_id',
                code: 'monitoring_service_account_rights',
                message_key: 'errors.field.monitoring_service_account_rights',
                params: { rights: 'incidents.create,incidents.change_priority' },
              },
            ],
          },
        },
      }),
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('monitoring-add-group'));
    fireEvent.change(screen.getByTestId('monitoring-host-group'), { target: { value: 'dc-1' } });
    fireEvent.click(screen.getByTestId('monitoring-resolve')); // off: note only
    fireEvent.click(screen.getByTestId('monitoring-enabled'));
    fireEvent.click(screen.getByTestId('monitoring-save'));
    await waitFor(() => {
      expect(fake.find('POST', POLICY)).toHaveLength(1);
    });
    const sent = fake.find('POST', POLICY)[0];
    expect(sent?.headers.get('idempotency-key')).toBeTruthy();
    expect(sent?.body).toMatchObject({
      name: 'MonetX HQ',
      enabled: true,
      rules: {
        priorities: { critical: 'p1', major: 'p2', minor: 'p3', warning: 'p4' },
        group_map: {}, // a host group with no support group chosen is not sent
        resolve_on_recovery: false,
      },
    });
    const refused = await screen.findByTestId('monitoring-policy-errors');
    expect(refused.textContent).toContain('Change priority by hand');
    expect(refused.textContent).not.toContain('incidents.change_priority');
  });

  it('changes an existing policy with If-Match and refetches when another admin changes it', async () => {
    window.history.pushState({}, '', PAGE);
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    const fake = api({
      me: MANAGER,
      routes: routes({
        [`GET ${POLICY}`]: { body: policy() },
        [`PUT ${POLICY}`]: { body: policy({ version: 3 }) },
      }),
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('monitoring-save'));
    await waitFor(() => {
      expect(fake.find('PUT', POLICY)).toHaveLength(1);
    });
    expect(fake.find('PUT', POLICY)[0]?.headers.get('if-match')).toBe('"2"');
    const before = fake.find('GET', POLICY).length;
    act(() => {
      realtime.publish(':broadcast', { type: 'monitoring.connections_changed', ids: [] });
    });
    await waitFor(() => {
      expect(fake.find('GET', POLICY).length).toBeGreaterThan(before);
    });
  });

  it('says so to someone without the Monitoring right', async () => {
    window.history.pushState({}, '', PAGE);
    api({
      me: fakeSession({ roles: ['tenant_admin', 'technician'] }),
      routes: routes(),
    });
    render(<App />);
    expect(await screen.findByText(/You need the Monitoring right/)).toBeTruthy();
  });

  it('reads right to left in Arabic', async () => {
    window.history.pushState({}, '', PAGE);
    api({
      me: fakeSession(
        { roles: ['tenant_admin', 'technician'], locale: 'ar' },
        { permissions: MANAGER.permissions },
      ),
      routes: routes(),
    });
    render(<App />);
    await screen.findByTestId('monitoring-page');
    await waitFor(() => {
      expect(document.documentElement.getAttribute('dir')).toBe('rtl');
    });
    expect(screen.getByText('عنوان الـ Webhook')).toBeTruthy();
    // The address stays left to right inside the right-to-left page.
    expect(
      screen.getByTestId('monitoring-webhook-url').querySelector('bdi')?.getAttribute('dir'),
    ).toBe('ltr');
  });

  describe('the connection form', () => {
    const ONE = `${CONNECTIONS}/${ID}`;

    it('adds a connection with its token, once (Idempotency-Key)', async () => {
      window.history.pushState({}, '', PAGE);
      const fake = api({
        me: MANAGER,
        routes: routes({
          [`GET ${CONNECTIONS}`]: { body: [] },
          [`POST ${CONNECTIONS}`]: { status: 201, body: connection() },
        }),
      });
      render(<App />);
      fireEvent.click(await screen.findByTestId('monitoring-connection-add'));
      fireEvent.change(screen.getByTestId('monitoring-connection-name'), {
        target: { value: 'MonetX HQ' },
      });
      fireEvent.change(screen.getByTestId('monitoring-connection-url'), {
        target: { value: 'https://monetx.example.com' },
      });
      fireEvent.change(screen.getByTestId('monitoring-connection-token'), {
        target: { value: 'tok-typed-once' },
      });
      fireEvent.click(screen.getByTestId('monitoring-connection-save'));
      await waitFor(() => {
        expect(fake.find('POST', CONNECTIONS)).toHaveLength(1);
      });
      const sent = fake.find('POST', CONNECTIONS)[0];
      expect(sent?.headers.get('idempotency-key')).toBeTruthy();
      expect(sent?.body).toMatchObject({
        name: 'MonetX HQ',
        base_url: 'https://monetx.example.com',
        token: 'tok-typed-once',
        enabled: true,
      });
    });

    it('warns about plain http in the text colour, never warning yellow (lane C, #955)', async () => {
      window.history.pushState({}, '', PAGE);
      api({ me: MANAGER, routes: routes({ [`GET ${CONNECTIONS}`]: { body: [] } }) });
      render(<App />);
      fireEvent.click(await screen.findByTestId('monitoring-connection-add'));
      fireEvent.change(screen.getByTestId('monitoring-connection-url'), {
        target: { value: 'http://localhost:8099' },
      });
      const warning = await screen.findByTestId('monitoring-connection-http-warning');
      expect(warning.className).not.toMatch(/warning/); // no Ant Design warning colour
      expect(warning.closest('.ant-form-item-has-warning')).toBeNull();
    });

    it('shows the outcome of a run only once it is done (lane C, #955)', async () => {
      window.history.pushState({}, '', PAGE);
      const run = {
        id: 'run-1',
        started_at: '2026-12-15T09:00:00Z',
        finished_at: null,
        counts: {},
        error_code: null,
      };
      api({
        me: MANAGER,
        routes: routes({
          [`GET ${CONNECTIONS}/${ID}/runs`]: {
            body: [
              { ...run, state: 'running' },
              { ...run, id: 'run-0', state: 'done', finished_at: '2026-12-15T08:01:00Z' },
            ],
          },
        }),
      });
      render(<App />);
      const runs = await screen.findByTestId('monitoring-runs');
      await waitFor(() => {
        expect(within(runs).getByText('Running')).toBeTruthy();
      });
      expect(within(runs).getAllByText('Nothing changed')).toHaveLength(1); // the done one only
    });

    it('refuses an address that is not a web address before sending anything', async () => {
      window.history.pushState({}, '', PAGE);
      const fake = api({ me: MANAGER, routes: routes({ [`GET ${CONNECTIONS}`]: { body: [] } }) });
      render(<App />);
      fireEvent.click(await screen.findByTestId('monitoring-connection-add'));
      fireEvent.change(screen.getByTestId('monitoring-connection-name'), {
        target: { value: 'MonetX' },
      });
      fireEvent.change(screen.getByTestId('monitoring-connection-url'), {
        target: { value: 'ftp://user:pw@monetx' },
      });
      expect(screen.getByText(/without a user name or password/)).toBeTruthy();
      fireEvent.click(screen.getByTestId('monitoring-connection-save'));
      expect(await screen.findByTestId('monitoring-connection-errors')).toBeTruthy();
      expect(fake.find('POST', CONNECTIONS)).toHaveLength(0);
    });

    it('never shows the token or sends it back: an edit leaves it out unless replaced', async () => {
      window.history.pushState({}, '', PAGE);
      const fake = api({
        me: MANAGER,
        routes: routes({
          [`GET ${CONNECTIONS}`]: { body: [connection({ has_secret: true })] },
          [`PUT ${ONE}`]: { body: connection({ version: 5 }) },
        }),
      });
      render(<App />);
      fireEvent.click(await screen.findByTestId('monitoring-connection-edit'));
      // Only "set": no token field, nothing pre-filled, no password input at all.
      expect(screen.getByTestId('monitoring-connection-token-state').textContent).toBe(
        'API token: set',
      );
      expect(screen.queryByTestId('monitoring-connection-token')).toBeNull();
      expect(document.querySelector('input[type="password"]')).toBeNull();
      fireEvent.click(screen.getByTestId('monitoring-connection-enabled'));
      fireEvent.click(screen.getByTestId('monitoring-connection-save'));
      await waitFor(() => {
        expect(fake.find('PUT', ONE)).toHaveLength(1);
      });
      const kept = fake.find('PUT', ONE)[0];
      expect(kept?.headers.get('if-match')).toBe('"4"');
      expect(kept?.body).toMatchObject({ enabled: false, base_url: 'https://monetx.example.com' });
      expect(kept?.body).not.toHaveProperty('token');

      // Replace opens an empty field; left empty, still nothing is sent.
      fireEvent.click(await screen.findByTestId('monitoring-connection-edit'));
      fireEvent.click(screen.getByTestId('monitoring-connection-replace-token'));
      const field = screen.getByTestId('monitoring-connection-token');
      expect((field as HTMLInputElement).value).toBe('');
      fireEvent.click(screen.getByTestId('monitoring-connection-save'));
      await waitFor(() => {
        expect(fake.find('PUT', ONE)).toHaveLength(2);
      });
      expect(fake.find('PUT', ONE)[1]?.body).not.toHaveProperty('token');

      // A typed one is sent, and only then.
      fireEvent.click(await screen.findByTestId('monitoring-connection-edit'));
      fireEvent.click(screen.getByTestId('monitoring-connection-replace-token'));
      fireEvent.change(screen.getByTestId('monitoring-connection-token'), {
        target: { value: 'tok-new' },
      });
      fireEvent.click(screen.getByTestId('monitoring-connection-save'));
      await waitFor(() => {
        expect(fake.find('PUT', ONE)).toHaveLength(3);
      });
      expect(fake.find('PUT', ONE)[2]?.body).toMatchObject({ token: 'tok-new' });
    });

    it('tests the connection and says why it failed, by label', async () => {
      window.history.pushState({}, '', PAGE);
      api({
        me: MANAGER,
        routes: routes({
          [`GET ${ONE}/test`]: { body: { ok: false, reason: 'monitoring_refused' } },
        }),
      });
      render(<App />);
      fireEvent.click(await screen.findByTestId('monitoring-connection-test'));
      const result = await screen.findByTestId('monitoring-connection-test-result');
      expect(result.textContent).toContain('MonetX refused the API token.');
      expect(result.textContent).not.toContain('monitoring_refused');
    });

    it('saves the problem and device links, and an emptied one as null (REQ-INT-047)', async () => {
      window.history.pushState({}, '', PAGE);
      const fake = api({
        me: MANAGER,
        routes: routes({
          [`GET ${CONNECTIONS}`]: {
            body: [connection({ device_url_template: 'https://monetx.example.com/h/{host_id}' })],
          },
          [`PUT ${ONE}`]: { body: connection({ version: 5 }) },
        }),
      });
      render(<App />);
      fireEvent.click(await screen.findByTestId('monitoring-connection-edit'));
      // Both are optional, explained with their placeholder, and pre-filled from the server.
      expect(screen.getByText('Problem link')).toBeTruthy();
      expect(screen.getByText(/with \{problem_id\} where the problem ID goes/)).toBeTruthy();
      expect(screen.getByText(/with \{host_id\} where the device ID goes/)).toBeTruthy();
      const device = screen.getByTestId('monitoring-connection-device-link');
      expect((device as HTMLInputElement).value).toBe('https://monetx.example.com/h/{host_id}');
      expect(device.getAttribute('dir')).toBe('ltr');
      fireEvent.change(screen.getByTestId('monitoring-connection-problem-link'), {
        target: { value: ' https://monetx.example.com/p/{problem_id} ' },
      });
      fireEvent.change(device, { target: { value: '' } });
      fireEvent.click(screen.getByTestId('monitoring-connection-save'));
      await waitFor(() => {
        expect(fake.find('PUT', ONE)).toHaveLength(1);
      });
      expect(fake.find('PUT', ONE)[0]?.body).toMatchObject({
        problem_url_template: 'https://monetx.example.com/p/{problem_id}',
        device_url_template: null,
      });
    });

    it("shows the server's refusal of a link under that field, by label", async () => {
      window.history.pushState({}, '', PAGE);
      api({
        me: MANAGER,
        routes: routes({
          [`PUT ${ONE}`]: {
            status: 422,
            body: {
              type: 'about:blank',
              title: 'Unprocessable',
              status: 422,
              code: 'validation_failed',
              message_key: 'errors.validation_failed',
              errors: [
                {
                  field: 'body.problem_url_template',
                  code: 'monitoring_link_template_invalid',
                  message_key: 'errors.field.monitoring_link_template_invalid',
                  params: {},
                },
              ],
            },
          },
        }),
      });
      render(<App />);
      fireEvent.click(await screen.findByTestId('monitoring-connection-edit'));
      fireEvent.change(screen.getByTestId('monitoring-connection-problem-link'), {
        target: { value: 'javascript:alert(1)' },
      });
      fireEvent.click(screen.getByTestId('monitoring-connection-save'));
      expect(await screen.findByText(/on this connection's MonetX/)).toBeTruthy();
      expect(document.body.textContent).not.toContain('monitoring_link_template_invalid');
      // Shown under the field, not repeated in the summary.
      expect(screen.queryByTestId('monitoring-connection-errors')).toBeNull();
    });

    it('labels the form in Arabic, the address left to right', async () => {
      window.history.pushState({}, '', PAGE);
      api({
        me: fakeSession(
          { roles: ['tenant_admin', 'technician'], locale: 'ar' },
          { permissions: MANAGER.permissions },
        ),
        routes: routes(),
      });
      render(<App />);
      fireEvent.click(await screen.findByTestId('monitoring-connection-edit'));
      expect(screen.getByText('عنوان MonetX')).toBeTruthy();
      expect(screen.getByTestId('monitoring-connection-url').getAttribute('dir')).toBe('ltr');
    });
  });

  describe('MonetX scope by site (REQ-INT-045)', () => {
    const ONE = `${CONNECTIONS}/${ID}`;

    async function choose(testId: string, index: number, option: string) {
      const select = screen.getAllByTestId(testId)[index];
      if (select === undefined) throw new Error(`no ${testId}`);
      const box = within(select).getByRole('combobox');
      fireEvent.mouseDown(box);
      fireEvent.click(await screen.findByTitle(option));
    }

    it('lists unmapped groups with counts and maps one to a site with If-Match', async () => {
      window.history.pushState({}, '', PAGE);
      const fake = api({
        me: MANAGER,
        routes: routes({
          [`GET ${CONNECTIONS}`]: { body: [connection({ site_map: { 'dc-a': 'site-b' } })] },
          [`GET ${UNMAPPED}`]: {
            body: [
              { name: 'lab', devices: 2, problems: 1 },
              { name: 'edge', devices: 0, problems: 3 },
            ],
          },
          [`PUT ${ONE}`]: { body: connection({ version: 5 }) },
        }),
      });
      render(<App />);
      const rows = await screen.findAllByTestId('monitoring-unmapped-row');
      expect(rows).toHaveLength(2);
      expect(rows[0]?.textContent).toContain('lab');
      expect(rows[0]?.textContent).toContain('Devices: 2, problems: 1');
      const mapButtons = screen.getAllByTestId('monitoring-unmapped-map');
      expect(mapButtons[0]?.hasAttribute('disabled')).toBe(true); // no site chosen yet
      await choose('monitoring-unmapped-site', 0, 'Karachi DC');
      const [firstMap] = screen.getAllByTestId('monitoring-unmapped-map');
      if (firstMap === undefined) throw new Error('no map button');
      fireEvent.click(firstMap);
      await waitFor(() => {
        expect(fake.find('PUT', ONE)).toHaveLength(1);
      });
      const sent = fake.find('PUT', ONE)[0];
      expect(sent?.headers.get('if-match')).toBe('"4"');
      expect(sent?.body).toMatchObject({
        name: 'MonetX HQ',
        site_map: { 'dc-a': 'site-b', lab: SITE_A }, // the existing mapping kept
      });
      expect(sent?.body).not.toHaveProperty('token');
    });

    it('shows the effective kind maps and saves an override with If-Match (0252)', async () => {
      window.history.pushState({}, '', PAGE);
      const fake = api({
        me: MANAGER,
        routes: routes({
          [`GET ${CONNECTIONS}`]: { body: [connection({ link_kinds: { uplink: 'depends_on' } })] },
          [`PUT ${ONE}`]: { body: connection({ version: 5 }) },
        }),
      });
      render(<App />);
      const devices = await screen.findByTestId('monitoring-device-kinds');
      // The built-in map shows, not a blank form.
      expect(devices.textContent).toContain('router');
      expect(devices.textContent).toContain('Built in');
      expect(screen.getByTestId('monitoring-link-kinds').textContent).toContain('uplink');
      const save = screen.getByTestId('monitoring-kind-maps-save');
      expect(save.hasAttribute('disabled')).toBe(true); // nothing changed yet
      fireEvent.change(screen.getByTestId('monitoring-device-kinds-new'), {
        target: { value: 'Printer' },
      });
      fireEvent.click(screen.getByTestId('monitoring-device-kinds-add'));
      expect((await screen.findByTestId('monitoring-device-kinds')).textContent).toContain(
        'printer',
      );
      fireEvent.click(screen.getByTestId('monitoring-kind-maps-save'));
      await waitFor(() => {
        expect(fake.find('PUT', ONE)).toHaveLength(1);
      });
      const sent = fake.find('PUT', ONE)[0];
      expect(sent?.headers.get('if-match')).toBe('"4"');
      expect(sent?.body).toMatchObject({
        device_kinds: { printer: 'hardware' }, // lowercased, the default type
        link_kinds: { uplink: 'depends_on' }, // kept
      });
    });

    it('says when every group has a site', async () => {
      window.history.pushState({}, '', PAGE);
      api({ me: MANAGER, routes: routes() });
      render(<App />);
      expect((await screen.findByTestId('monitoring-unmapped-none')).textContent).toContain(
        'Every MonetX group seen so far has a site.',
      );
    });

    it('saves the default site, and names an unknown one by label', async () => {
      window.history.pushState({}, '', PAGE);
      const fake = api({
        me: MANAGER,
        routes: routes({
          [`GET ${POLICY}`]: { body: policy() },
          [`PUT ${POLICY}`]: {
            status: 422,
            body: {
              type: 'about:blank',
              title: 'Unprocessable',
              status: 422,
              code: 'validation_failed',
              message_key: 'errors.validation_failed',
              errors: [
                {
                  field: 'body.default_site_id',
                  code: 'site_not_found',
                  message_key: 'errors.field.site_not_found',
                  params: {},
                },
              ],
            },
          },
        }),
      });
      render(<App />);
      await screen.findByTestId('monitoring-default-site');
      await choose('monitoring-default-site', 0, 'Karachi DC');
      fireEvent.click(screen.getByTestId('monitoring-save'));
      await waitFor(() => {
        expect(fake.find('PUT', POLICY)).toHaveLength(1);
      });
      expect(fake.find('PUT', POLICY)[0]?.body).toMatchObject({ default_site_id: SITE_A });
      const refused = await screen.findByTestId('monitoring-policy-errors');
      expect(refused.textContent).toContain('This site does not exist.');
      expect(refused.textContent).not.toContain('site_not_found');
    });

    it('labels the panel in Arabic', async () => {
      window.history.pushState({}, '', PAGE);
      api({
        me: fakeSession(
          { roles: ['tenant_admin', 'technician'], locale: 'ar' },
          { permissions: MANAGER.permissions },
        ),
        routes: routes(),
      });
      render(<App />);
      expect(await screen.findByText('مجموعات MonetX غير المرتبطة')).toBeTruthy();
      expect(await screen.findByText('الموقع الافتراضي')).toBeTruthy();
    });
  });
});
