import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import type { UserDetail } from '@supportx/api-client';

import { App } from '../../../App';
import { consoleApi, fakeSession, fakeUser, problem } from '../../../test/api';

// PRT-032 (D-143): preview the portal as a person, from their drawer. The start answer's handoff
// goes only into a real link's fragment (a new tab opened after an await would be blocked).

const BILAL: UserDetail = fakeUser({
  id: 'u-9',
  display_name: 'Bilal Saleh',
  user_type: 'requester',
  version: 4,
});
const STARTED = {
  id: 'p-1',
  person_id: 'u-9',
  started_at: '2026-12-04T06:00:00Z',
  ends_at: '2026-12-04T06:15:00Z',
  ended_at: null,
  end_reason: null,
  handoff: 'h4nd0ff-0123456789abcdef',
  open_url: 'https://acme.example.com/portal/preview',
};

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

function api(roles: string[], extra: Record<string, unknown> = {}, id?: string) {
  const fake = consoleApi({
    me: fakeSession({ roles, ...(id === undefined ? {} : { id }) }),
    routes: {
      'GET /api/v1/access-settings': {
        body: { technician_scope: 'group', answered_at: '2026-10-27T08:00:00Z', version: 1 },
      },
      'GET /api/v1/users': { body: { items: [BILAL], has_more: false, next_cursor: null } },
      'GET /api/v1/organization/sites': { body: [] },
      'GET /api/v1/organization/departments': { body: [] },
      'GET /api/v1/organization/groups': { body: [] },
      'GET /api/v1/users/u-9': { body: BILAL, headers: { ETag: '"4"' } },
      ...extra,
    },
  });
  restore = fake.restore;
  return fake;
}

describe('preview the portal as a person', () => {
  beforeEach(() => {
    window.history.pushState({}, '', '/admin/users');
  });

  it('starts, then offers a real link with the handoff in its fragment only', async () => {
    const fake = api(['tenant_admin', 'technician'], {
      'POST /api/v1/identity/previews': { status: 201, body: STARTED },
    });
    render(<App />);
    fireEvent.click(await screen.findByText('Bilal Saleh'));
    fireEvent.click(await screen.findByTestId('person-preview-portal'));
    const link = await screen.findByTestId('person-preview-open');
    expect(link.getAttribute('href')).toBe(
      'https://acme.example.com/portal/preview#h4nd0ff-0123456789abcdef',
    );
    expect(link.getAttribute('target')).toBe('_blank');
    expect(link.getAttribute('rel')).toBe('noopener noreferrer');
    const [sent] = fake.find('POST', '/api/v1/identity/previews');
    expect(sent?.body).toEqual({ person_id: 'u-9' });
    expect(sent?.headers.get('Idempotency-Key')).toBeTruthy();
  });

  it('a person the server will not preview gets a labelled refusal', async () => {
    api(['tenant_admin', 'technician'], {
      'POST /api/v1/identity/previews': {
        status: 403,
        body: problem(403, 'preview_not_allowed'),
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByText('Bilal Saleh'));
    fireEvent.click(await screen.findByTestId('person-preview-portal'));
    expect(await screen.findByText('You cannot preview the portal as this person.')).toBeDefined();
    expect(screen.queryByTestId('person-preview-open')).toBeNull();
  });

  it('is not there at all for oneself (no disabled ghost)', async () => {
    api(['tenant_admin', 'technician'], {}, 'u-9');
    render(<App />);
    fireEvent.click(await screen.findByText('Bilal Saleh'));
    await waitFor(() => {
      expect(screen.getByTestId('person-drawer')).toBeDefined();
    });
    expect(screen.queryByTestId('person-preview-portal')).toBeNull();
  });
});
