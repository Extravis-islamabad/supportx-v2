import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { fakeIncident } from '@supportx/api-client/testing';

import { App } from '../../App';
import { consoleApi } from '../../test/api';

// QA 12-14 R5-UX-13 P3: a service request's panel values edit in place where the server allows
// (ADR-047: never a read-only, hidden or masked field), through the type's own PATCH.

const SR_ID = '01a1a2b3-0000-7000-8000-00000000c501';
const SITE_HQ = '01a1a2b3-0000-7000-8000-0000000051a1';
const SITE_DXB = '01a1a2b3-0000-7000-8000-0000000051a2';
const SITES = [
  { id: SITE_HQ, name: 'Islamabad HQ' },
  { id: SITE_DXB, name: 'Dubai office' },
];

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

function open(readOnly: string[] = []) {
  const request = {
    ...fakeIncident({ id: SR_ID, display_id: 'SR-1', subject: 'Laptop for Sara' }),
    type: 'service_request',
    catalog_item_id: null,
    site_id: SITE_HQ,
    read_only_fields: readOnly,
  };
  const path = `/api/v1/service-requests/${SR_ID}`;
  const fake = consoleApi({
    routes: {
      'GET /api/v1/organization/sites': { body: SITES },
      'GET /api/v1/organization/groups': { body: [] },
      [`GET ${path}`]: { body: request, headers: { ETag: `"${String(request.version)}"` } },
      [`GET ${path}/approvals`]: { body: { items: [], people: {} } },
      [`GET ${path}/tasks`]: { body: { items: [], done: 0, total: 0 } },
      [`PATCH ${path}`]: { body: { ...request, site_id: SITE_DXB, version: request.version + 1 } },
    },
  });
  restore = fake.restore;
  window.history.pushState({}, '', `/requests/${SR_ID}`);
  render(<App />);
  return { fake, request, path };
}

const selectorOf = (element: HTMLElement) =>
  element.querySelector('.ant-select-selector') ?? element;

describe('a service request edits its panel in place (R5-UX-13 P3)', () => {
  it('the site saves through the request PATCH with If-Match', async () => {
    const { fake, request, path } = open();
    const details = await screen.findByTestId('sr-details');
    fireEvent.click(await within(details).findByRole('button', { name: 'Edit Site' }));
    fireEvent.mouseDown(selectorOf(await screen.findByTestId('sr-panel-site-picker')));
    fireEvent.click(await screen.findByTitle('Dubai office'));
    fireEvent.click(screen.getByTestId('sr-panel-save-site_id'));
    await waitFor(() => {
      expect(fake.find('PATCH', path)).toHaveLength(1);
    });
    const call = fake.find('PATCH', path)[0];
    expect(call?.body).toMatchObject({ site_id: SITE_DXB });
    expect(call?.headers.get('If-Match')).toBe(`"${String(request.version)}"`);
  });

  it('a field the reader may not change (ADR-047) shows as it is, with no editor', async () => {
    open(['site_id']);
    const details = await screen.findByTestId('sr-details');
    await within(details).findByText('Islamabad HQ');
    expect(within(details).queryByRole('button', { name: 'Edit Site' })).toBeNull();
  });
});
