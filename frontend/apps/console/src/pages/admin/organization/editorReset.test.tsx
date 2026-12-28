import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { fakeSession, type FakeRoute } from '@supportx/api-client/testing';

import { App } from '../../../App';
import { consoleApi } from '../../../test/api';

// VMQA-45 (High, demo path): open one unit, close it, open another, and the drawer showed the
// first one's name (and a group's lead) over the second one's members; a save would have written
// them into it. Each opening now shows its own record, and Add shows an empty form.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

const site = (id: string, name: string, region: string | null) => ({
  id,
  name,
  description: null,
  region,
  time_zone: 'Asia/Karachi',
  calendar_id: null,
  member_ids: [],
  disabled: false,
  version: 1,
});

const group = (id: string, name: string, email: string | null, lead: string | null = null) => ({
  id,
  name,
  description: null,
  desk_id: null,
  disabled: false,
  email,
  lead_id: lead,
  member_ids: [],
  sender_name: null,
  site_ids: [],
  version: 1,
});

const department = (id: string, name: string, code: string | null, head: string | null = null) => ({
  id,
  name,
  code,
  site_id: null,
  head_id: head,
  parent_id: null,
  description: null,
  disabled: false,
  version: 1,
});

function start(path: string, routes: Record<string, FakeRoute>) {
  const fake = consoleApi({
    me: fakeSession({ roles: ['tenant_admin'] }),
    routes: {
      'GET /api/v1/organization/sites': { body: [] },
      'GET /api/v1/organization/departments': { body: [] },
      'GET /api/v1/organization/groups': { body: [] },
      ...routes,
    },
  });
  restore = fake.restore;
  window.history.pushState({}, '', path);
  render(<App />);
}

function input(editor: HTMLElement, label: string): HTMLInputElement {
  const item = within(editor).getByText(label, { selector: 'label' }).closest('.ant-form-item');
  const found = item?.querySelector('input');
  if (found == null) throw new Error(`no ${label} input`);
  return found;
}

/** The person a person select shows, or null when it shows nobody (the field VMQA-45 saw). */
function chosenPerson(editor: HTMLElement, name: string): string | null {
  const select = within(editor).getByTestId(`unit-${name}`).closest('.ant-select');
  return select?.querySelector('.ant-select-selection-item')?.textContent ?? null;
}

async function closeEditor(kind: string) {
  const editor = screen.getByTestId(`${kind}-editor`);
  const x = (editor.closest('.ant-drawer') ?? editor).querySelector<HTMLButtonElement>(
    '.ant-drawer-close',
  );
  if (x === null) throw new Error('no close button');
  fireEvent.click(x);
  await waitFor(() => {
    expect(screen.queryByTestId(`${kind}-editor`)).toBeNull();
  });
}

async function open(kind: string, name: string): Promise<HTMLElement> {
  fireEvent.click(await within(await screen.findByTestId(`${kind}-table`)).findByText(name));
  return screen.findByTestId(`${kind}-editor`);
}

describe('Admin › Organisation › opening one unit after another (VMQA-45)', () => {
  it('a group shows its own name and email, never the one opened before', async () => {
    start('/admin/organization/groups', {
      'GET /api/v1/organization/groups': {
        body: [
          group('g-1', 'Network desk', 'net@x.test', 'u-lead'),
          group('g-2', 'Server and cloud', null),
        ],
      },
    });
    let editor = await open('groups', 'Network desk');
    expect(input(editor, 'Name').value).toBe('Network desk');
    expect(chosenPerson(editor, 'lead_id')).not.toBeNull();
    await closeEditor('groups');
    editor = await open('groups', 'Server and cloud');
    expect(input(editor, 'Name').value).toBe('Server and cloud');
    expect(input(editor, 'Email address').value).toBe('');
    expect(chosenPerson(editor, 'lead_id')).toBeNull(); // no lead carried over from A
  });

  it('a site, then another site, then Add: each its own values, Add empty', async () => {
    start('/admin/organization/sites', {
      'GET /api/v1/organization/sites': {
        body: [site('s-1', 'Lahore lab', 'Punjab'), site('s-2', 'Karachi office', null)],
      },
    });
    let editor = await open('sites', 'Lahore lab');
    expect(input(editor, 'Region').value).toBe('Punjab');
    await closeEditor('sites');
    editor = await open('sites', 'Karachi office');
    expect(input(editor, 'Name').value).toBe('Karachi office');
    expect(input(editor, 'Region').value).toBe('');
    await closeEditor('sites');
    fireEvent.click(screen.getByRole('button', { name: /Add site/ }));
    editor = await screen.findByTestId('sites-editor');
    expect(input(editor, 'Name').value).toBe('');
    expect(input(editor, 'Region').value).toBe('');
  });

  it('the same group opened again shows its own values again', async () => {
    start('/admin/organization/groups', {
      'GET /api/v1/organization/groups': {
        body: [group('g-1', 'Network desk', 'net@x.test'), group('g-2', 'Server and cloud', null)],
      },
    });
    await open('groups', 'Network desk');
    await closeEditor('groups');
    const editor = await open('groups', 'Network desk');
    expect(input(editor, 'Name').value).toBe('Network desk');
    expect(input(editor, 'Email address').value).toBe('net@x.test');
  });

  it('a department shows its own code after another one', async () => {
    start('/admin/organization/departments', {
      'GET /api/v1/organization/departments': {
        body: [department('d-1', 'Finance', 'FIN', 'u-head'), department('d-2', 'Legal', null)],
      },
    });
    let editor = await open('departments', 'Finance');
    expect(chosenPerson(editor, 'head_id')).not.toBeNull();
    await closeEditor('departments');
    editor = await open('departments', 'Legal');
    expect(input(editor, 'Name').value).toBe('Legal');
    expect(input(editor, 'Code').value).toBe('');
    expect(chosenPerson(editor, 'head_id')).toBeNull(); // no head carried over from Finance
  });
});
