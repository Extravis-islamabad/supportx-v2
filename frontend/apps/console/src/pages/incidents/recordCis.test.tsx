import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, describe, expect, it } from 'vitest';

import { MemoryRouter } from 'react-router';
import { fakeApi } from '@supportx/api-client/testing';
import { AppearanceProvider, createQueryClient, ErrorReporterProvider } from '@supportx/ui';

import { ChangeImpactPanel, RecordCis } from './RecordCis';

// REQ-INC-015, unproven REQ-PRB-006, unproven REQ-CHG-080: a record's CIs (a hidden one never named), linked and
// unlinked; REQ-CHG-082 (R1): the change's impact by direction and depth, hidden CIs as
// placeholders.

const CHG = '01a1a2b3-0000-7000-8000-0000000c0001';
const PRB = '01a1a2b3-0000-7000-8000-0000000b0001';
const LINKED = {
  id: 'l-1',
  ci_id: 'ci-1',
  display_id: 'CI-1',
  name: 'Orders db',
  type_label_key: null,
  type_names: {},
  state_category: null,
  gone: false,
  hidden: false,
  at_creation: false,
  source: 'ui',
  version: 2,
};
const HIDDEN = { ...LINKED, id: 'l-2', ci_id: 'ci-2', display_id: null, name: null, hidden: true };

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

function show(ui: ReactNode) {
  const client = createQueryClient();
  render(
    <QueryClientProvider client={client}>
      <AppearanceProvider initialLocale="en">
        <ErrorReporterProvider>
          <MemoryRouter>{ui}</MemoryRouter>
        </ErrorReporterProvider>
      </AppearanceProvider>
    </QueryClientProvider>,
  );
}

describe("a record's configuration items", () => {
  // unproven REQ-CHG-080: The cited test only links/unlinks CIs on a change. No test of the
  //   asset/CI open/total changes counter, its live increment (AC1) or the open-to-total move on
  //   close (AC2).
  // unproven REQ-PRB-006: Cited test covers CIs on a change, not assets on a problem. No test of
  //   the problem appearing on the asset page with a live counter (AC1), the asset picker by
  //   name/tag/serial (AC2), or removal history on both records (AC3).
  it('lists them (a hidden one unnamed), links by the picker and unlinks with If-Match', async () => {
    const fake = fakeApi({
      [`GET /api/v1/changes/${CHG}/cis`]: { body: { items: [LINKED, HIDDEN] } },
      'GET /api/v1/cmdb/cis/picker': {
        body: { items: [{ id: 'ci-3', display_id: 'CI-3', name: 'Shop app' }] },
      },
      [`POST /api/v1/changes/${CHG}/cis`]: { status: 201, body: { items: [LINKED, HIDDEN] } },
      [`DELETE /api/v1/changes/${CHG}/cis/l-1`]: { status: 204 },
    });
    restore = fake.restore;
    show(<RecordCis base="changes" recordId={CHG} canEdit />);
    expect(await screen.findByText('CI-1 · Orders db')).toBeDefined();
    expect(screen.getByText('A configuration item you cannot see')).toBeDefined();
    fireEvent.click(screen.getByTestId('changes-cis-open'));
    fireEvent.mouseDown(screen.getByRole('combobox'));
    fireEvent.click(await screen.findByText('CI-3 · Shop app'));
    fireEvent.click(screen.getByTestId('changes-cis-link'));
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/changes/${CHG}/cis`)).toHaveLength(1);
    });
    expect(fake.find('POST', `/api/v1/changes/${CHG}/cis`)[0]?.body).toEqual({
      ci_ids: ['ci-3'],
    });
    fireEvent.click(screen.getByTestId('record-ci-remove-ci-1'));
    await waitFor(() => {
      expect(fake.find('DELETE', `/api/v1/changes/${CHG}/cis/l-1`)).toHaveLength(1);
    });
    expect(fake.find('DELETE', `/api/v1/changes/${CHG}/cis/l-1`)[0]?.headers.get('If-Match')).toBe(
      '"2"',
    );
  });
});

describe("a problem's impact from the CMDB (REQ-PRB-007)", () => {
  it('shows the services, a hidden item unnamed, and the open records on the items', async () => {
    const fake = fakeApi({
      [`GET /api/v1/problems/${PRB}/ci-impact`]: {
        body: {
          direction: 'down',
          depth: 3,
          starts: [
            {
              key: 'ci-1',
              depth: 0,
              via: null,
              visible: true,
              display_id: 'CI-1',
              name: 'Mail server',
              type_names: {},
            },
          ],
          cis: [{ key: 'r1', depth: 1, via: 'ci-1', visible: false, type_names: {} }],
          services: [{ id: 's-1', name: 'Email' }],
          restricted: 1,
          affected_users: null,
          affected_users_partial: false,
          affected_users_reason: 'no_subscribers',
          truncated: false,
          as_of: '2026-12-09T09:00:00Z',
          records: [
            {
              ci_key: 'ci-1',
              id: 'inc-1',
              display_id: 'INC-42',
              type: 'incident',
              subject: 'Mail is slow',
              status: 'open',
            },
            {
              ci_key: 'ci-1',
              id: 'chg-1',
              display_id: 'CHG-7',
              type: 'change',
              subject: 'Patch the mail server',
              status: 'scheduled',
            },
          ],
          records_more: false,
        },
      },
    });
    restore = fake.restore;
    show(<ChangeImpactPanel base="problems" recordId={PRB} />);
    // AC1: the business service on top of the server.
    expect(await screen.findByText('Email')).toBeDefined();
    // AC3: an item the reader may not see is there, unnamed.
    expect(screen.getByText('A configuration item you cannot see')).toBeDefined();
    // AC2: open incidents (and changes) on the items, by display ID, each opening its record.
    const records = screen.getByTestId('change-impact-records');
    expect(within(records).getByText('INC-42').closest('a')?.getAttribute('href')).toBe(
      '/incidents/inc-1',
    );
    expect(within(records).getByText('CHG-7').closest('a')?.getAttribute('href')).toBe(
      '/changes/chg-1',
    );
    expect(fake.find('GET', `/api/v1/changes/${PRB}/impact`)).toHaveLength(0);
  });
});

describe("a change's impact (REQ-CHG-082)", () => {
  it('shows services and CIs (hidden as placeholders), and asks again by direction', async () => {
    const fake = fakeApi({
      [`GET /api/v1/changes/${CHG}/impact`]: ({ url }) => ({
        body: {
          direction: url.searchParams.get('direction') ?? 'down',
          depth: Number(url.searchParams.get('depth') ?? 3),
          starts: [
            {
              key: 'ci-1',
              depth: 0,
              via: null,
              visible: true,
              display_id: 'CI-1',
              name: 'Orders db',
              type_names: {},
            },
          ],
          cis: [
            {
              key: 'ci-4',
              depth: 1,
              via: 'ci-1',
              visible: true,
              display_id: 'CI-4',
              name: 'Shop',
              type_names: {},
            },
            { key: 'r1', depth: 2, via: 'ci-4', visible: false, type_names: {} },
          ],
          services: [{ id: 's-1', name: 'Online shop' }],
          restricted: 1,
          affected_users: 120,
          affected_users_partial: true,
          affected_users_reason: null,
          truncated: false,
          as_of: '2026-12-04T09:00:00Z',
          records: [],
          records_more: false,
        },
      }),
    });
    restore = fake.restore;
    show(<ChangeImpactPanel recordId={CHG} />);
    expect(await screen.findByText('Online shop')).toBeDefined();
    expect(screen.getByText('CI-4 · Shop')).toBeDefined();
    expect(screen.getByText('A configuration item you cannot see')).toBeDefined();
    expect(screen.getByTestId('change-impact-users').textContent).toBe(
      'Affected people: 120 (of the services you can see)',
    );
    fireEvent.click(screen.getByText('What it relies on'));
    await waitFor(() => {
      const asked = fake.find('GET', `/api/v1/changes/${CHG}/impact`);
      expect(asked.at(-1)?.url.searchParams.get('direction')).toBe('up');
    });
  });
});
