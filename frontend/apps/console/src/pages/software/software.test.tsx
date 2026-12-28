import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import type {
  SoftwareCategory,
  SoftwareManufacturer,
  SoftwareTitle,
  SoftwareType,
} from '@supportx/api-client';

import { fakePermissions } from '@supportx/api-client/testing';

import { App } from '../../App';
import { consoleApi, fakeSession } from '../../test/api';

// WP-065 L1: the software catalogue (REQ-SAM-001..004).

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

const types: SoftwareType[] = [
  {
    id: '01900000-0000-7000-8000-0000000a0001',
    name: null,
    meaning: 'unidentified',
    system: true,
    version: 1,
  },
  {
    id: '01900000-0000-7000-8000-0000000a0002',
    name: null,
    meaning: 'prohibited',
    system: true,
    version: 1,
  },
  {
    id: '01900000-0000-7000-8000-0000000a0003',
    name: 'Licensed',
    meaning: 'managed',
    system: false,
    version: 1,
  },
];
const microsoft: SoftwareManufacturer = {
  id: '01900000-0000-7000-8000-0000000b0001',
  name: 'microsoft',
  display_name: 'Microsoft',
  description: null,
  merged_into_id: null,
  version: 1,
};
const msft: SoftwareManufacturer = {
  id: '01900000-0000-7000-8000-0000000b0002',
  name: 'msft',
  display_name: null,
  description: null,
  merged_into_id: null,
  version: 4,
};
const office: SoftwareCategory = {
  id: '01900000-0000-7000-8000-0000000c0001',
  name: 'Office',
  description: null,
  version: 1,
};
const title: SoftwareTitle = {
  id: '01900000-0000-7000-8000-0000000d0001',
  name: 'Visio',
  version_label: '2021',
  manufacturer_id: microsoft.id,
  category_id: office.id,
  type_id: types[0]?.id ?? '',
  is_suite: false,
  description: null,
  cost: null,
  version: 2,
  created_at: '2026-12-16T00:00:00Z',
  updated_at: '2026-12-16T00:00:00Z',
};
const page = <T,>(items: T[]) => ({
  items,
  next_cursor: null,
  has_more: false,
  estimated_total: items.length,
});

function softwareApi(routes = {}) {
  return consoleApi({
    me: fakeSession({ roles: ['tenant_admin'] }),
    routes: {
      'GET /api/v1/software/titles': { body: page([title]) },
      'GET /api/v1/software/manufacturers': { body: [microsoft, msft] },
      'GET /api/v1/software/categories': { body: [office] },
      'GET /api/v1/software/types': { body: types },
      'GET /api/v1/software/licences': { body: page([]) },
      'GET /api/v1/software/licence-types': { body: [] },
      ...routes,
    },
  });
}

// Licences is the first tab (WP-065 L2): the catalogue's tests open Titles first.
async function openTitles(): Promise<void> {
  fireEvent.click(await screen.findByRole('tab', { name: 'Titles' }));
}

describe('console: software catalogue', () => {
  it('lists titles with their manufacturer, type and category, by view and search', async () => {
    window.history.pushState({}, '', '/software');
    const fake = softwareApi();
    restore = fake.restore;
    render(<App />);
    await openTitles();
    const row = (await screen.findByTestId(`software-title-${title.id}`)).closest('tr');
    expect(row).not.toBeNull();
    const cells = within(row as HTMLElement);
    expect(cells.getByText('Microsoft')).toBeTruthy();
    expect(cells.getByText('Office')).toBeTruthy();
    // A built-in type shows its meaning's label, never the code.
    expect(cells.getByTestId(`software-type-${title.id}`).textContent).toBe('Unidentified');
    fireEvent.click(within(screen.getByTestId('software-views')).getByText('Prohibited'));
    await waitFor(() => {
      expect(
        fake
          .find('GET', '/api/v1/software/titles')
          .some((call) => call.url.searchParams.get('view') === 'prohibited'),
      ).toBe(true);
    });
  });

  it('BID-045: a suite shows its members by name and replaces them with If-Match', async () => {
    const suite = {
      ...title,
      id: '01900000-0000-7000-8000-0000000d0009',
      name: 'Office',
      is_suite: true,
    };
    const word = {
      id: '01900000-0000-7000-8000-0000000d0010',
      name: 'Word',
      version_label: '2021',
    };
    window.history.pushState({}, '', '/software');
    const fake = softwareApi({
      'GET /api/v1/software/titles': { body: page([suite, title]) },
      [`GET /api/v1/software/titles/${suite.id}/members`]: { body: [word] },
      [`PUT /api/v1/software/titles/${suite.id}/members`]: { body: { ...suite, version: 3 } },
    });
    restore = fake.restore;
    render(<App />);
    await openTitles();
    expect(screen.queryByTestId(`software-members-${title.id}`)).toBeNull(); // not a suite
    fireEvent.click(await screen.findByTestId(`software-members-${suite.id}`));
    const dialog = await screen.findByTestId('suite-members');
    await waitFor(() => {
      expect(dialog.textContent).toContain('Word 2021');
    });
    expect(dialog.textContent).not.toContain(word.id);
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(fake.find('PUT', `/api/v1/software/titles/${suite.id}/members`)).toHaveLength(1);
    });
    const [sent] = fake.find('PUT', `/api/v1/software/titles/${suite.id}/members`);
    expect(sent?.headers.get('If-Match')).toBe('"2"');
    expect(sent?.body).toEqual({ member_ids: [word.id] });
  });

  it('adds a title with an Idempotency-Key', async () => {
    window.history.pushState({}, '', '/software');
    const fake = softwareApi({ 'POST /api/v1/software/titles': { status: 201, body: title } });
    restore = fake.restore;
    render(<App />);
    await openTitles();
    fireEvent.click(await screen.findByTestId('software-title-add'));
    fireEvent.change(await screen.findByTestId('software-title-name'), {
      target: { value: 'Visio' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/software/titles')).toHaveLength(1);
    });
    const [sent] = fake.find('POST', '/api/v1/software/titles');
    expect(sent?.body).toMatchObject({ name: 'Visio', is_suite: false });
    expect(sent?.headers.get('Idempotency-Key')).toMatch(/^[0-9a-f-]{36}$/);
  });

  it('changes only what was changed, with the version read (If-Match)', async () => {
    window.history.pushState({}, '', '/software');
    const fake = softwareApi({
      [`PATCH /api/v1/software/titles/${title.id}`]: { body: { ...title, version: 3 } },
    });
    restore = fake.restore;
    render(<App />);
    await openTitles();
    fireEvent.click(await screen.findByTestId(`software-title-${title.id}`));
    fireEvent.change(await screen.findByTestId('software-title-name'), {
      target: { value: 'Visio Professional' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(fake.find('PATCH', `/api/v1/software/titles/${title.id}`)).toHaveLength(1);
    });
    const [sent] = fake.find('PATCH', `/api/v1/software/titles/${title.id}`);
    expect(sent?.body).toEqual({ name: 'Visio Professional' });
    expect(sent?.headers.get('If-Match')).toBe('"2"');
  });

  it('merges one manufacturer into another with the merged one’s version', async () => {
    window.history.pushState({}, '', '/software');
    const fake = softwareApi({
      [`POST /api/v1/software/manufacturers/${microsoft.id}/merge`]: { body: { moved: 1 } },
    });
    restore = fake.restore;
    render(<App />);
    fireEvent.click(await screen.findByRole('tab', { name: 'Manufacturers' }));
    fireEvent.click(await screen.findByTestId(`software-manufacturer-merge-${msft.id}`));
    fireEvent.mouseDown(await screen.findByRole('combobox', { name: 'Merge into' }));
    const options = await screen.findAllByTitle('Microsoft');
    const option = options.find((el) => el.closest('.ant-select-dropdown') !== null);
    if (option === undefined) throw new Error('no Microsoft option in the merge picker');
    fireEvent.click(option);
    fireEvent.click(
      within(screen.getByTestId('software-merge-dialog')).getByRole('button', { name: 'Merge' }),
    );
    await waitFor(() => {
      expect(
        fake.find('POST', `/api/v1/software/manufacturers/${microsoft.id}/merge`),
      ).toHaveLength(1);
    });
    const [sent] = fake.find('POST', `/api/v1/software/manufacturers/${microsoft.id}/merge`);
    expect(sent?.body).toEqual({ merged_id: msft.id, merged_version: 4 });
  });

  it('shows no access without software.view', async () => {
    window.history.pushState({}, '', '/software');
    const fake = consoleApi({
      me: fakeSession(
        { roles: ['technician'] },
        { permissions: fakePermissions('technician').filter((p) => p.key !== 'software.view') },
      ),
    });
    restore = fake.restore;
    render(<App />);
    expect(await screen.findByText(/permission/i)).toBeTruthy();
    expect(screen.queryByTestId('software-page')).toBeNull();
  });
});
