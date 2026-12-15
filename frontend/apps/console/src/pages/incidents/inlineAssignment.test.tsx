import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import {
  fakeIncident,
  fakeIncidentCatalogue,
  fakeIncidentTemplate,
} from '@supportx/api-client/testing';

import { App } from '../../App';
import { consoleApi } from '../../test/api';

// QA 12-14 R5-UX-13: the panel's Technician and Group edit in place, through the assign action
// (D-154, history and notices as from the dialog); only for whoever may assign.

const GROUP = '01a1a2b3-0000-7000-8000-00000000a001';
const TECH = '01a1a2b3-0000-7000-8000-0000000000e1';

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

function open(assign = true, extra: Record<string, { status?: number; body: unknown }> = {}) {
  const base = fakeIncident();
  const item = {
    ...base,
    group_id: GROUP,
    operations: base.operations.map((o) =>
      o.action === 'assign'
        ? { ...o, allowed: assign, reason: assign ? null : 'no_permission' }
        : o,
    ),
  };
  const path = `/api/v1/incidents/${item.id}`;
  const fake = consoleApi({
    routes: {
      'GET /api/v1/incidents/settings': { body: fakeIncidentCatalogue() },
      'GET /api/v1/incidents/templates': { body: [fakeIncidentTemplate()] },
      'GET /api/v1/incidents/categories': { body: [] },
      'GET /api/v1/organization/groups': { body: [{ id: GROUP, name: 'Network team' }] },
      'GET /api/v1/organization/sites': { body: [] },
      'GET /api/v1/incidents/assignees': {
        body: [
          {
            id: TECH,
            display_name: 'Tariq Technician',
            email: 'tariq@demo.test',
            open_count: 1,
            group_ids: [GROUP],
          },
        ],
      },
      [`GET ${path}`]: { body: item, headers: { ETag: `"${String(item.version)}"` } },
      [`GET ${path}/history`]: { body: { items: [], next_cursor: null, people: {} } },
      ...Object.fromEntries(
        Object.entries(extra).map(([key, value]) => [key.replace('{path}', path), value]),
      ),
    },
  });
  restore = fake.restore;
  window.history.pushState({}, '', `/incidents/${item.id}`);
  render(<App />);
  return { fake, item, path };
}

const selectorOf = (element: HTMLElement) =>
  element.querySelector('.ant-select-selector') ?? element;

describe('the incident panel assigns in place (R5-UX-13)', () => {
  it('the technician saves through the assign action, with If-Match and the group kept', async () => {
    const { fake, item, path } = open();
    const card = await screen.findByTestId('inc-panel-assignment');
    fireEvent.click(await within(card).findByRole('button', { name: 'Edit Technician' }));
    fireEvent.mouseDown(selectorOf(await screen.findByTestId('inc-panel-technician-picker')));
    const option = await waitFor(() => {
      const found = document.querySelector<HTMLElement>(
        `.ant-select-item-option[title*="Tariq Technician"], .ant-select-item-option`,
      );
      if (found === null) throw new Error('no option');
      return found;
    });
    fireEvent.click(option);
    fireEvent.click(screen.getByTestId('inc-panel-save-technician_id'));
    await waitFor(() => {
      expect(fake.find('POST', `${path}/assign`)).toHaveLength(1);
    });
    const call = fake.find('POST', `${path}/assign`)[0];
    expect(call?.body).toMatchObject({ group_id: GROUP, technician_id: TECH });
    expect(call?.headers.get('If-Match')).toBe(`"${String(item.version)}"`);
  });

  it('the group opens the assign dialog (a move needs a reason and may hand it over)', async () => {
    open();
    const card = await screen.findByTestId('inc-panel-assignment');
    fireEvent.click(await within(card).findByRole('button', { name: 'Edit Group' }));
    expect(await screen.findByRole('dialog')).toBeTruthy();
  });

  it('without the right to assign, neither value offers an editor', async () => {
    open(false);
    const card = await screen.findByTestId('inc-panel-assignment');
    await within(card).findByText('Network team');
    expect(within(card).queryByRole('button', { name: 'Edit Technician' })).toBeNull();
    expect(within(card).queryByRole('button', { name: 'Edit Group' })).toBeNull();
  });

  it('a hand-over out of reach asks in the dialog; the inline editor never says "Saved"', async () => {
    const { fake, path } = open(true, {
      'POST {path}/assign': {
        status: 409,
        body: {
          type: 'about:blank',
          title: 'Conflict',
          status: 409,
          code: 'would_lose_access',
          message_key: 'errors.would_lose_access',
          params: {},
        },
      },
    });
    const card = await screen.findByTestId('inc-panel-assignment');
    fireEvent.click(await within(card).findByRole('button', { name: 'Edit Technician' }));
    fireEvent.mouseDown(selectorOf(await screen.findByTestId('inc-panel-technician-picker')));
    const option = await waitFor(() => {
      const found = document.querySelector<HTMLElement>('.ant-select-item-option');
      if (found === null) throw new Error('no option');
      return found;
    });
    fireEvent.click(option);
    fireEvent.click(screen.getByTestId('inc-panel-save-technician_id'));
    await waitFor(() => {
      expect(fake.find('POST', `${path}/assign`)).toHaveLength(1);
    });
    expect(await screen.findByRole('dialog')).toBeTruthy();
    expect(screen.queryByText('Saved.')).toBeNull();
  });
});
