import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { afterEach, describe, expect, it } from 'vitest';

import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';

import { App } from '../../App';
import { consoleApi } from '../../test/api';
import { impactLevel, impactTone, stateTone } from './look';

// R5-UX-30/31/32 and R4-16 (lane C's 12-14 UI/UX pass, Haider's 12-12 richness point): the CMDB
// list and the CI record show state, impact and type as tags, meters and icons, never plain text.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const SERVICE_TYPE = 'a0000000-0000-7000-8000-000000000201';
const IN_USE = 'a0000000-0000-7000-8000-000000000202';
const CI = 'a0000000-0000-7000-8000-000000000203';
const OWNER = 'a0000000-0000-7000-8000-000000000204';
const SITE = 'a0000000-0000-7000-8000-000000000205';
const now = new Date().toISOString();
const named = (label: string) => ({ label, restricted: false, gone: false });

const payroll = {
  id: CI,
  display_id: 'CI-1',
  name: 'Payroll',
  type_id: SERVICE_TYPE,
  state_id: IN_USE,
  site_id: SITE,
  owner_user_id: OWNER,
  owner_group_id: null,
  managed_by_group_id: null,
  business_impact: 'critical',
  criticality: 'medium',
  asset_id: null,
  source: 'manual',
  updated_at: now,
  version: 2,
  description: null,
  created_at: now,
  created_by: null,
  updated_by: null,
  deleted_at: null,
  history_count: 1,
  can_edit: true,
  can_delete: true,
  custom: {},
  masked_fields: [],
  read_only_fields: [],
  names: { [OWNER]: named('Sana Malik'), [SITE]: named('Islamabad HQ') },
};

function api() {
  const fake = consoleApi({
    routes: {
      'GET /api/v1/custom-fields': { body: [] },
      'GET /api/v1/cmdb/ci-types': {
        body: {
          items: [
            {
              id: SERVICE_TYPE,
              api_name: 'business_service',
              built_in: true,
              names: {},
              icon: 'service',
              parent_id: null,
              child_count: 0,
              ci_count: 1,
              version: 1,
            },
          ],
        },
      },
      'GET /api/v1/cmdb/ci-states': {
        body: {
          items: [
            {
              id: IN_USE,
              api_name: 'in_use',
              built_in: true,
              names: {},
              category: 'active',
              position: 1,
              version: 1,
            },
          ],
        },
      },
      'GET /api/v1/cmdb/settings': { body: { exclude_eol_from_pickers: true, version: 1 } },
      'GET /api/v1/cmdb/cis': {
        body: { items: [payroll], next_cursor: null, has_more: false, estimated_total: 1 },
      },
      [`GET /api/v1/cmdb/cis/${CI}`]: { body: payroll, headers: { ETag: '"2"' } },
      [`GET /api/v1/cmdb/cis/${CI}/history`]: {
        body: {
          items: [
            {
              kind: 'updated',
              actor_name: 'Sana Malik',
              actor_type: 'user',
              occurred_at: now,
              changes: [{ field: 'relationship' }, { field: 'relationship' }],
            },
          ],
          has_more: false,
          next_cursor: null,
        },
      },
      [`GET /api/v1/cmdb/cis/${CI}/subscribers`]: {
        body: { business_service: true, people: 0, items: [] },
      },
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

describe('CMDB look (R5-UX-30/31)', () => {
  it('tones: in use green, critical red, a meter from 1 to 4', () => {
    expect(stateTone({ api_name: 'in_use', built_in: true, category: 'active' })).toBe('success');
    expect(stateTone({ api_name: 'retired', built_in: true, category: 'end_of_life' })).toBe(
      'default',
    );
    expect(stateTone({ api_name: 'own', built_in: false, category: 'end_of_life' })).toBe(
      'default',
    );
    expect(stateTone({ api_name: 'ordered', built_in: false, category: 'active' })).toBe('info');
    expect(impactTone('critical')).toBe('error');
    expect(impactTone('high')).toBe('warning');
    expect(impactTone('unknown')).toBe('default');
    expect(impactLevel('low')).toBe(1);
    expect(impactLevel('critical')).toBe(4);
  });

  it('the list: a count, bold IDs, a type icon, state and impact as tags', async () => {
    setDefaultClientFactory(inertClientFactory);
    api();
    window.history.pushState({}, '', '/cmdb');
    render(<Shown />);
    const table = await screen.findByTestId('cmdb-table');
    const state = await within(table).findByText('In use');
    expect(state.closest('[data-tone]')?.getAttribute('data-tone')).toBe('success');
    const impact = within(table).getByText('Critical');
    expect(impact.closest('[data-tone]')?.getAttribute('data-tone')).toBe('error');
    expect(within(table).getByTestId('ci-type-icon')).toBeTruthy();
    expect(within(table).getByText('CI-1').tagName).toBe('STRONG');
    await waitFor(() => {
      expect(screen.getByTestId('cmdb-header').textContent).toContain('1');
    });
  });

  it('the record: header tags, panel tag, meters and people, History in its own tab', async () => {
    setDefaultClientFactory(inertClientFactory);
    api();
    window.history.pushState({}, '', `/cmdb/${CI}`);
    render(<Shown />);
    const state = await screen.findByTestId('ci-header-state');
    expect(state.getAttribute('data-tone')).toBe('success');
    expect(screen.getByTestId('ci-header-impact').getAttribute('data-tone')).toBe('error');
    expect(screen.getByTestId('ci-header-impact').textContent).toContain('Critical');
    const panel = screen.getByTestId('ci-panel');
    expect(within(panel).getByTestId('ci-panel-state').getAttribute('data-tone')).toBe('success');
    expect(within(panel).getByTestId('ci-panel-impact').getAttribute('data-level')).toBe('4');
    expect(within(panel).getByTestId('ci-panel-criticality').getAttribute('data-level')).toBe('2');
    expect(within(panel).getByTestId('ci-panel-owner_user_id').textContent).toContain('Sana Malik');
    expect(within(panel).getByTestId('ci-panel-site_id').textContent).toContain('Islamabad HQ');
    expect(screen.getByTestId('ci-record').textContent).toContain('Source: Entered by hand');
    // History is no longer under the details; its own tab lists each field once.
    expect(screen.queryByTestId('ci-history')).toBeNull();
    fireEvent.click(within(screen.getByTestId('ci-tabs')).getByText('History (1)'));
    const history = await screen.findByTestId('ci-history');
    await waitFor(() => {
      expect(history.textContent).toContain('Sana Malik');
    });
    expect(history.textContent.match(/Relationship/g)).toHaveLength(1);
  });
});
