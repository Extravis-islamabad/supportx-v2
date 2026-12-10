import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import {
  fakeIncident,
  fakeIncidentCatalogue,
  fakeIncidentTemplate,
  problem,
} from '@supportx/api-client/testing';

import { App } from '../../App';
import { clickAction } from '../../test/actions';
import { consoleApi } from '../../test/api';

// QA P5-01: an incident could gain a problem only by creating a new one from it.

const ITEM = fakeIncident();
const PATH = `/api/v1/incidents/${ITEM.id}`;
const PRB = '01900000-0000-7000-8000-00000000f007';
const LINK = `/api/v1/problems/${PRB}/incidents`;

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

describe('link an incident to a problem that exists', () => {
  it('links from the incident, and moves it from another problem only when asked', async () => {
    let tries = 0;
    const fake = consoleApi({
      routes: {
        'GET /api/v1/incidents/settings': { body: fakeIncidentCatalogue() },
        'GET /api/v1/incidents/templates': { body: [fakeIncidentTemplate()] },
        'GET /api/v1/incidents/categories': { body: [] },
        'GET /api/v1/organization/groups': { body: [] },
        'GET /api/v1/organization/sites': { body: [] },
        [`GET ${PATH}`]: { body: ITEM, headers: { ETag: '"1"' } },
        'GET /api/v1/problems/similar': {
          body: [
            {
              id: PRB,
              display_id: 'PRB-7',
              subject: 'VPN drops at night',
              status: 'open',
              status_category: 'open',
            },
          ],
        },
        [`POST ${LINK}`]: () => {
          tries += 1;
          return tries === 1
            ? {
                status: 409,
                body: problem(409, 'incident_has_problem', { params: { display_id: 'PRB-2' } }),
              }
            : { status: 201, body: {} };
        },
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', `/incidents/${ITEM.id}`);
    render(<App />);
    await screen.findByTestId('inc-properties');
    await clickAction('inc-op-link-problem');
    const dialog = await screen.findByTestId('inc-link-problem');
    const pick = within(dialog).getByRole('combobox');
    fireEvent.change(pick, { target: { value: 'VPN' } });
    fireEvent.click(await screen.findByText('PRB-7 VPN drops at night'));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Link' }));
    expect(
      (await screen.findAllByText('This incident is already linked to PRB-2. Move it to confirm.'))
        .length,
    ).toBeGreaterThan(0);
    const [moveHere] = await screen.findAllByRole('button', { name: 'Move here' });
    if (moveHere === undefined) throw new Error('no Move here button');
    fireEvent.click(moveHere);
    await waitFor(() => {
      expect(fake.find('POST', LINK)).toHaveLength(2);
    });
    expect(fake.find('POST', LINK).map((c) => (c.body as { move: boolean }).move)).toEqual([
      false,
      true,
    ]);
    expect((fake.find('POST', LINK)[0]?.body as { incident_id: string }).incident_id).toBe(ITEM.id);
  });
});
