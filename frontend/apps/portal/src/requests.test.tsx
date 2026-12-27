import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { PortalIncident, PortalPanel } from '@supportx/api-client';
import { fakeApi, fakeEntitlements, fakeSession } from '@supportx/api-client/testing';

import { App } from './App';

// WP-028: My requests, one request, and Report an issue, as a requester sees them.

const ID = '01a1a2b3-0000-7000-8000-000000000001';

function portalIncident(over: Partial<PortalIncident> = {}): PortalIncident {
  return {
    id: ID,
    display_id: 'INC-42',
    subject: 'Printer jams on tray 2',
    portal_status: 'in_progress',
    reach: 'own',
    late: false,
    requester_id: '01a1a2b3-0000-7000-8000-0000000000aa',
    created_at: '2026-11-03T09:00:00Z',
    updated_at: '2026-11-03T10:00:00Z',
    version: 3,
    description: '<p>It jams every time.</p>',
    ...over,
  };
}

const BASE = {
  'GET /api/v1/auth/me': { body: fakeSession({ user_type: 'requester', roles: ['requester'] }) },
  'GET /api/v1/entitlements': { body: fakeEntitlements() },
  'GET /api/v1/announcements/feed': { body: { items: [], next_change_in_seconds: null } },
};

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

describe('portal: my requests', () => {
  it('lists the person’s own requests with the plain status, open first', async () => {
    window.history.pushState({}, '', '/requests');
    const fake = fakeApi({
      ...BASE,
      'GET /api/v1/portal/incidents': {
        body: { items: [portalIncident()], next_cursor: null, has_more: false },
      },
    });
    restore = fake.restore;
    render(<App />);
    const row = await screen.findByTestId('portal-request-INC-42');
    expect(within(row).getByText('Printer jams on tray 2')).toBeDefined();
    expect(within(row).getByTestId('portal-status').textContent).toBe('In progress');
    expect(fake.find('GET', '/api/v1/portal/incidents')[0]?.url.searchParams.get('state')).toBe(
      'open',
    );
    // own reach only: no "whose requests" filter to choose from
    expect(screen.queryByTestId('portal-requests-reach')).toBeNull();
  });

  it('shows the reach filter when the person sees wider than their own', async () => {
    window.history.pushState({}, '', '/requests');
    const fake = fakeApi({
      ...BASE,
      'GET /api/v1/portal/incidents': {
        body: {
          items: [portalIncident({ reach: 'reports', display_id: 'INC-43' })],
          next_cursor: null,
          has_more: false,
        },
      },
    });
    restore = fake.restore;
    render(<App />);
    const row = await screen.findByTestId('portal-request-INC-43');
    expect(within(row).getByText(/My direct reports/)).toBeDefined();
    expect(screen.getByTestId('portal-requests-reach')).toBeDefined();
  });
});

/** A screen `width` px wide, as antd's breakpoints measure it. */
function screenOf(width: number) {
  vi.stubGlobal('matchMedia', (query: string) => {
    const min = /min-width:\s*([\d.]+)px/.exec(query);
    const max = /max-width:\s*([\d.]+)px/.exec(query);
    const matches =
      (min === null || width >= Number(min[1])) && (max === null || width <= Number(max[1]));
    return {
      matches,
      media: query,
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    };
  });
}

describe('portal: my requests on a wide screen (R-07)', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('is a table: status, expected by (late in words), who has it, last updated', async () => {
    screenOf(1440);
    window.history.pushState({}, '', '/requests');
    const fake = fakeApi({
      ...BASE,
      'GET /api/v1/portal/incidents': {
        body: {
          items: [
            portalIncident({
              resolution_due_at: '2026-11-03T12:00:00Z',
              late: true,
              technician: 'Nadia Iqbal',
            }),
            portalIncident({
              id: '01a1a2b3-0000-7000-8000-000000000002',
              display_id: 'INC-43',
              subject: 'Mouse missing',
              resolution_due_at: null,
              technician: null,
            }),
          ],
          next_cursor: null,
          has_more: false,
        },
      },
    });
    restore = fake.restore;
    render(<App />);
    // antd measures the screen after the first paint: the table follows at once.
    await waitFor(() => {
      expect(screen.getByTestId('portal-requests').querySelector('table')).not.toBeNull();
    });
    const table = screen.getByTestId('portal-requests');
    const headers = [...table.querySelectorAll('th')].map((th) => th.textContent);
    expect(headers).toEqual(['Request', 'Status', 'Expected by', 'Assigned to', 'Last updated']);
    const late = screen.getByTestId('portal-request-INC-42');
    expect(within(late).getByText('Nadia Iqbal')).toBeDefined();
    expect(within(late).getByTestId('portal-request-INC-42-late')).toBeDefined(); // never "overdue by"
    const fresh = screen.getByTestId('portal-request-INC-43');
    expect(within(fresh).getByText('Not assigned yet')).toBeDefined();
  });
});

describe('portal: one request', () => {
  it('a resolved request asks the requester to confirm the fix', async () => {
    window.history.pushState({}, '', `/requests/${ID}`);
    const resolved = portalIncident({ portal_status: 'resolved', resolution: '<p>Reset done</p>' });
    const fake = fakeApi({
      ...BASE,
      [`GET /api/v1/portal/incidents/${ID}`]: { body: resolved },
      [`GET /api/v1/portal/incidents/${ID}/conversation`]: {
        body: {
          items: [
            {
              id: 'e1',
              kind: 'reply',
              body: '<p>Restart it please.</p>',
              created_at: '2026-11-03T09:30:00Z',
              author_name: 'Sam Tech',
              by_you: false,
            },
          ],
        },
      },
      [`POST /api/v1/portal/incidents/${ID}/resolution/confirm`]: {
        body: portalIncident({ portal_status: 'closed' }),
      },
    });
    restore = fake.restore;
    render(<App />);
    expect((await screen.findByTestId('portal-fix-text')).textContent).toContain('Reset done');
    expect(await screen.findByText('Sam Tech')).toBeDefined();
    fireEvent.click(screen.getByTestId('portal-fix-confirm'));
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/portal/incidents/${ID}/resolution/confirm`)).toHaveLength(
        1,
      );
    });
    await waitFor(() => {
      expect(screen.queryByTestId('portal-fix')).toBeNull();
    });
  });

  it('a request out of reach reads as not found, in words', async () => {
    window.history.pushState({}, '', `/requests/${ID}`);
    const fake = fakeApi({ ...BASE });
    restore = fake.restore;
    render(<App />);
    expect(await screen.findByText(/does not exist or is not yours to see/)).toBeDefined();
  });
});

describe('portal: report an issue', () => {
  it('sends the subject once, with the form and a key, and opens the new request', async () => {
    window.history.pushState({}, '', '/requests/new');
    const fake = fakeApi({
      ...BASE,
      'GET /api/v1/portal/incidents/templates': {
        body: [
          {
            id: 't1',
            code: 'standard',
            labels: null,
            description: null,
            is_default: true,
            fields: [{ name: 'subject', required: true }],
          },
        ],
      },
      'POST /api/v1/portal/incidents': {
        status: 201,
        body: portalIncident({ portal_status: 'received' }),
      },
      [`GET /api/v1/portal/incidents/${ID}`]: {
        body: portalIncident({ portal_status: 'received' }),
      },
      [`GET /api/v1/portal/incidents/${ID}/conversation`]: { body: { items: [] } },
    });
    restore = fake.restore;
    render(<App />);
    const send = await screen.findByTestId('portal-report-send');
    expect((send as HTMLButtonElement).disabled).toBe(true);
    // QA10V-08: never a silent dead button; Cancel before Send in the footer bar.
    expect(screen.getByTestId('portal-report-why').textContent).toBe(
      'Give the issue a subject to send it.',
    );
    expect(send.getAttribute('aria-describedby')).toBe('portal-report-why');
    const cancel = screen.getByTestId('portal-report-cancel');
    expect(cancel.compareDocumentPosition(send) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    fireEvent.change(screen.getByTestId('portal-report-subject'), {
      target: { value: '  Laptop will not start ' },
    });
    expect(screen.queryByTestId('portal-report-why')).toBeNull();
    fireEvent.click(send);
    await waitFor(() => {
      expect(window.location.pathname).toBe(`/requests/${ID}`);
    });
    const [sent] = fake.find('POST', '/api/v1/portal/incidents');
    expect(sent?.body).toEqual({ template_id: 't1', subject: 'Laptop will not start' });
    expect(sent?.headers.get('Idempotency-Key')).toBeTruthy();
    expect((await screen.findByTestId('portal-request-id')).textContent).toBe('INC-42');
  });

  it('reports for someone else picked from the people in scope (WP-030, REQ-SR-011)', async () => {
    window.history.pushState({}, '', '/requests/new');
    const COLLEAGUE = '01a1a2b3-0000-7000-8000-00000000e001';
    const fake = fakeApi({
      ...BASE,
      'GET /api/v1/portal/incidents/templates': {
        body: [
          {
            id: 't1',
            code: 'standard',
            labels: null,
            description: null,
            is_default: true,
            fields: [{ name: 'subject', required: true }],
          },
        ],
      },
      'GET /api/v1/portal/incidents/on-behalf-people': {
        body: [{ id: COLLEAGUE, display_name: 'Sara Colleague' }],
      },
      'POST /api/v1/portal/incidents': { status: 201, body: portalIncident() },
      [`GET /api/v1/portal/incidents/${ID}`]: { body: portalIncident() },
      [`GET /api/v1/portal/incidents/${ID}/conversation`]: { body: { items: [] } },
    });
    restore = fake.restore;
    render(<App />);
    fireEvent.click(await screen.findByLabelText('For someone else'));
    const picker = await screen.findByRole('combobox', { name: 'Search by name' });
    fireEvent.change(picker, { target: { value: 'Sa' } });
    fireEvent.click(await screen.findByTitle('Sara Colleague'));
    fireEvent.change(screen.getByTestId('portal-report-subject'), {
      target: { value: 'Her laptop will not start' },
    });
    fireEvent.click(screen.getByTestId('portal-report-send'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/portal/incidents')).toHaveLength(1);
    });
    const [asked] = fake.find('GET', '/api/v1/portal/incidents/on-behalf-people');
    expect(asked?.url.searchParams.get('search')).toBe('Sa');
    const [sent] = fake.find('POST', '/api/v1/portal/incidents');
    expect(sent?.body).toEqual({
      template_id: 't1',
      subject: 'Her laptop will not start',
      on_behalf_of_id: COLLEAGUE,
    });
  });

  it('QA6-SR-02: when nobody in scope matches, it says who can be chosen, never "No data"', async () => {
    window.history.pushState({}, '', '/requests/new');
    const fake = fakeApi({
      ...BASE,
      'GET /api/v1/portal/incidents/templates': {
        body: [
          {
            id: 't1',
            code: 'standard',
            labels: null,
            description: null,
            is_default: true,
            fields: [{ name: 'subject', required: true }],
          },
        ],
      },
      'GET /api/v1/portal/incidents/on-behalf-people': { body: [] },
    });
    restore = fake.restore;
    render(<App />);
    fireEvent.click(await screen.findByLabelText('For someone else'));
    const picker = await screen.findByRole('combobox', { name: 'Search by name' });
    fireEvent.change(picker, { target: { value: 'Hira' } });
    const none = await screen.findByTestId('portal-on-behalf-none');
    await waitFor(() => {
      expect(none.textContent).toContain('Ask the service desk');
    });
    expect(screen.queryByText('No data')).toBeNull();
  });
});

describe('portal: my requests, long lists', () => {
  it('shows more with the next cursor, keeping the first page', async () => {
    window.history.pushState({}, '', '/requests');
    const fake = fakeApi({
      ...BASE,
      'GET /api/v1/portal/incidents': (call) =>
        call.url.searchParams.get('cursor') === 'c2'
          ? {
              body: {
                items: [portalIncident({ id: 'second', display_id: 'INC-2' })],
                next_cursor: null,
                has_more: false,
              },
            }
          : {
              body: {
                items: [portalIncident({ id: 'first', display_id: 'INC-1' })],
                next_cursor: 'c2',
                has_more: true,
              },
            },
    });
    restore = fake.restore;
    render(<App />);
    await screen.findByTestId('portal-request-INC-1');
    fireEvent.click(screen.getByTestId('portal-requests-more'));
    await screen.findByTestId('portal-request-INC-2');
    expect(screen.getByTestId('portal-request-INC-1')).toBeDefined();
    await waitFor(() => {
      expect(screen.queryByTestId('portal-requests-more')).toBeNull();
    });
  });
});

describe('portal: files on a request', () => {
  const routes = (over: Partial<PortalIncident>) => ({
    ...BASE,
    [`GET /api/v1/portal/incidents/${ID}`]: { body: portalIncident(over) },
    [`GET /api/v1/portal/incidents/${ID}/conversation`]: { body: { items: [] } },
    [`GET /api/v1/files/records/incident/${ID}`]: { body: [] },
  });

  it('their own open request takes files, from the phone camera too', async () => {
    window.history.pushState({}, '', `/requests/${ID}`);
    const fake = fakeApi(routes({}));
    restore = fake.restore;
    render(<App />);
    expect(await screen.findByTestId('portal-files-drop')).toBeDefined();
    const camera = await screen.findByTestId('portal-files-camera');
    const input = camera.closest('.ant-upload')?.querySelector('input[type=file]');
    expect(input?.getAttribute('accept')).toBe('image/*');
    expect(input?.getAttribute('capture')).toBe('environment');
  });

  it('a manager seeing a report’s request reads it but adds nothing', async () => {
    window.history.pushState({}, '', `/requests/${ID}`);
    const fake = fakeApi(routes({ reach: 'reports' }));
    restore = fake.restore;
    render(<App />);
    await screen.findByTestId('portal-request-id');
    expect(screen.queryByTestId('portal-files-drop')).toBeNull();
    expect(screen.queryByTestId('portal-reply')).toBeNull();
  });
});

describe('portal: the expected resolution time', () => {
  // R-08 (Haider 12-17, D-241): where it stands, beside the request, for the requester.
  const PANEL: PortalPanel = {
    priority: 'p2',
    due_at: '2026-11-05T14:00:00Z',
    late: false,
    technician: 'Omar Farooq',
    group: 'Service Desk',
    site: null,
    raised_at: '2026-11-04T09:00:00Z',
    raised_for: null,
  };

  async function openWith(panel: PortalPanel) {
    window.history.pushState({}, '', `/requests/${ID}`);
    const fake = fakeApi({
      ...BASE,
      [`GET /api/v1/portal/incidents/${ID}`]: {
        body: portalIncident({ resolution_due_at: panel.due_at, panel }),
      },
      [`GET /api/v1/portal/incidents/${ID}/conversation`]: { body: { items: [] } },
      [`GET /api/v1/files/records/incident/${ID}`]: { body: [] },
    });
    restore = fake.restore;
    render(<App />);
    return screen.findByTestId('portal-status-panel');
  }

  it('R-08: the panel says where it stands: status, priority, due, who has it (names only)', async () => {
    const panel = await openWith(PANEL);
    expect(within(panel).getByTestId('portal-panel-priority').textContent).toContain('P2');
    expect(within(panel).getByTestId('portal-panel-technician').textContent).toContain(
      'Omar Farooq',
    );
    expect(within(panel).getByTestId('portal-panel-group').textContent).toContain('Service Desk');
    expect(within(panel).queryByTestId('portal-panel-site')).toBeNull(); // none: no row
    expect(within(panel).getByTestId('portal-panel-due').textContent).not.toContain('longer');
  });

  it('a name the session may not see reads "Name withheld", never a blank row (D-180)', async () => {
    // The server's masking sends "" for a withheld name.
    const panel = await openWith({ ...PANEL, technician: '', raised_for: '' });
    expect(within(panel).getByTestId('portal-panel-technician').textContent).toContain(
      'Name withheld',
    );
    expect(within(panel).getByTestId('portal-panel-raised_for').textContent).toContain(
      'Name withheld',
    );
  });

  it('D-241: past due it is taking longer than expected, with the original date, never overdue', async () => {
    const panel = await openWith({ ...PANEL, late: true, technician: null });
    const due = within(panel).getByTestId('portal-panel-due').textContent;
    expect(due).toContain('Taking longer than expected');
    expect(due).toContain('It was expected by');
    expect(due).not.toMatch(/overdue/i);
    expect(within(panel).getByTestId('portal-panel-technician').textContent).toContain(
      'Not assigned yet',
    );
  });

  it('QA6-PRT-02: the report form sits on a card in a centred column', async () => {
    window.history.pushState({}, '', '/requests/new');
    const fake = fakeApi({ ...BASE, 'GET /api/v1/portal/incidents/templates': { body: [] } });
    restore = fake.restore;
    render(<App />);
    const card = await screen.findByTestId('portal-report-form');
    expect(card.className).toContain('ant-card');
    expect(card.querySelector('[data-testid="portal-report-subject"]')).not.toBeNull();
    const column = card.parentElement;
    expect(column?.style.marginInline).toBe('auto');
    expect(column?.style.maxWidth).toBe('800px');
  });
});

describe('portal: the problem behind an incident (partial REQ-PRB-075)', () => {
  it('partial REQ-PRB-075: says the issue is known and being worked on, never the problem', async () => {
    window.history.pushState({}, '', `/requests/${ID}`);
    const fake = fakeApi({
      ...BASE,
      [`GET /api/v1/portal/incidents/${ID}`]: {
        body: portalIncident({ known_problem: 'being_worked_on' }),
      },
      [`GET /api/v1/portal/incidents/${ID}/conversation`]: { body: { items: [] } },
      [`GET /api/v1/files/records/incident/${ID}`]: { body: [] },
    });
    restore = fake.restore;
    render(<App />);
    expect((await screen.findByTestId('portal-known-problem')).textContent).toBe(
      'We know about this issue and are working on a fix.',
    );
  });
});
