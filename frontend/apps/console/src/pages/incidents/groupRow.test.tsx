import { render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import {
  fakeIncident,
  fakeIncidentCatalogue,
  fakeIncidentTemplate,
} from '@supportx/api-client/testing';

import { App } from '../../App';
import { consoleApi } from '../../test/api';

// Lane A's #914 review: the group row said "Unassigned" for an assigned group that was still
// loading or that the reader can't list. "Unassigned" only when no group is set.

const GROUP = '01a1a2b3-0000-7000-8000-00000000a001';
const GROUPS = [{ id: GROUP, name: 'Network team' }];

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

async function assignment(
  groupId: string | null,
  groups: unknown[],
  extra: Record<string, unknown> = {},
) {
  const item = { ...fakeIncident(), group_id: groupId, ...extra };
  const path = `/api/v1/incidents/${item.id}`;
  const fake = consoleApi({
    routes: {
      'GET /api/v1/incidents/settings': { body: fakeIncidentCatalogue() },
      'GET /api/v1/incidents/templates': { body: [fakeIncidentTemplate()] },
      'GET /api/v1/incidents/categories': { body: [] },
      'GET /api/v1/organization/groups': { body: groups },
      'GET /api/v1/organization/sites': { body: [] },
      [`GET ${path}`]: { body: item, headers: { ETag: '"1"' } },
      [`GET ${path}/history`]: { body: { items: [], next_cursor: null, people: {} } },
    },
  });
  restore = fake.restore;
  window.history.pushState({}, '', `/incidents/${item.id}`);
  render(<App />);
  return screen.findByTestId('inc-panel-assignment');
}

describe('the incident group row (#914 review)', () => {
  it('no group set: "Not taken yet"', async () => {
    const card = await assignment(null, GROUPS);
    expect(card.textContent).toContain('Not taken yet');
    expect(within(card).queryByTestId('inc-panel-group-restricted')).toBeNull();
  });

  it('a group the reader can list: its name', async () => {
    const card = await assignment(GROUP, GROUPS);
    expect(await within(card).findByText('Network team')).toBeDefined();
    expect(within(card).queryByTestId('inc-panel-group-restricted')).toBeNull();
  });

  it('a group the reader cannot list: "Restricted group", never "Unassigned"', async () => {
    const card = await assignment(GROUP, []);
    const tag = await within(card).findByTestId('inc-panel-group-restricted');
    expect(tag.textContent).toBe('Restricted group');
    expect(within(card).queryByTestId('inc-panel-group-loading')).toBeNull();
  });
});

describe('the incident Properties card (A-11, Haider 12-17)', () => {
  it('holds who has it and the always-shown fields: Site, Category (empty but in view), Updated', async () => {
    const card = await assignment(GROUP, GROUPS);
    const properties = screen.getByTestId('inc-panel-properties');
    // Group and technician sit inside Properties, as on a service request.
    expect(properties.contains(card)).toBe(true);
    const list = within(properties).getByTestId('inc-properties');
    expect(list.textContent).toContain('Requester');
    expect(list.textContent).toContain('Site');
    expect(list.textContent).toContain('Category');
    expect(list.textContent).toContain('Updated');
    // Empty, they stay in view: an editor gets "Add" right there, never behind "Add details".
    expect(list.textContent).toMatch(/SiteAdd/);
    expect(list.textContent).toMatch(/CategoryAdd/);
  });

  it('a field the reader may not edit (ADR-047 read only) says "Not set", never "Add"', async () => {
    await assignment(GROUP, GROUPS, { read_only_fields: ['site_id', 'category_id'] });
    const list = within(screen.getByTestId('inc-panel-properties')).getByTestId('inc-properties');
    expect(within(list).getAllByTestId('inc-prop-not-set')).toHaveLength(2);
    expect(list.textContent).not.toMatch(/SiteAdd|CategoryAdd/);
  });
});
