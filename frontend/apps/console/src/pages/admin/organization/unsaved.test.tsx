import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { fakeSession } from '@supportx/api-client/testing';

import { App } from '../../../App';
import { consoleApi } from '../../../test/api';

// QA P1-03 (Major): closing an edit drawer with unsaved input asked nothing, and the next opening
// showed the unsaved value as if it were saved. Now: "Discard your changes?" first, and a
// reopened drawer shows the saved values.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

const SITE = {
  id: 's-1',
  name: 'Lahore lab',
  description: null,
  region: null,
  time_zone: 'Asia/Karachi',
  calendar_id: null,
  member_ids: [],
  disabled: false,
  version: 1,
};

async function openSite() {
  const fake = consoleApi({
    me: fakeSession({ roles: ['tenant_admin'] }),
    routes: {
      'GET /api/v1/organization/sites': { body: [SITE] },
      'GET /api/v1/organization/departments': { body: [] },
      'GET /api/v1/organization/groups': { body: [] },
    },
  });
  restore = fake.restore;
  window.history.pushState({}, '', '/admin/organization/sites');
  render(<App />);
  fireEvent.click(await within(await screen.findByTestId('sites-table')).findByText('Lahore lab'));
  return screen.findByTestId('sites-editor');
}

function regionOf(editor: HTMLElement): HTMLInputElement {
  const item = within(editor).getByText('Region').closest('.ant-form-item');
  const input = item?.querySelector('input');
  if (input == null) throw new Error('no Region input');
  return input;
}

function closeWithX(editor: HTMLElement) {
  const drawer = editor.closest('.ant-drawer') ?? editor;
  const x = drawer.querySelector<HTMLButtonElement>('.ant-drawer-close');
  if (x === null) throw new Error('no close button');
  fireEvent.click(x);
}

describe('Admin › Organisation › an edit drawer with unsaved input (QA P1-03)', () => {
  it('asks before closing, and a reopened drawer shows the saved value', async () => {
    let editor = await openSite();
    fireEvent.change(regionOf(editor), { target: { value: 'Punjab' } });
    closeWithX(editor);
    expect((await screen.findAllByText('Discard your changes?')).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('button', { name: 'Discard' }));
    await waitFor(() => {
      expect(screen.queryByTestId('sites-editor')).toBeNull();
    });
    fireEvent.click(within(screen.getByTestId('sites-table')).getByText('Lahore lab'));
    editor = await screen.findByTestId('sites-editor');
    expect(regionOf(editor).value).toBe(''); // the saved value, not the discarded one
  });

  it('closes at once when nothing was changed', async () => {
    const editor = await openSite();
    closeWithX(editor);
    await waitFor(() => {
      expect(screen.queryByTestId('sites-editor')).toBeNull();
    });
    expect(screen.queryAllByText('Discard your changes?')).toHaveLength(0);
  });

  it('keep editing leaves the input as typed', async () => {
    const editor = await openSite();
    fireEvent.change(regionOf(editor), { target: { value: 'Punjab' } });
    closeWithX(editor);
    fireEvent.click(await screen.findByRole('button', { name: 'Keep editing' }));
    expect(regionOf(screen.getByTestId('sites-editor')).value).toBe('Punjab');
  });
});
