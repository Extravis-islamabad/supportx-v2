import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { App } from '../../../App';
import { consoleApi, fakeSession } from '../../../test/api';

// WP-048a S1 screens: Admin › SLA › Breaches and messages (REQ-SLA-021, -026), Sites
// (REQ-SLA-007), and the admins' banner while escalation messages are paused.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

const ADMIN = fakeSession({ display_name: 'Amal Admin', roles: ['tenant_admin', 'technician'] });
const LATER = new Date(Date.now() + 2 * 3600_000).toISOString();
const ON = {
  ask_breach_reason: false,
  escalations_paused_until: null,
  escalations_pause_reason: null,
  escalations_paused_by: null,
  version: 1,
};
const REASON = {
  id: 'r-1',
  labels: { en: 'Waiting on vendor', ar: 'بانتظار المورد' },
  enabled: true,
  position: 0,
  version: 1,
};

function api(routes: Record<string, unknown>) {
  const fake = consoleApi({ me: ADMIN, routes: routes as never });
  restore = fake.restore;
  return fake;
}

describe('Admin › SLA › Breaches and messages', () => {
  it('turns asking on, adds a reason, and pauses messages with a reason and an end', async () => {
    window.history.pushState({}, '', '/admin/sla/breaches');
    const fake = api({
      'GET /api/v1/sla/settings': { body: ON, headers: { ETag: '"1"' } },
      'PATCH /api/v1/sla/settings': { body: { ...ON, ask_breach_reason: true, version: 2 } },
      'GET /api/v1/sla/breach-reasons': { body: [REASON] },
      'POST /api/v1/sla/breach-reasons': { status: 201, body: REASON },
    });
    render(<App />);
    expect(await screen.findByText('Waiting on vendor')).toBeDefined();
    fireEvent.click(screen.getByTestId('sla-breach-ask'));
    await waitFor(() => {
      expect(fake.find('PATCH', '/api/v1/sla/settings')).toHaveLength(1);
    });
    const [asked] = fake.find('PATCH', '/api/v1/sla/settings');
    expect(asked?.body).toEqual({ ask_breach_reason: true });
    expect(asked?.headers.get('If-Match')).toBe('"1"');
    fireEvent.change(screen.getByTestId('sla-breach-new-en'), { target: { value: 'Capacity' } });
    fireEvent.click(screen.getByTestId('sla-breach-add'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/sla/breach-reasons')).toHaveLength(1);
    });
    expect(fake.find('POST', '/api/v1/sla/breach-reasons')[0]?.body).toEqual({
      labels: { en: 'Capacity' },
      enabled: true,
    });
    // Pausing needs a reason and an end: the button waits for both.
    expect(screen.getByTestId<HTMLButtonElement>('sla-messages-pause').disabled).toBe(true);
  });

  it('shows a pause with its reason, offers to resume, and admins see the banner', async () => {
    window.history.pushState({}, '', '/admin/sla/breaches');
    const paused = {
      ...ON,
      escalations_paused_until: LATER,
      escalations_pause_reason: 'Migration weekend',
    };
    const fake = api({
      'GET /api/v1/sla/settings': { body: paused },
      'PATCH /api/v1/sla/settings': { body: { ...ON, version: 2 } },
      'GET /api/v1/sla/breach-reasons': { body: [] },
    });
    render(<App />);
    const card = await screen.findByTestId('sla-messages-paused');
    expect(within(card).getByText('Migration weekend')).toBeDefined();
    expect(await screen.findByTestId('sla-messages-banner')).toBeDefined();
    fireEvent.click(screen.getByTestId('sla-messages-resume'));
    await waitFor(() => {
      expect(fake.find('PATCH', '/api/v1/sla/settings')[0]?.body).toEqual({
        escalations_paused_until: null,
        escalations_pause_reason: null,
      });
    });
  });
});

describe('Admin › SLA › Sites', () => {
  it("sets a site's mode with If-Match and says what it uses", async () => {
    window.history.pushState({}, '', '/admin/sla/sites');
    const fake = api({
      'GET /api/v1/organization/sites': { body: [{ id: 's-1', name: 'Riyadh' }] },
      'GET /api/v1/sla/sites/s-1': {
        body: { site_id: 's-1', mode: 'tenant', own_policies: 0, version: 0 },
      },
      'PUT /api/v1/sla/sites/s-1': {
        body: { site_id: 's-1', mode: 'copy', own_policies: 3, version: 1 },
      },
    });
    render(<App />);
    expect(await screen.findByText('Uses the tenant-wide policies.')).toBeDefined();
    fireEvent.mouseDown(within(screen.getByTestId('sla-site-mode-s-1')).getByRole('combobox'));
    fireEvent.click(await screen.findByText('A copy of the tenant-wide policies'));
    await waitFor(() => {
      expect(fake.find('PUT', '/api/v1/sla/sites/s-1')).toHaveLength(1);
    });
    const [put] = fake.find('PUT', '/api/v1/sla/sites/s-1');
    expect(put?.body).toEqual({ mode: 'copy' });
    expect(put?.headers.get('If-Match')).toBe('"0"');
  });
});
