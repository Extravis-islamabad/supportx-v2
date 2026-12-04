import { render, screen } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { afterEach, describe, expect, it } from 'vitest';

import { fakePermissions } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { AppearanceProvider, MonetxLink } from '@supportx/ui';

import { App } from '../../App';
import { consoleApi, fakeSession } from '../../test/api';

// REQ-INT-047: "Open in MonetX" on a CI, only when the API returns a link for it (AC2: no dead
// link). The link opens in a new tab with no opener and no referrer.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const CI = 'a0000000-0000-7000-8000-000000000003';
const LINK = 'https://monetx.example.com/hosts/d1';
const now = new Date().toISOString();

const ci = {
  id: CI,
  display_id: 'CI-1',
  name: 'Mail server',
  type_id: 'a0000000-0000-7000-8000-000000000001',
  state_id: 'a0000000-0000-7000-8000-000000000002',
  site_id: null,
  owner_user_id: null,
  owner_group_id: null,
  managed_by_group_id: null,
  business_impact: null,
  criticality: null,
  asset_id: null,
  source: 'monetx',
  updated_at: now,
  version: 3,
  description: null,
  created_at: now,
  created_by: null,
  updated_by: null,
  deleted_at: null,
  history_count: 0,
  can_edit: true,
  can_delete: true,
  custom: {},
  masked_fields: [],
  read_only_fields: [],
  names: {},
};

function api(cis: Record<string, string>) {
  const fake = consoleApi({
    me: fakeSession({}, { permissions: fakePermissions('technician') }),
    routes: {
      'GET /api/v1/custom-fields': { body: [] },
      'GET /api/v1/cmdb/ci-types': { body: { items: [] } },
      'GET /api/v1/cmdb/ci-states': { body: { items: [] } },
      'GET /api/v1/cmdb/settings': { body: { exclude_eol_from_pickers: true, version: 1 } },
      [`GET /api/v1/cmdb/cis/${CI}`]: { body: ci, headers: { ETag: '"3"' } },
      [`GET /api/v1/cmdb/cis/${CI}/history`]: {
        body: { items: [], has_more: false, next_cursor: null },
      },
      'GET /api/v1/monitoring/links': { body: { cis, work_items: {} } },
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

describe('Open in MonetX on a CI (REQ-INT-047)', () => {
  it('shows a safe new-tab link when the API returns one for the CI', async () => {
    const fake = api({ [CI]: LINK });
    window.history.pushState({}, '', `/cmdb/${CI}`);
    render(<Shown />);
    const link = await screen.findByTestId('ci-monetx-link');
    expect(link.tagName).toBe('A');
    expect(link.getAttribute('href')).toBe(LINK);
    expect(link.getAttribute('target')).toBe('_blank');
    expect(link.getAttribute('rel')).toBe('noopener noreferrer');
    expect(link.textContent).toContain('Open in MonetX');
    const asked = fake.find('GET', '/api/v1/monitoring/links')[0];
    expect(asked?.url.searchParams.getAll('ci_ids')).toEqual([CI]);
  });

  it('shows nothing when the API returns no link (AC2)', async () => {
    const fake = api({});
    window.history.pushState({}, '', `/cmdb/${CI}`);
    render(<Shown />);
    expect(await screen.findByTestId('ci-record')).toBeTruthy();
    await screen.findByText('Mail server');
    expect(fake.find('GET', '/api/v1/monitoring/links')).not.toHaveLength(0);
    expect(screen.queryByTestId('ci-monetx-link')).toBeNull();
    expect(screen.queryByText('Open in MonetX')).toBeNull();
  });
});

describe('the CI page with an unsafe link', () => {
  it('offers no button and no More entry for a non-http(s) address (lane C)', async () => {
    const fake = api({ [CI]: 'javascript:alert(1)' });
    window.history.pushState({}, '', `/cmdb/${CI}`);
    render(<Shown />);
    await screen.findByText('Mail server');
    expect(fake.find('GET', '/api/v1/monitoring/links')).not.toHaveLength(0);
    expect(screen.queryByTestId('ci-monetx-link')).toBeNull();
    expect(screen.queryByTestId('ci-monetx-link-more')).toBeNull();
    expect(screen.queryByText('Open in MonetX')).toBeNull();
  });
});

describe('MonetxLink', () => {
  function show(url: string | null | undefined) {
    return render(
      <AppearanceProvider>
        <MonetxLink url={url} />
      </AppearanceProvider>,
    );
  }

  it.each([null, undefined, '', 'javascript:alert(1)', '/relative', 'https://u:p@m.example.com/'])(
    'renders nothing for %s',
    (url) => {
      show(url);
      expect(screen.queryByTestId('monetx-link')).toBeNull();
    },
  );

  it('renders the safe anchor for an http(s) address', () => {
    show(LINK);
    const link = screen.getByTestId('monetx-link');
    expect(link.getAttribute('href')).toBe(LINK);
    expect(link.getAttribute('rel')).toBe('noopener noreferrer');
    expect(link.getAttribute('target')).toBe('_blank');
  });
});
