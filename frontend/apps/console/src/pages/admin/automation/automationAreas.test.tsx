import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import type { RoutingSettingsOut, RunOut } from '@supportx/api-client';
import { fakeIncidentCatalogue, fakeSession } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from '../../../App';
import { consoleApi } from '../../../test/api';

// WP-048a S3: every R1 record type in Admin › Automation (REQ-RUL-008), rights by area
// (REQ-RUL-031) and the run log (REQ-RUL-027 AC2).

let restore: () => void = () => undefined;
type Routes = NonNullable<NonNullable<Parameters<typeof consoleApi>[0]>['routes']>;
const ANSWERED = { technician_scope: 'group', answered_at: '2026-10-27T08:00:00Z', version: 1 };

function perms(...keys: string[]) {
  return keys.map((key) => ({
    key,
    scope: 'all' as const,
    scopes: ['all' as const],
    conditional: false,
  }));
}

function settings(recordType: string): RoutingSettingsOut {
  return { record_type: recordType, fallback_group_id: null, use_category_group: true, version: 0 };
}

function routes(permissions: ReturnType<typeof perms>, extra: Routes = {}) {
  const fake = consoleApi({
    me: fakeSession({ roles: ['technician'] }, { permissions }),
    routes: {
      'GET /api/v1/access-settings': { body: ANSWERED },
      'GET /api/v1/incidents/settings': { body: fakeIncidentCatalogue() },
      'GET /api/v1/custom-fields': { body: [] },
      'GET /api/v1/organization/groups': { body: [] },
      'GET /api/v1/organization/sites': { body: [] },
      'GET /api/v1/organization/departments': { body: [] },
      'GET /api/v1/automation/fields': { body: [] },
      'GET /api/v1/automation/rules': { body: [] },
      'GET /api/v1/automation/routing': { body: [] },
      ...extra,
    },
  });
  restore = fake.restore;
  return fake;
}

function open(path: string) {
  window.history.pushState({}, '', path);
  render(<App />);
}

beforeEach(() => {
  setDefaultClientFactory(inertClientFactory);
});
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

describe('Admin › Automation by record type and area (WP-048a S3)', () => {
  it("an area's right opens its own record type only, and may change it", async () => {
    const fake = routes(perms('changes.view', 'changes.manage_automation', 'incidents.view'));
    open('/admin/automation/business-rules');
    await screen.findByTestId('rules-table');
    // One type only: no picker, and the lists asked for are the change rules.
    expect(screen.queryByTestId('automation-type')).toBeNull();
    await waitFor(() => {
      expect(fake.find('GET', '/api/v1/automation/rules').length).toBeGreaterThan(0);
    });
    expect(
      fake.find('GET', '/api/v1/automation/rules')[0]?.url.searchParams.get('record_type'),
    ).toBe('change');
    expect(screen.getByTestId('rule-add')).toBeDefined();
  });

  it('automation.manage picks any type; routing settings are its alone', async () => {
    const fake = routes(
      perms('automation.view', 'automation.manage', 'incidents.view', 'requests.view'),
      {
        'GET /api/v1/automation/routing-settings': { body: settings('incident') },
      },
    );
    open('/admin/automation/routing');
    const picker = await screen.findByTestId('automation-type');
    expect(within(picker).getByText('Incident')).toBeDefined();
    expect(within(picker).getByText('Service request')).toBeDefined();
    expect(within(picker).queryByText('Change')).toBeNull(); // cannot see changes
    fireEvent.click(within(picker).getByText('Service request'));
    await waitFor(() => {
      expect(
        fake
          .find('GET', '/api/v1/automation/routing')
          .some((r) => r.url.searchParams.get('record_type') === 'service_request'),
      ).toBe(true);
    });
  });

  it('an area right alone cannot change the routing fallback', async () => {
    routes(perms('incidents.view', 'incidents.manage_automation'), {
      'GET /api/v1/automation/routing-settings': { body: settings('incident') },
    });
    open('/admin/automation/routing');
    // Its own routing rules, yes; the fallback and the category switch, no.
    expect(await screen.findByTestId('routing-add')).toBeDefined();
    const useCategory = await screen.findByTestId('routing-use-category');
    expect(
      useCategory.closest('button')?.hasAttribute('disabled') ??
        useCategory.hasAttribute('disabled'),
    ).toBe(true);
    expect(screen.queryByTestId('routing-save-bar')).toBeNull();
  });

  it("the run log shows a rule's failures from the notice's link", async () => {
    const run: RunOut = {
      id: 'run-9',
      kind: 'trigger',
      automation_id: 't-1',
      automation_name: 'Ask the manager',
      outcome: 'failed',
      detail: {},
      occurred_at: '2026-12-06T08:00:00Z',
    };
    const fake = routes(perms('automation.view', 'incidents.view'), {
      'GET /api/v1/automation/run-log': {
        body: { items: [run], next_cursor: null, has_more: false, estimated_total: 1 },
      },
    });
    open('/admin/automation/run-log?type=incident&automation=t-1&outcome=failed');
    const row = await screen.findByTestId('run-log-run-9');
    expect(within(row).getByText('Ask the manager')).toBeDefined();
    expect(within(row).getByText('Failed')).toBeDefined();
    const url =
      fake.find('GET', '/api/v1/automation/run-log')[0]?.url.searchParams.get('filter') ?? '';
    expect(url).toContain('"automation_id"');
    expect(url).toContain('"failed"');
    expect(screen.getByTestId('run-log-failed')).toBeDefined();
  });

  it('a failed run refreshes the run log live, with no reload (rule c, #769)', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    const channel = 't:demo:queue:automation_runs_incident';
    const fake = routes(perms('automation.view', 'incidents.view'), {
      'GET /api/v1/automation/run-log': {
        body: { items: [], next_cursor: null, has_more: false, estimated_total: 0 },
      },
      'GET /api/v1/realtime/lists/automation_runs_incident': { body: { channels: [channel] } },
      'GET /api/v1/realtime/lists/incidents': { body: { channels: [] } },
    });
    open('/admin/automation/run-log?type=incident');
    await screen.findByTestId('run-log');
    await waitFor(() => {
      expect(realtime.channels()).toContain(channel);
    });
    const before = fake.find('GET', '/api/v1/automation/run-log').length;
    act(() => {
      // A burst (a busy desk): one trailing refresh, never one per event.
      for (let i = 0; i < 3; i += 1) {
        realtime.publish(channel, { type: 'automation_runs.changed', ids: [] });
      }
    });
    await waitFor(() => {
      expect(fake.find('GET', '/api/v1/automation/run-log').length).toBe(before + 1);
    });
    await new Promise((resolve) => setTimeout(resolve, 300));
    expect(fake.find('GET', '/api/v1/automation/run-log').length).toBe(before + 1);
  });
});
