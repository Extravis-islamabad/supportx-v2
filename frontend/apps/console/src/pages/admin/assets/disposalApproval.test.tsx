import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { afterEach, describe, expect, it } from 'vitest';

import type {
  AssetDisposalApproval,
  AssetLifeCycle,
  AssetProductType,
  AssetSettings,
} from '@supportx/api-client';
import type { FakeRoute } from '@supportx/api-client/testing';

import { App } from '../../../App';
import { consoleApi, fakeSession, problem } from '../../../test/api';

// WP-065 B9 (D-232): Admin › Assets › Settings › Disposal approval.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

const ROLE = '01900000-0000-7000-8000-0000000000f1';
const settings: AssetSettings = {
  tag_pattern: 'AST-{n}',
  warranty_notice_days: 30,
  age_basis: 'acquisition_date',
  cost_includes_tax: true,
  copy_limit: 50,
  site_follows_owner: false,
  portal_own_assets_only: true,
  email_include_assets: false,
  scan_retention_months: 12,
  portal_booking: false,
  version: 3,
};
const lifeCycles: AssetLifeCycle[] = [
  {
    id: '01900000-0000-7000-8000-00000000b001',
    code: 'standard',
    names: { en: 'Standard' },
    is_default: true,
    moves: [],
    version: 1,
  },
];
const hardware: AssetProductType = {
  id: '01900000-0000-7000-8000-00000000c001',
  parent_id: null,
  api_name: 'it_hardware',
  names: { en: 'IT hardware' },
  icon: null,
  category: 'it',
  kind: 'asset',
  description: null,
  life_cycle_id: null,
  tag_pattern: null,
  ack_required: false,
  holds_data: null,
  depreciation_factor: '2.00',
  sort: 0,
  version: 1,
};
const laptop: AssetProductType = {
  ...hardware,
  id: '01900000-0000-7000-8000-00000000c002',
  parent_id: hardware.id,
  api_name: 'laptop',
  names: { en: 'Laptop' },
};
const saved: AssetDisposalApproval = {
  mode: 'all',
  owner_first: false,
  product_type_ids: [],
  stages: [{ people: [], groups: [], roles: [ROLE], rule: 'all' }],
  version: 3,
};

function api(patch: FakeRoute) {
  return consoleApi({
    me: fakeSession({ roles: ['tenant_admin'], user_type: 'technician' }),
    routes: {
      'GET /api/v1/assets/settings': { body: settings },
      'GET /api/v1/assets/states': { body: [] },
      'GET /api/v1/assets/life-cycles': { body: lifeCycles },
      'GET /api/v1/assets/product-types': { body: [hardware, laptop] },
      'GET /api/v1/assets/products': {
        body: { items: [], next_cursor: null, has_more: false, estimated_total: 0 },
      },
      'GET /api/v1/assets/overdue-rule': {
        body: {
          enabled: false,
          days: 30,
          action: 'trash',
          product_type_ids: [],
          state_id: null,
          version: 3,
        },
      },
      'GET /api/v1/assets/overdue-rule/runs': { body: [] },
      'GET /api/v1/assets/settings/disposal-approval': { body: saved, headers: { ETag: '"3"' } },
      'GET /api/v1/roles': {
        body: [{ id: ROLE, name: 'Disposal board', key: 'disposal_board', is_system: false }],
      },
      'GET /api/v1/units': { body: { items: [] } },
      'PATCH /api/v1/assets/settings/disposal-approval': patch,
    },
  });
}

function Shown() {
  return (
    <ConfigProvider theme={{ token: { motion: false } }}>
      <App />
    </ConfigProvider>
  );
}

async function openCard() {
  window.history.pushState({}, '', '/admin/assets');
  render(<Shown />);
  fireEvent.click(await screen.findByRole('tab', { name: 'Settings' }));
  return screen.findByTestId('asset-disposal-approval');
}

async function chooseMode(card: HTMLElement, title: string) {
  fireEvent.mouseDown(
    within(within(card).getByTestId('asset-disposal-approval-mode')).getByRole('combobox'),
  );
  fireEvent.click(await screen.findByTitle(title));
}

describe('disposal approval setting (B9)', () => {
  it('saves the mode, product types and stages with If-Match on the settings version', async () => {
    const fake = api({ body: { ...saved, mode: 'product_types', version: 4 } });
    restore = fake.restore;
    const card = await openCard();
    // The saved role by its name, never its ID.
    await waitFor(() => {
      expect(card.textContent).toContain('Disposal board');
    });
    expect(card.textContent).not.toContain(ROLE);
    const save = within(card).getByTestId('asset-disposal-approval-save');
    expect(save.hasAttribute('disabled')).toBe(true);
    await chooseMode(card, 'Assets of chosen product types');
    expect(within(card).getByText('Each product type includes every type under it.')).toBeTruthy();
    const types = within(card).getByTestId('asset-disposal-approval-types');
    fireEvent.mouseDown(within(types).getByRole('combobox'));
    fireEvent.click(await screen.findByTitle('Laptop'));
    fireEvent.click(within(card).getByTestId('asset-disposal-approval-owner-first'));
    fireEvent.click(within(card).getByTestId('asset-disposal-approval-save'));
    const path = '/api/v1/assets/settings/disposal-approval';
    await waitFor(() => {
      expect(fake.find('PATCH', path)).toHaveLength(1);
    });
    const [sent] = fake.find('PATCH', path);
    expect(sent?.headers.get('If-Match')).toBe('"3"');
    expect(sent?.body).toEqual({
      mode: 'product_types',
      owner_first: true,
      product_type_ids: [laptop.id],
      stages: [{ rule: 'all', people: [], groups: [], roles: [ROLE] }],
    });
  });

  it('turning it off sends only the mode; no stages are shown', async () => {
    const fake = api({ body: { ...saved, mode: 'off', version: 4 } });
    restore = fake.restore;
    const card = await openCard();
    await chooseMode(card, 'Off: dispose of assets in one step');
    expect(within(card).queryByTestId('asset-disposal-approval-stage')).toBeNull();
    fireEvent.click(within(card).getByTestId('asset-disposal-approval-save'));
    await waitFor(() => {
      expect(fake.find('PATCH', '/api/v1/assets/settings/disposal-approval')).toHaveLength(1);
    });
    expect(fake.find('PATCH', '/api/v1/assets/settings/disposal-approval')[0]?.body).toEqual({
      mode: 'off',
    });
  });

  it("shows the server's field problems in words, by stage", async () => {
    const fake = api({
      status: 422,
      body: problem(422, 'validation_error', {
        errors: [
          {
            field: 'body.stages.0',
            code: 'asset_disposal_stage_no_approvers',
            message_key: 'errors.field.asset_disposal_stage_no_approvers',
            params: {},
          },
        ],
      }),
    });
    restore = fake.restore;
    const card = await openCard();
    fireEvent.click(within(card).getByTestId('asset-disposal-approval-owner-first'));
    fireEvent.click(within(card).getByTestId('asset-disposal-approval-save'));
    const problems = await within(card).findByTestId('asset-disposal-approval-problems');
    expect(problems.textContent).toBe(
      'Stage 1: Name at least one person, group or role in this stage.',
    );
  });

  it('allows five stages at most', async () => {
    const fake = api({ body: saved });
    restore = fake.restore;
    const card = await openCard();
    await waitFor(() => {
      expect(within(card).getAllByTestId('asset-disposal-approval-stage')).toHaveLength(1);
    });
    for (let i = 0; i < 4; i += 1) {
      fireEvent.click(within(card).getByTestId('asset-disposal-approval-add-stage'));
    }
    expect(within(card).getAllByTestId('asset-disposal-approval-stage')).toHaveLength(5);
    expect(within(card).queryByTestId('asset-disposal-approval-add-stage')).toBeNull();
  });
});
