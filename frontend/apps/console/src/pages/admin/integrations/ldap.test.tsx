import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import type { LdapDirectory } from '@supportx/api-client';
import { fakeSession } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';

import { App } from '../../../App';
import { consoleApi, problem } from '../../../test/api';

// WP-040 (D-118): Admin › Integrations › Directories, the AD/LDAP part.
let restore: () => void = () => undefined;
function api(...args: Parameters<typeof consoleApi>) {
  const fake = consoleApi(...args);
  restore = fake.restore;
  return fake;
}

const PAGE = '/admin/integrations/directories';
const ENTRA = '/api/v1/integrations/directories';
const LDAP = '/api/v1/integrations/ldap-directories';
const GROUPS = '/api/v1/organization/groups';
const ADMIN = fakeSession({ display_name: 'Amal Admin', roles: ['tenant_admin', 'technician'] });

function ldap(over: Partial<LdapDirectory> = {}): LdapDirectory {
  return {
    id: 'ldap-1',
    name: 'Corp AD',
    settings: { host: 'dc1.corp.example', security: 'ldaps', vendor: 'ad', port: 636 },
    bind_password: { secret_type: 'password', set_at: '2026-11-03T09:00:00Z' },
    enabled: true,
    federation_state: 'failed',
    federation_error: 'ldap_federation_refused',
    sync_error: null,
    last_synced_at: null,
    people: 12,
    version: 2,
    ...over,
  };
}

describe('Admin › Integrations › Directories › AD/LDAP', () => {
  afterEach(() => {
    restore();
    setDefaultClientFactory(inertClientFactory);
  });

  it('shows each directory with its connection state and why it failed', async () => {
    window.history.pushState({}, '', PAGE);
    api({
      me: ADMIN,
      routes: {
        [`GET ${ENTRA}`]: { body: [] },
        [`GET ${GROUPS}`]: { body: [] },
        [`GET ${LDAP}`]: { body: [ldap()] },
      },
    });
    render(<App />);
    const row = (await screen.findByText('Corp AD')).closest('tr');
    if (row === null) throw new Error('a row');
    expect(within(row).getByText('Not connected')).toBeTruthy();
    expect(row.textContent).toContain('The identity service refused the directory settings');
    expect(row.textContent).toContain('LDAPS (encrypted from the start)');
  });

  it('shows an untrusted certificate as a failure with what to do, never as a success', async () => {
    // VMQA-70 (BID-061): Keycloak could not connect over LDAPS; the run recorded why.
    window.history.pushState({}, '', PAGE);
    api({
      me: ADMIN,
      routes: {
        [`GET ${ENTRA}`]: { body: [] },
        [`GET ${GROUPS}`]: { body: [] },
        [`GET ${LDAP}`]: {
          body: [
            ldap({
              federation_state: 'applied',
              federation_error: null,
              sync_error: 'ldap_certificate_untrusted',
              people: 0,
            }),
          ],
        },
      },
    });
    render(<App />);
    const state = await screen.findByTestId('ldap-sync-ldap-1');
    expect(within(state).getByText('Failing')).toBeTruthy();
    expect(state.textContent).toContain(
      "The identity service does not trust the directory's certificate",
    );
    expect(state.textContent).toContain('Admin › Integrations › Trusted certificates');
    const link = screen.getByTestId('ldap-trust-ldap-1');
    expect(link.getAttribute('href')).toBe('/admin/integrations');
    expect(link.textContent).toBe('Open Trusted certificates');
    const row = state.closest('tr');
    if (row === null) throw new Error('a row');
    expect(row.textContent).not.toMatch(/imported/i);
    expect(row.textContent).not.toContain('Last read');
    expect(row.textContent).not.toContain('ldap_certificate_untrusted'); // no raw code
  });

  it('tells a refused bind from a connection that failed, each with its own hint', async () => {
    window.history.pushState({}, '', PAGE);
    api({
      me: ADMIN,
      routes: {
        [`GET ${ENTRA}`]: { body: [] },
        [`GET ${GROUPS}`]: { body: [] },
        [`GET ${LDAP}`]: {
          body: [
            ldap({
              federation_state: 'applied',
              federation_error: null,
              sync_error: 'ldap_bind_refused',
            }),
            ldap({
              id: 'ldap-2',
              name: 'Lab LDAP',
              federation_state: 'applied',
              federation_error: null,
              sync_error: 'ldap_connection_failed',
            }),
          ],
        },
      },
    });
    render(<App />);
    const bind = await screen.findByTestId('ldap-sync-ldap-1');
    expect(bind.textContent).toContain('The directory refused the bind account or its password.');
    expect(bind.textContent).toContain('enter its password again');
    const connect = screen.getByTestId('ldap-sync-ldap-2');
    expect(connect.textContent).toContain('could not connect to the directory');
    expect(connect.textContent).toContain('Check the server, port and protection');
    expect(screen.queryByTestId('ldap-trust-ldap-1')).toBeNull();
    expect(screen.queryByTestId('ldap-trust-ldap-2')).toBeNull();
  });

  it('shows when a working directory was last read', async () => {
    window.history.pushState({}, '', PAGE);
    api({
      me: ADMIN,
      routes: {
        [`GET ${ENTRA}`]: { body: [] },
        [`GET ${GROUPS}`]: { body: [] },
        [`GET ${LDAP}`]: {
          body: [
            ldap({
              federation_state: 'applied',
              federation_error: null,
              last_synced_at: new Date(Date.now() - 5 * 60_000).toISOString(),
            }),
          ],
        },
      },
    });
    render(<App />);
    const state = await screen.findByTestId('ldap-sync-ldap-1');
    expect(state.textContent).toContain('Last read');
    expect(state.textContent).not.toContain('Failing');
  });

  it('says why AD/LDAP is not available here, with no add button', async () => {
    window.history.pushState({}, '', PAGE);
    api({
      me: ADMIN,
      routes: {
        [`GET ${ENTRA}`]: { body: [] },
        [`GET ${GROUPS}`]: { body: [] },
        [`GET ${LDAP}`]: { status: 503, body: problem(503, 'ldap_federation_not_installed') },
      },
    });
    render(<App />);
    expect((await screen.findByTestId('ldap-off')).textContent).toContain(
      'AD/LDAP is not turned on for this installation',
    );
    expect(screen.queryByTestId('ldap-add')).toBeNull();
  });

  it('saves plain LDAP only after the explicit choice, and the password once', async () => {
    window.history.pushState({}, '', PAGE);
    const fake = api({
      me: ADMIN,
      routes: {
        [`GET ${ENTRA}`]: { body: [] },
        [`GET ${GROUPS}`]: { body: [] },
        [`GET ${LDAP}`]: { body: [] },
        [`POST ${LDAP}`]: { status: 201, body: ldap({ federation_state: 'pending' }) },
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('ldap-add'));
    const fill = (id: string, value: string) => {
      fireEvent.change(screen.getByTestId(id), { target: { value } });
    };
    fill('ldap-name', 'Lab LDAP');
    fill('ldap-host', 'ldap.lab.example');
    fill('ldap-bind_dn', 'CN=svc,DC=lab,DC=example');
    fill('ldap-bind_password', 'pw-made-in-this-test');
    fill('ldap-users_dn', 'OU=People,DC=lab,DC=example');
    fireEvent.click(screen.getByLabelText('Not encrypted'));
    const save = screen.getByTestId('ldap-save');
    expect(save.hasAttribute('disabled')).toBe(true); // not without the choice
    fireEvent.click(screen.getByTestId('ldap-allow-plain'));
    expect(save.hasAttribute('disabled')).toBe(false);
    fireEvent.click(save);
    await waitFor(() => {
      expect(fake.find('POST', LDAP)).toHaveLength(1);
    });
    expect(fake.find('POST', LDAP)[0]?.body).toMatchObject({
      name: 'Lab LDAP',
      security: 'plain',
      allow_plain: true,
      bind_password: 'pw-made-in-this-test',
      groups_dn: null,
      changed_sync_seconds: 300, // D-209: every 5 minutes by default
    });
  });
});
