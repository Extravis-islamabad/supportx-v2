import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { afterEach, describe, expect, it } from 'vitest';

import { fakePermissions, fakeSession } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';

import { App } from '../../../App';
import { consoleApi } from '../../../test/api';
import { mergeChoices } from './importReview';

// BID-047 (D-246): the rows an import held for a person to decide. The reason and values are
// words under their labels, a merge goes only where the server allows it, money hidden by the
// server is said to be hidden, and only a person who manages assets decides.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

const RUN = '01900000-0000-7000-8000-00000000b001';
const ROW = '01900000-0000-7000-8000-00000000b002';
const HIDDEN_ROW = '01900000-0000-7000-8000-00000000b003';
const ALPHA = '01900000-0000-7000-8000-00000000b0a1';
const BETA = '01900000-0000-7000-8000-00000000b0b1';
const PAGE = `/admin/import-sources/runs/${RUN}/review`;
const ROWS = `/api/v1/imports/runs/${RUN}/rows`;

const grant = (key: string) => ({
  key,
  scope: 'all' as const,
  scopes: ['all' as const],
  conditional: false,
});
const MANAGER = fakeSession(
  { roles: ['tenant_admin'] },
  {
    permissions: [
      ...fakePermissions('tenant_admin'),
      grant('discovery.view'),
      grant('assets.manage'),
    ],
  },
);
// Reads the run (discovery.view, assets.view) but doesn't manage assets: the technician role
// holds assets.manage, so this reader has only the two grants.
const VIEWER = fakeSession(
  { roles: ['technician'] },
  { permissions: [grant('discovery.view'), grant('assets.view')] },
);

const run = {
  id: RUN,
  target: 'assets.asset',
  trigger: 'schedule',
  source_kind: 'rest',
  mode: 'add_update',
  match_key: 'serial_number',
  mapping: ['name', 'serial_number'],
  dry_run: false,
  status: 'done',
  file_name: null,
  file_id: null,
  total: 4,
  processed: 4,
  created_count: 2,
  updated_count: 0,
  unchanged_count: 0,
  skipped_count: 0,
  failed_count: 0,
  needs_review_count: 2,
  awaiting_review_count: 2,
  failure: null,
  failure_row: null,
  actor_id: '01900000-0000-7000-8000-00000000b0ff',
  created_at: '2026-12-29T09:00:00Z',
  finished_at: '2026-12-29T09:01:00Z',
  version: 5,
};

const conflict = {
  id: ROW,
  row_number: 4,
  outcome: 'needs_review',
  state: 'open',
  record_id: null,
  problems: [{ field: 'serial_number', code: 'import_review_serial_name_conflict', params: {} }],
  review: {
    values: { name: 'Beta laptop', serial_number: 'SN-A' },
    candidates: [
      { role: 'serial', id: ALPHA, tag: 'AST-1' },
      { role: 'name', id: BETA, tag: 'AST-2' },
    ],
  },
  version: 3,
};

const hidden = {
  id: HIDDEN_ROW,
  row_number: 5,
  outcome: 'needs_review',
  state: 'open',
  record_id: null,
  problems: [{ field: 'serial_number', code: 'import_review_no_serial', params: {} }],
  review: {
    values: { name: 'Priced laptop' },
    hidden: ['purchase_price'],
    candidates: [{ role: 'name', id: null, tag: null, hidden: true }],
  },
  version: 1,
};

function api(me = MANAGER, extra: Record<string, unknown> = {}) {
  const fake = consoleApi({
    me,
    routes: {
      [`GET /api/v1/imports/runs/${RUN}`]: { body: run },
      [`GET ${ROWS}`]: { body: { items: [conflict, hidden], next_cursor: null, has_more: false } },
      ...(extra as Record<string, never>),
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

describe('console: rows to review', () => {
  it('a serial conflict merges only into the asset holding the serial', () => {
    expect(mergeChoices(conflict.review.candidates).map((c) => c.id)).toEqual([ALPHA]);
    expect(mergeChoices(hidden.review.candidates)).toEqual([]);
  });

  it('shows why, the values in words and how many remain; a merge sends If-Match', async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = api(MANAGER, {
      [`POST ${ROWS}/${ROW}/decision`]: { body: { ...conflict, state: 'merged', version: 4 } },
    });
    window.history.pushState({}, '', PAGE);
    render(<Shown />);
    const table = await screen.findByTestId('import-review-rows');
    await waitFor(() => {
      expect(table.textContent).toContain(
        'The serial matches one asset but the name matches another',
      );
    });
    expect(table.textContent).toContain('Serial number: SN-A');
    expect(table.textContent).toContain('Holds this serial');
    expect(table.textContent).not.toContain('import_review_serial_name_conflict');
    expect((await screen.findByTestId('import-review-left')).textContent).toBe('2 left to decide');
    const decide = screen.getByTestId('import-review-decide-4');
    // One allowed target, so it is chosen already.
    fireEvent.click(within(decide).getByTestId('import-review-merge'));
    await waitFor(() => {
      expect(fake.find('POST', `${ROWS}/${ROW}/decision`)).toHaveLength(1);
    });
    const [sent] = fake.find('POST', `${ROWS}/${ROW}/decision`);
    expect(sent?.body).toEqual({ decision: 'merge', merge_into: ALPHA });
    expect(sent?.headers.get('If-Match')).toBe('"3"');
  });

  it('money the server hid is said to be hidden, as is an asset the reader cannot view', async () => {
    setDefaultClientFactory(inertClientFactory);
    api();
    window.history.pushState({}, '', PAGE);
    render(<Shown />);
    const decide = await screen.findByTestId('import-review-decide-5');
    const row = decide.closest('tr');
    if (row === null) throw new Error('no row');
    expect(within(row).getByTestId('import-review-hidden').textContent).toBe(
      "Costs are hidden: you can't see asset money.",
    );
    expect(row.textContent).toContain("an asset you can't view");
    // Nothing to merge into: only add as new or leave out.
    expect(within(decide).queryByTestId('import-review-merge')).toBeNull();
  });

  it('a decision someone else made first reads as words', async () => {
    setDefaultClientFactory(inertClientFactory);
    api(MANAGER, {
      [`POST ${ROWS}/${ROW}/decision`]: {
        status: 409,
        body: {
          type: 'about:blank',
          title: 'Conflict',
          status: 409,
          code: 'import_row_decided',
          message_key: 'errors.import_row_decided',
          params: {},
        },
      },
    });
    window.history.pushState({}, '', PAGE);
    render(<Shown />);
    const decide = await screen.findByTestId('import-review-decide-4');
    fireEvent.click(within(decide).getByTestId('import-review-reject'));
    expect((await screen.findByTestId('import-review-problem')).textContent).toBe(
      'Someone has already decided this row.',
    );
  });

  it('without the right to manage assets the rows are read only', async () => {
    setDefaultClientFactory(inertClientFactory);
    api(VIEWER);
    window.history.pushState({}, '', PAGE);
    render(<Shown />);
    const table = await screen.findByTestId('import-review-rows');
    await waitFor(() => {
      expect(table.textContent).toContain('Beta laptop');
    });
    expect(screen.getByText('Deciding rows needs the right to manage assets.')).toBeTruthy();
    expect(screen.queryByTestId('import-review-accept')).toBeNull();
    expect(table.textContent).toContain('To decide');
  });
});
