import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type {
  Entitlements,
  KbPortalArticle,
  KbPortalArticleRow,
  KbPortalTopic,
  KbReaderVersion,
  StoredFile,
} from '@supportx/api-client';
import { fakeApi, fakeEntitlements, fakeSession, problem } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from './App';

// WP-060 S2 (REQ-KB-081, 082): the portal's knowledge area, a topic, and an article. The fixtures
// are reader-shaped, as the API answers a requester: no owner, audience, dates or rights.

const REQUESTER = fakeSession({
  display_name: 'Yusra Requester',
  user_type: 'requester',
  roles: ['requester'],
});
const TOPIC = '01900000-0000-7000-8000-0000000c0001';
const VPN = '01900000-0000-7000-8000-0000000a0001';
const PRINTER = '01900000-0000-7000-8000-0000000a0002';
const EN_VERSION = '01900000-0000-7000-8000-0000000b0001';
const AR_VERSION = '01900000-0000-7000-8000-0000000b0002';

function row(
  id: string,
  title: string,
  extra: Partial<KbPortalArticleRow> = {},
): KbPortalArticleRow {
  return {
    id,
    display_id: id === VPN ? 'KB-4' : 'KB-5',
    topic_id: TOPIC,
    type_code: 'how_to',
    language: 'en',
    title,
    updated_at: '2026-11-20T09:00:00Z',
    snippet: [],
    ...extra,
  };
}

const TOPICS: KbPortalTopic[] = [
  { id: TOPIC, parent_id: null, names: { en: 'Remote work', ar: 'العمل عن بُعد' }, articles: 2 },
];

function version(id: string, language: string, title: string, body: string): KbReaderVersion {
  return {
    id,
    language,
    number: 1,
    title,
    body_html: body,
    keywords: [],
    updated_at: '2026-11-20T09:00:00Z',
    published_at: '2026-11-20T09:00:00Z',
  };
}

const ARTICLE: KbPortalArticle = {
  id: VPN,
  display_id: 'KB-4',
  topic_id: TOPIC,
  type_code: 'how_to',
  default_language: 'en',
  published: {
    en: version(EN_VERSION, 'en', 'Connect to the VPN', '<p>Open the VPN app.</p>'),
    ar: version(AR_VERSION, 'ar', 'الاتصال بالشبكة الخاصة', '<p>افتح تطبيق الشبكة.</p>'),
  },
  featured: false,
  version: 3,
  updated_at: '2026-11-20T09:00:00Z',
  my_vote: null,
};

const GUIDE: StoredFile = {
  id: '01900000-0000-7000-8000-0000000f0001',
  name: 'vpn-guide.pdf',
  size: 2048,
  content_type: 'application/pdf',
  kind: 'pdf',
  state: 'clean',
  openable: true,
  previewable: true,
  has_thumbnail: false,
  owner_type: 'kb_article',
  owner_id: VPN,
  record_type: 'kb_article',
  record_id: VPN,
  inline: false,
  uploaded_by: null,
  created_at: '2026-11-20T09:00:00Z',
  version: 1,
};

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

function portal(
  routes: Record<string, unknown> = {},
  session = REQUESTER,
  features?: Entitlements['features'],
) {
  const fake = fakeApi({
    'GET /api/v1/auth/me': { body: session },
    'GET /api/v1/entitlements': {
      body: features === undefined ? fakeEntitlements() : fakeEntitlements({ features }),
    },
    'GET /api/v1/announcements/feed': { body: { items: [], next_change_in_seconds: null } },
    'GET /api/v1/knowledge/portal/topics': { body: TOPICS },
    'GET /api/v1/knowledge/portal/home': {
      body: {
        recent: [row(VPN, 'Connect to the VPN'), row(PRINTER, 'Add a printer')],
        popular: [row(VPN, 'Connect to the VPN')],
        featured: [],
      },
    },
    [`GET /api/v1/knowledge/articles/${VPN}`]: { body: ARTICLE },
    [`GET /api/v1/files/records/kb_article/${VPN}`]: { body: [GUIDE] },
    ...routes,
  });
  restore = fake.restore;
  return fake;
}

describe('portal knowledge (WP-060 S2)', () => {
  it('the area shows the topics with counts, and the recent and popular articles', async () => {
    window.history.pushState({}, '', '/knowledge');
    portal();
    render(<App />);
    const topics = await screen.findByTestId('portal-kb-topics');
    const tile = within(topics).getByTestId(`portal-kb-topic-${TOPIC}`);
    expect(tile.textContent).toContain('Remote work');
    expect(tile.textContent).toContain('2 articles');
    expect(tile.getAttribute('href')).toBe(`/knowledge/topics/${TOPIC}`);
    const recent = screen.getByTestId('portal-kb-recent');
    expect(within(recent).getByText('Add a printer')).toBeDefined();
    expect(within(recent).getByText('Connect to the VPN').closest('a')?.getAttribute('href')).toBe(
      `/knowledge/articles/${VPN}`,
    );
    expect(screen.getByTestId('portal-kb-popular')).toBeDefined();
    // Nothing featured: no empty "Featured" heading.
    expect(screen.queryByTestId('portal-kb-featured')).toBeNull();
  });

  it('search asks the portal article search in the reader language and links each hit', async () => {
    window.history.pushState({}, '', '/knowledge');
    const fake = portal({
      'GET /api/v1/knowledge/articles': {
        body: [
          row(VPN, 'Connect to the VPN', {
            snippet: [
              { text: 'Open the ', mark: false },
              { text: 'VPN', mark: true },
            ],
          }),
        ],
      },
    });
    render(<App />);
    fireEvent.change(await screen.findByLabelText('Search knowledge'), {
      target: { value: 'vpn' },
    });
    const results = await screen.findByTestId('portal-kb-results');
    expect(within(results).getByText('VPN').tagName).toBe('MARK');
    expect(within(results).getByText('Connect to the VPN').closest('a')?.getAttribute('href')).toBe(
      `/knowledge/articles/${VPN}`,
    );
    const asked = fake.find('GET', '/api/v1/knowledge/articles').at(-1);
    expect(asked?.url.searchParams.get('q')).toBe('vpn');
    expect(asked?.url.searchParams.get('view')).toBe('published');
    expect(asked?.url.searchParams.get('language')).toBe('en');
  });

  it('a topic lists its articles', async () => {
    window.history.pushState({}, '', `/knowledge/topics/${TOPIC}`);
    const fake = portal({
      'GET /api/v1/knowledge/articles': { body: [row(PRINTER, 'Add a printer')] },
    });
    render(<App />);
    const list = await screen.findByTestId('portal-kb-topic-articles');
    expect(within(list).getByText('Add a printer')).toBeDefined();
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Remote work');
    const asked = fake.find('GET', '/api/v1/knowledge/articles').at(-1);
    expect(asked?.url.searchParams.get('topic_id')).toBe(TOPIC);
  });

  it('a topic the reader has nothing in shows the not-found page', async () => {
    window.history.pushState({}, '', '/knowledge/topics/01900000-0000-7000-8000-0000000c0099');
    portal({ 'GET /api/v1/knowledge/articles': { body: [] } });
    render(<App />);
    expect(await screen.findByText('Page not found')).toBeDefined();
  });

  it('the article page: title, body, last updated, files, and the vote', async () => {
    window.history.pushState({}, '', `/knowledge/articles/${VPN}`);
    const fake = portal({
      [`PUT /api/v1/knowledge/articles/${VPN}/vote`]: {
        body: {
          version_id: EN_VERSION,
          helpful: true,
          reason: null,
          comment: null,
          updated_at: '2026-12-01T09:00:00Z',
        },
      },
    });
    render(<App />);
    expect((await screen.findByTestId('portal-kb-title')).textContent).toBe('Connect to the VPN');
    expect(screen.getByTestId('portal-kb-body').textContent).toBe('Open the VPN app.');
    expect(screen.getByTestId('portal-kb-updated').getAttribute('dateTime')).toBe(
      '2026-11-20T09:00:00Z',
    );
    expect(await screen.findByText('vpn-guide.pdf')).toBeDefined();
    fireEvent.click(screen.getByTestId('portal-kb-vote-yes'));
    await waitFor(() => {
      expect(fake.find('PUT', `/api/v1/knowledge/articles/${VPN}/vote`)).toHaveLength(1);
    });
    expect(fake.find('PUT', `/api/v1/knowledge/articles/${VPN}/vote`)[0]?.body).toEqual({
      version_id: EN_VERSION,
      helpful: true,
      reason: null,
      comment: null,
    });
  });

  it('an article the reader may not read shows the not-found page, never a code', async () => {
    window.history.pushState({}, '', `/knowledge/articles/${PRINTER}`);
    portal({
      [`GET /api/v1/knowledge/articles/${PRINTER}`]: {
        status: 404,
        body: problem(404, 'kb_article_not_found'),
      },
    });
    render(<App />);
    expect(await screen.findByText('Page not found')).toBeDefined();
    expect(screen.queryByText(/kb_article/)).toBeNull();
  });

  it('a withdrawn article goes from the open page live, with no refresh', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    window.history.pushState({}, '', `/knowledge/articles/${VPN}`);
    let gone = false;
    portal({
      [`GET /api/v1/knowledge/articles/${VPN}`]: () =>
        gone ? { status: 404, body: problem(404, 'kb_article_not_found') } : { body: ARTICLE },
    });
    render(<App />);
    await screen.findByTestId('portal-kb-title');
    await waitFor(() => {
      expect(realtime.channels().some((c) => c.endsWith(`:kb:${VPN}`))).toBe(true);
    });
    gone = true;
    act(() => {
      realtime.publish(`:kb:${VPN}`, {
        type: 'knowledge.article_changed',
        ids: [VPN],
        fields: ['withdrawn'],
        version: 4,
      });
    });
    expect(await screen.findByText('Page not found')).toBeDefined();
    expect(screen.queryByTestId('portal-kb-title')).toBeNull();
  });

  it('"knowledge changed" refetches the lists: a withdrawn article leaves them', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    window.history.pushState({}, '', '/knowledge');
    let recent = [row(VPN, 'Connect to the VPN'), row(PRINTER, 'Add a printer')];
    portal({
      'GET /api/v1/knowledge/portal/home': () => ({
        body: { recent, popular: [], featured: [] },
      }),
    });
    render(<App />);
    const list = await screen.findByTestId('portal-kb-recent');
    expect(within(list).getByText('Connect to the VPN')).toBeDefined();
    await waitFor(() => {
      expect(realtime.channels().some((c) => c.endsWith(':broadcast'))).toBe(true);
    });
    recent = [row(PRINTER, 'Add a printer')];
    act(() => {
      realtime.publish(':broadcast', { type: 'knowledge.changed', ids: [] });
    });
    await waitFor(() => {
      expect(
        within(screen.getByTestId('portal-kb-recent')).queryByText('Connect to the VPN'),
      ).toBeNull();
    });
    expect(within(screen.getByTestId('portal-kb-recent')).getByText('Add a printer')).toBeDefined();
  });

  it('with requester knowledge switched off, the area says so in words', async () => {
    window.history.pushState({}, '', '/knowledge');
    portal({
      'GET /api/v1/knowledge/portal/topics': {
        status: 404,
        body: problem(404, 'kb_requesters_off'),
      },
      'GET /api/v1/knowledge/portal/home': {
        status: 404,
        body: problem(404, 'kb_requesters_off'),
      },
    });
    render(<App />);
    expect((await screen.findByTestId('portal-kb-off')).textContent).toContain(
      'Knowledge is not available',
    );
  });

  it('an Arabic reader gets the Arabic version, right to left', async () => {
    window.history.pushState({}, '', `/knowledge/articles/${VPN}`);
    portal({}, { ...REQUESTER, user: { ...REQUESTER.user, locale: 'ar' } });
    render(<App />);
    const title = await screen.findByTestId('portal-kb-title');
    await waitFor(() => {
      expect(title.textContent).toBe('الاتصال بالشبكة الخاصة');
    });
    expect(title.querySelector('span')?.getAttribute('dir')).toBe('rtl');
    expect(screen.getByTestId('portal-kb-body').textContent).toBe('افتح تطبيق الشبكة.');
    expect(screen.getByText('هل أفادتك هذه المقالة؟')).toBeDefined();
    await waitFor(() => {
      expect(document.documentElement.dir).toBe('rtl');
    });
  });

  it('the Knowledge entry is in the menu with the feature, and gone without it', async () => {
    window.history.pushState({}, '', '/knowledge');
    portal();
    const { unmount } = render(<App />);
    const nav = await screen.findByRole('navigation', { name: 'Main navigation' });
    expect(await within(nav).findByText('Knowledge')).toBeDefined();
    unmount();
    restore();
    window.history.pushState({}, '', '/');
    const features = fakeEntitlements().features.filter((f) => f !== 'knowledge');
    portal({}, REQUESTER, features);
    render(<App />);
    const plain = await screen.findByRole('navigation', { name: 'Main navigation' });
    expect(await within(plain).findByText('My requests')).toBeDefined();
    expect(within(plain).queryByText('Knowledge')).toBeNull();
  });
});

describe('printing an article (WP-060 S8, REQ-KB-068)', () => {
  it('Print opens the browser print; the copy carries the version and date, not the controls', async () => {
    const print = vi.spyOn(window, 'print').mockImplementation(() => undefined);
    try {
      window.history.pushState({}, '', `/knowledge/articles/${VPN}`);
      portal();
      render(<App />);
      const button = await screen.findByTestId('portal-kb-print');
      expect(button.textContent).toBe('Print or save as PDF');
      fireEvent.click(button);
      expect(print).toHaveBeenCalledTimes(1);
      // The page's print rules keep only the article (AppearanceProvider).
      const article = screen.getByTestId('portal-kb-article');
      expect(article.hasAttribute('data-sx-print-article')).toBe(true);
      // AC2: which version, and when it was published, in the printed copy only.
      const meta = screen.getByTestId('portal-kb-print-meta');
      expect(meta.hasAttribute('data-sx-print-only')).toBe(true);
      expect(meta.textContent).toMatch(/Version 1, published .*2026/);
      // Left out of the print: the button, the vote, "Still need help?" and the screen's date.
      expect(button.closest('[data-sx-no-print]')).not.toBeNull();
      expect(screen.getByTestId('portal-kb-vote-yes').closest('[data-sx-no-print]')).not.toBeNull();
      expect(
        screen.getByTestId('portal-kb-still-need-help').closest('[data-sx-no-print]'),
      ).not.toBeNull();
      expect(screen.getByTestId('portal-kb-updated').closest('[data-sx-no-print]')).not.toBeNull();
      // The title and the body print.
      expect(screen.getByTestId('portal-kb-title').closest('[data-sx-no-print]')).toBeNull();
      expect(screen.getByTestId('portal-kb-body').closest('[data-sx-no-print]')).toBeNull();
    } finally {
      print.mockRestore();
    }
  });

  it('AC1: an Arabic article prints right to left, with Arabic print text', async () => {
    window.history.pushState({}, '', `/knowledge/articles/${VPN}`);
    portal({}, { ...REQUESTER, user: { ...REQUESTER.user, locale: 'ar' } });
    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId('portal-kb-title').textContent).toBe('الاتصال بالشبكة الخاصة');
    });
    await waitFor(() => {
      expect(document.documentElement.dir).toBe('rtl');
    });
    const body = screen.getByTestId('portal-kb-body').parentElement;
    expect(body?.getAttribute('dir')).toBe('rtl');
    expect(body?.getAttribute('lang')).toBe('ar');
    expect(screen.getByTestId('portal-kb-print').textContent).toBe('طباعة أو حفظ بصيغة PDF');
    // The label isolates its values (direction marks); the words read in Arabic.
    const meta = screen.getByTestId('portal-kb-print-meta').textContent;
    expect(meta.replace(/[\u2066-\u2069]/g, '')).toContain('الإصدار 1، نُشر في');
  });
});
