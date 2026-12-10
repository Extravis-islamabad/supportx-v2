import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, describe, expect, it } from 'vitest';

import type { AccessExplained, RecordAccess } from '@supportx/api-client';
import { AppearanceProvider } from '@supportx/ui';

import { consoleApi, fakeSession } from '../../test/api';
import { Verdict } from './AccessCheckDrawer';
import { PersonAccessExplained } from './PersonAccessExplained';

// ADM-024 (C): the console's two explanations. Names of roles, groups, permissions and field
// labels only, never a record value or a raw code; right to left in Arabic.

const PERSON = '01900000-0000-7000-8000-00000000a001';
const ADMIN = fakeSession({ roles: ['tenant_admin'] });

let restore: () => void = () => undefined;
afterEach(() => {
  cleanup();
  restore();
});

function shown(ui: ReactNode, locale: 'en' | 'ar' = 'en') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <AppearanceProvider initialLocale={locale}>{ui}</AppearanceProvider>
    </QueryClientProvider>,
  );
}

function explained(over: Partial<AccessExplained> = {}): AccessExplained {
  return {
    user_id: PERSON,
    source: 'any',
    blocked: null,
    is_tenant_admin: false,
    grants: [
      {
        permission: 'incidents.view',
        scope: 'group',
        condition: null,
        origins: [
          {
            kind: 'group_role',
            role_id: null,
            role_key: 'technician',
            // As the server sends a built-in role: its name is its key (QA P1-18).
            role_name: 'technician',
            group_id: null,
            group_name: 'Service desk',
            idp_alias: null,
            only_via_sign_in: false,
            support_grant_id: null,
          },
          {
            kind: 'sso_group',
            role_id: null,
            role_key: null,
            role_name: 'Field crew',
            group_id: null,
            group_name: null,
            idp_alias: 'azure',
            only_via_sign_in: true,
            support_grant_id: null,
          },
        ],
      },
    ],
    dropped: [
      {
        permission: 'incidents.view',
        scope: 'own',
        condition: null,
        origins: [],
        reason: 'covered',
        covered_by_scope: 'group',
      },
    ],
    narrowed_resources: [],
    fields: [{ record_type: 'incident', field: 'impact_details', mode: 'masked' }],
    ...over,
  };
}

function person(body: AccessExplained) {
  restore = consoleApi({
    me: ADMIN,
    routes: {
      [`GET /api/v1/users/${PERSON}/access/explained`]: { body },
      'GET /api/v1/permissions': { body: [{ key: 'incidents.view', module: 'incidents' }] },
      'GET /api/v1/custom-fields': { body: [] },
    },
  }).restore;
}

describe('a person: why they hold what they hold', () => {
  it('groups grants by module and names each origin, never a code', async () => {
    person(explained());
    const { container } = shown(<PersonAccessExplained userId={PERSON} />);
    const section = await screen.findByTestId('access-explained-grants');
    within(section).getByRole('button').click(); // open the module
    expect(await screen.findByText('Service desk', { exact: false })).toBeTruthy();
    // A built-in role by its label, never its key (QA P1-18); a custom role keeps its name.
    const origins = screen
      .getAllByTestId('access-origins')
      .map((o) => o.textContent)
      .join(' ');
    expect(origins).toContain('Technician · Service desk');
    expect(origins).not.toContain('technician');
    expect(origins).toContain('Field crew');
    expect(screen.getByText('(only when they sign in through it)', { exact: false })).toBeTruthy();
    expect(screen.getByTestId('access-explained-dropped').textContent).toContain(
      'Already covered by their',
    );
    // A sign-in provider reads as "Single sign-on", never its alias (rule 5d, the coordinator).
    expect(screen.getByText('Single sign-on', { exact: false })).toBeTruthy();
    for (const code of ['incidents.view', 'group_role', 'sso_group', 'impact_details', 'azure']) {
      expect(container.textContent).not.toContain(code);
    }
  });

  it('a sign-in provider is named as its admin named it, never by its alias', async () => {
    const base = explained();
    person({
      ...base,
      grants: base.grants.map((g) => ({
        ...g,
        origins: g.origins.map((o) =>
          o.idp_alias === null ? o : { ...o, idp_name: 'Contoso Entra ID' },
        ),
      })),
    });
    const { container } = shown(<PersonAccessExplained userId={PERSON} />);
    const section = await screen.findByTestId('access-explained-grants');
    within(section).getByRole('button').click();
    expect(await screen.findByText('Sign-in: ', { exact: false })).toBeTruthy();
    expect(container.textContent).toContain('Contoso Entra ID');
    expect(container.textContent).not.toContain('Single sign-on');
    expect(container.textContent).not.toContain('azure');
  });

  it('a tenant admin reads as every permission, not an empty list', async () => {
    person(explained({ is_tenant_admin: true, grants: [], dropped: [] }));
    shown(<PersonAccessExplained userId={PERSON} />);
    expect((await screen.findByTestId('access-explained-admin')).textContent).toContain(
      'every permission',
    );
  });

  it('a deactivated person says so', async () => {
    person(explained({ blocked: 'inactive', grants: [], dropped: [] }));
    shown(<PersonAccessExplained userId={PERSON} />);
    expect((await screen.findByTestId('access-explained-blocked')).textContent).toContain(
      'deactivated',
    );
  });

  it('a refusal or a missing person says so in words, never a spinner (lane B, #844)', async () => {
    for (const [status, code] of [
      [403, 'permission_denied'],
      [404, 'user_not_found'],
    ] as const) {
      restore = consoleApi({
        me: ADMIN,
        routes: {
          [`GET /api/v1/users/${PERSON}/access/explained`]: {
            status,
            body: { code, message_key: `errors.${code}`, params: {}, errors: [] },
          },
          'GET /api/v1/permissions': { body: [] },
        },
      }).restore;
      const { unmount } = shown(<PersonAccessExplained userId={PERSON} />);
      const error = await screen.findByTestId('access-explained-error');
      expect(error.textContent).not.toBe('');
      expect(error.textContent).not.toContain(code);
      unmount();
      restore();
    }
  });

  it('reads right to left in Arabic', async () => {
    person(explained());
    shown(<PersonAccessExplained userId={PERSON} />, 'ar');
    await screen.findByTestId('access-explained-grants');
    await waitFor(() => {
      expect(document.documentElement.dir).toBe('rtl');
    });
    expect(screen.getByText('لماذا يملك هذه الصلاحيات')).toBeTruthy();
  });
});

function verdict(over: Partial<RecordAccess> = {}): RecordAccess {
  return {
    user_id: PERSON,
    action: 'edit',
    permission: 'incidents.edit',
    source: 'any',
    allowed: false,
    reason: 'out_of_scope',
    refused_at: 'view',
    blocked: null,
    is_tenant_admin: false,
    grants: [{ scope: 'group', condition: null, origins: [], admits: false }],
    dropped: [],
    stage_rule: null,
    narrowed: false,
    fields: [
      { field: 'impact_details', mode: 'hidden' },
      { field: 'custom.payroll_ref', mode: 'masked' },
    ],
    unnamed_fields: 2,
    ...over,
  };
}

describe('a record: may they open or change it', () => {
  it('says why not, in words, from the view refusal', async () => {
    restore = consoleApi({
      me: ADMIN,
      routes: { 'GET /api/v1/custom-fields': { body: [] } },
    }).restore;
    shown(<Verdict data={verdict()} entity="incident" />);
    const refused = await screen.findByTestId('access-check-refused');
    expect(refused.textContent).toContain('They may not change this record');
    expect(refused.textContent).toContain('cannot open it');
    expect(screen.getByText('Does not reach this record', { exact: false })).toBeTruthy();
  });

  it('fields by label only: a custom field by its admin label, never its key or a value', async () => {
    // The coordinator's condition (b): labels only, sealed custom fields included.
    restore = consoleApi({
      me: ADMIN,
      routes: {
        'GET /api/v1/custom-fields': {
          body: [{ key: 'payroll_ref', labels: { en: 'Payroll reference' } }],
        },
      },
    }).restore;
    const { container } = shown(<Verdict data={verdict()} entity="incident" />);
    expect(await screen.findByText('Payroll reference', { exact: false })).toBeTruthy();
    expect(screen.getByTestId('access-fields-unnamed').textContent).toContain('2 more fields');
    expect(container.textContent).not.toContain('payroll_ref');
    expect(container.textContent).not.toContain('custom.');
  });

  it('a stage rule is named, never by ID', async () => {
    restore = consoleApi({
      me: ADMIN,
      routes: { 'GET /api/v1/custom-fields': { body: [] } },
    }).restore;
    shown(
      <Verdict
        data={verdict({
          allowed: false,
          reason: 'stage_access',
          refused_at: 'edit',
          grants: [{ scope: 'all', condition: null, origins: [], admits: true }],
          stage_rule: {
            met_by: null,
            groups: ['Release managers'],
            people: [],
            permissions: [],
          },
          fields: [],
          unnamed_fields: 0,
        })}
        entity="release"
      />,
    );
    expect((await screen.findByTestId('access-check-stage')).textContent).toContain(
      'Release managers',
    );
    expect(screen.getByTestId('access-check-refused').textContent).toContain('only certain groups');
  });
});
