import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import type { KbPortalArticle, PortalIncident } from '@supportx/api-client';
import { fakeApi, fakeEntitlements, fakeSession } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';

import { App } from './App';
import { readArticles, rememberRead, searchAsHtml, withRead } from './pages/knowledge/visit';

// WP-060 S3 (REQ-KB-083): "Still need help?" at the end of a portal article opens Report an
// issue with the article's title, the last search as the description (AC2), and links the
// articles read on this visit once the incident is raised (AC1).

const VPN = '01900000-0000-7000-8000-0000000a0001';
const PRINTER = '01900000-0000-7000-8000-0000000a0002';
const ID = '01a1a2b3-0000-7000-8000-000000000001';

const ARTICLE: KbPortalArticle = {
  id: VPN,
  display_id: 'KB-4',
  topic_id: '01900000-0000-7000-8000-0000000c0001',
  type_code: 'how_to',
  default_language: 'en',
  published: {
    en: {
      id: '01900000-0000-7000-8000-0000000b0001',
      language: 'en',
      number: 1,
      title: 'Connect to the VPN',
      body_html: '<p>Open the VPN app.</p>',
      keywords: [],
      updated_at: '2026-11-20T09:00:00Z',
      published_at: '2026-11-20T09:00:00Z',
    },
  },
  featured: false,
  version: 3,
  updated_at: '2026-11-20T09:00:00Z',
  my_vote: null,
};

function made(): PortalIncident {
  return {
    id: ID,
    display_id: 'INC-42',
    subject: 'Connect to the VPN',
    portal_status: 'received',
    reach: 'own',
    late: false,
    requester_id: '01a1a2b3-0000-7000-8000-0000000000aa',
    created_at: '2026-12-02T09:00:00Z',
    updated_at: '2026-12-02T09:00:00Z',
    version: 1,
    description: '<p>vpn & "token"</p>',
  };
}

const BASE = {
  'GET /api/v1/auth/me': { body: fakeSession({ user_type: 'requester', roles: ['requester'] }) },
  'GET /api/v1/entitlements': { body: fakeEntitlements() },
  'GET /api/v1/announcements/feed': { body: { items: [], next_change_in_seconds: null } },
  'GET /api/v1/knowledge/portal/topics': { body: [] },
  [`GET /api/v1/knowledge/articles/${VPN}`]: { body: ARTICLE },
  [`GET /api/v1/files/records/kb_article/${VPN}`]: { body: [] },
  'GET /api/v1/portal/incidents/templates': {
    body: [
      {
        id: 't1',
        code: 'standard',
        labels: null,
        description: null,
        is_default: true,
        fields: [
          { name: 'subject', required: true },
          { name: 'description', required: false },
        ],
      },
    ],
  },
  'POST /api/v1/portal/incidents': { status: 201, body: made() },
  [`GET /api/v1/portal/incidents/${ID}`]: { body: made() },
  [`GET /api/v1/portal/incidents/${ID}/conversation`]: { body: { items: [] } },
};

let restore: () => void = () => undefined;
beforeEach(() => {
  window.sessionStorage.clear();
});
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

describe('what a visit remembers', () => {
  it('each article once, the latest ten, and only article IDs', () => {
    const ids = Array.from(
      { length: 12 },
      (_, i) => `01900000-0000-7000-8000-${String(i).padStart(12, '0')}`,
    );
    for (const id of ids) rememberRead(id);
    rememberRead(ids[5] ?? '');
    rememberRead('not-an-id');
    const read = readArticles();
    expect(read).toHaveLength(10);
    expect(read.at(-1)).toBe(ids[5]);
    expect(read).not.toContain(ids[0]);
    expect(withRead([VPN, PRINTER], VPN)).toEqual([PRINTER, VPN]);
  });

  it('the search becomes an escaped paragraph, and nothing when empty', () => {
    expect(searchAsHtml('  vpn <b>&</b> ')).toBe('<p>vpn &lt;b&gt;&amp;&lt;/b&gt;</p>');
    expect(searchAsHtml('   ')).toBe('');
  });

  it('broken storage is ignored, never thrown', () => {
    window.sessionStorage.setItem('supportx.portal.kb.read', '{not json');
    expect(readArticles()).toEqual([]);
  });
});

describe('Still need help? (WP-060 S3)', () => {
  it('a knowledge search is remembered for this visit', async () => {
    window.history.pushState({}, '', '/knowledge');
    const fake = fakeApi({
      ...BASE,
      'GET /api/v1/knowledge/portal/home': { body: { recent: [], popular: [], featured: [] } },
      'GET /api/v1/knowledge/articles': { body: [] },
    });
    restore = fake.restore;
    render(<App />);
    fireEvent.change(await screen.findByLabelText('Search knowledge'), {
      target: { value: '  vpn token ' },
    });
    await waitFor(() => {
      expect(window.sessionStorage.getItem('supportx.portal.kb.last_search')).toBe('vpn token');
    });
  });

  it('the article ends with a link to Report an issue carrying its title and ID', async () => {
    window.history.pushState({}, '', `/knowledge/articles/${VPN}`);
    const fake = fakeApi(BASE);
    restore = fake.restore;
    render(<App />);
    const link = await screen.findByTestId('portal-kb-report');
    expect(screen.getByText('Still need help?')).toBeDefined();
    expect(link.textContent).toBe('Report an issue');
    const to = new URL(link.getAttribute('href') ?? '', 'http://portal');
    expect(to.pathname).toBe('/requests/new');
    expect(to.searchParams.get('subject')).toBe('Connect to the VPN');
    expect(to.searchParams.get('from_article')).toBe(VPN);
    // Opening it is remembered for this visit.
    await waitFor(() => {
      expect(readArticles()).toEqual([VPN]);
    });
  });

  it('no incidents licensed: no link to a form the person cannot use', async () => {
    window.history.pushState({}, '', `/knowledge/articles/${VPN}`);
    const fake = fakeApi({
      ...BASE,
      'GET /api/v1/entitlements': { body: fakeEntitlements({ features: ['knowledge'] }) },
    });
    restore = fake.restore;
    render(<App />);
    await screen.findByTestId('portal-kb-title');
    expect(screen.queryByTestId('portal-kb-still-need-help')).toBeNull();
  });

  it('the form starts with the last search, editable, and links the articles read once raised', async () => {
    window.sessionStorage.setItem('supportx.portal.kb.last_search', 'vpn & "token"');
    rememberRead(PRINTER);
    rememberRead(VPN);
    const subject = encodeURIComponent('Connect to the VPN');
    window.history.pushState({}, '', `/requests/new?subject=${subject}&from_article=${VPN}`);
    const fake = fakeApi({
      ...BASE,
      'POST /api/v1/knowledge/portal/read-articles': {
        status: 201,
        body: { article_ids: [PRINTER, VPN] },
      },
    });
    restore = fake.restore;
    render(<App />);
    const field = await screen.findByTestId('portal-report-subject');
    expect((field as HTMLInputElement).value).toBe('Connect to the VPN');
    await waitFor(() => {
      expect(screen.getByTestId('portal-report-description').textContent).toContain(
        'vpn & "token"',
      );
    });
    fireEvent.click(screen.getByTestId('portal-report-send'));
    await waitFor(() => {
      expect(window.location.pathname).toBe(`/requests/${ID}`);
    });
    const [sent] = fake.find('POST', '/api/v1/portal/incidents');
    expect(sent?.body).toEqual({
      template_id: 't1',
      subject: 'Connect to the VPN',
      description: '<p>vpn &amp; &quot;token&quot;</p>',
    });
    const [linked] = fake.find('POST', '/api/v1/knowledge/portal/read-articles');
    expect(linked?.body).toEqual({
      record_type: 'incident',
      record_id: ID,
      article_ids: [PRINTER, VPN],
    });
    expect(linked?.headers.get('Idempotency-Key')).toBeTruthy();
    expect(linked?.headers.get('Idempotency-Key')).not.toBe(sent?.headers.get('Idempotency-Key'));
  });

  it('a failed link still opens the new request', async () => {
    window.history.pushState({}, '', `/requests/new?subject=VPN&from_article=${VPN}`);
    const fake = fakeApi({
      ...BASE,
      'POST /api/v1/knowledge/portal/read-articles': {
        status: 404,
        body: { type: 'about:blank', title: 'Not found', status: 404, code: 'kb_record_not_found' },
      },
    });
    restore = fake.restore;
    render(<App />);
    fireEvent.click(await screen.findByTestId('portal-report-send'));
    await waitFor(() => {
      expect(window.location.pathname).toBe(`/requests/${ID}`);
    });
    expect(fake.find('POST', '/api/v1/knowledge/portal/read-articles')).toHaveLength(1);
  });

  it('Report an issue opened any other way leaves the description empty and links nothing', async () => {
    window.sessionStorage.setItem('supportx.portal.kb.last_search', 'vpn');
    rememberRead(VPN);
    window.history.pushState({}, '', '/requests/new');
    const fake = fakeApi(BASE);
    restore = fake.restore;
    render(<App />);
    fireEvent.change(await screen.findByTestId('portal-report-subject'), {
      target: { value: 'Laptop will not start' },
    });
    fireEvent.click(screen.getByTestId('portal-report-send'));
    await waitFor(() => {
      expect(window.location.pathname).toBe(`/requests/${ID}`);
    });
    expect(fake.find('POST', '/api/v1/portal/incidents')[0]?.body).toEqual({
      template_id: 't1',
      subject: 'Laptop will not start',
    });
    expect(fake.find('POST', '/api/v1/knowledge/portal/read-articles')).toHaveLength(0);
  });
});
