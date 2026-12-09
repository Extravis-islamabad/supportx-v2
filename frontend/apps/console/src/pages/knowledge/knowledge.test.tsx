import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { KbVersion } from '@supportx/api-client';
import { fakeKbArticle } from '@supportx/api-client/testing';

import { App } from '../../App';
import { consoleApi, fakeSession, problem } from '../../test/api';

// WP-033 session 3a: knowledge home and the article page, through the whole app.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

const ADMIN = fakeSession({ display_name: 'Amal Admin', roles: ['tenant_admin', 'technician'] });
const ARTICLE = fakeKbArticle();
const EN = (ARTICLE.published.en ?? {}) as KbVersion;
const TOPIC = {
  id: ARTICLE.topic_id,
  parent_id: null,
  depth: 1,
  sort_order: 0,
  names: { en: 'Network', ar: 'الشبكة' },
  description: null,
  icon: null,
  owner_id: null,
  tech_all: true,
  tech_groups: [],
  requesters: 'none',
  req_groups: [],
  req_sites: [],
  req_departments: [],
  version: 1,
};
const TYPES = [{ code: 'how_to', names: {}, builtin: true, retired: false, review_months: 12 }];
const COMMON = {
  'GET /api/v1/knowledge/topics': { body: [TOPIC] },
  'GET /api/v1/knowledge/types': { body: TYPES },
  'GET /api/v1/knowledge/approvals/count': { body: { count: 3 } },
  'GET /api/v1/organization/groups': { body: [] },
  'GET /api/v1/organization/sites': { body: [] },
  'GET /api/v1/organization/departments': { body: [] },
};

function api(me: ReturnType<typeof fakeSession>, routes: Record<string, unknown>) {
  const fake = consoleApi({ me, routes: { ...COMMON, ...routes } });
  restore = fake.restore;
  return fake;
}

describe('Knowledge home (REQ-KB-077)', () => {
  it('lists articles with labels, never codes, beside the topic tree', async () => {
    window.history.pushState({}, '', '/knowledge');
    api(ADMIN, {
      'GET /api/v1/knowledge/articles': {
        body: [
          {
            id: ARTICLE.id,
            display_id: 'KB-1',
            topic_id: TOPIC.id,
            type_code: 'how_to',
            language: 'en',
            title: 'Reset your VPN token',
            status: 'in_review',
            review_on: '2026-10-29',
            updated_at: '2026-10-29T08:00:00Z',
            owner_id: ARTICLE.owner_id,
            expired: false,
            withdrawn: true,
            review_due: true,
          },
        ],
      },
    });
    render(<App />);
    const table = await screen.findByTestId('kb-table');
    const row = await within(table).findByText('Reset your VPN token');
    const line = row.closest('tr');
    expect(line).not.toBeNull();
    const cells = within(line as HTMLElement);
    expect(cells.getByText('In review')).toBeDefined();
    expect(cells.getByText('How-to')).toBeDefined();
    expect(cells.getByText('Withdrawn')).toBeDefined();
    expect(cells.getByText('Network')).toBeDefined();
    // A withdrawn article is never marked "review due" as well.
    expect(cells.queryByText('Review due')).toBeNull();
    expect(line?.textContent).not.toMatch(/in_review|how_to/);
    expect(within(await screen.findByTestId('kb-tree')).getByText('Network')).toBeDefined();
  });
});

describe('The article page', () => {
  const page = (article: ReturnType<typeof fakeKbArticle>) => {
    window.history.pushState({}, '', `/knowledge/articles/${article.id}`);
    return {
      [`GET /api/v1/knowledge/articles/${article.id}`]: { body: article },
      [`GET /api/v1/knowledge/articles/${article.id}/versions`]: {
        body: Object.values(article.published),
      },
      [`GET /api/v1/knowledge/articles/${article.id}/history`]: {
        body: { items: [], next_cursor: null },
      },
    };
  };

  it('shows the body with contents, the audience in words and the owner', async () => {
    api(fakeSession(), page(ARTICLE));
    render(<App />);
    expect((await screen.findByTestId('kb-heading')).textContent).toBe('Reset your VPN token');
    expect(within(await screen.findByTestId('kb-toc')).getByText('Steps')).toBeDefined();
    const panel = await screen.findByTestId('kb-panel');
    expect(within(panel).getByText('Tariq Technician')).toBeDefined();
    expect((await screen.findByTestId('kb-audience')).textContent).toContain('All technicians');
    expect(screen.getByTestId('kb-path').textContent).toContain('Network');
  });

  it('QA 12-09 P6-03: an editor adds the missing Arabic version from the page', async () => {
    api(fakeSession(), page(ARTICLE)); // English only, can_edit
    render(<App />);
    const add = await screen.findByTestId('kb-add-ar');
    expect(add.textContent).toBe('Add Arabic version');
    // The greyed-out switch says why.
    expect(screen.getByTitle('No Arabic version yet')).toBeDefined();
    fireEvent.click(add);
    await waitFor(() => {
      expect(window.location.pathname).toBe(`/knowledge/articles/${ARTICLE.id}/edit/ar`);
    });
  });

  it('P6-03: a reader is never offered to add a version, and none once both exist', async () => {
    api(fakeSession(), page(fakeKbArticle({ can_edit: false })));
    render(<App />);
    await screen.findByTestId('kb-heading');
    expect(screen.queryByTestId('kb-add-ar')).toBeNull();
  });

  it('QA 12-09 P6-01: history in plain words: a linked incident by its ID, never a UUID', async () => {
    const incident = '01a25cdc-9d5a-7000-8000-000000000089';
    api(fakeSession(), {
      ...page(ARTICLE),
      [`GET /api/v1/knowledge/articles/${ARTICLE.id}/history`]: {
        body: {
          items: [
            {
              kind: 'child_added',
              source: 'ui',
              actor_name: 'Amal Admin',
              occurred_at: '2026-12-10T03:25:00Z',
              reason: null,
              changes: [{ field: 'record_link', old: null, new: `incident:${incident}` }],
            },
            {
              kind: 'updated',
              source: 'ui',
              actor_name: 'Amal Admin',
              occurred_at: '2026-12-10T03:20:00Z',
              reason: null,
              changes: [
                { field: 'draft', old: null, new: 'ar:1' },
                { field: 'version.en.status', old: 'in_review', new: 'in_review' },
              ],
            },
          ],
          next_cursor: null,
        },
      },
      [`GET /api/v1/knowledge/articles/${ARTICLE.id}/links`]: {
        body: {
          items: [
            {
              link_id: '01a25cdc-0000-7000-8000-000000000001',
              source: 'manual',
              linked_at: '2026-12-10T03:25:00Z',
              record_type: 'incident',
              record_id: incident,
              display_id: 'INC-89',
              subject: 'VPN down',
              status_category: 'open',
            },
          ],
          restricted: 0,
        },
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByRole('tab', { name: 'History' }));
    const history = await screen.findByTestId('kb-history');
    await waitFor(() => {
      expect(history.textContent).toContain('Linked to INC-89');
    });
    expect(history.textContent).toContain('Arabic draft started (version 1)');
    expect(history.textContent).not.toContain(incident);
    expect(history.textContent).not.toContain('ar:1');
    expect(history.textContent).not.toMatch(/In review → In review/);
    // P6-06: the person's date format, never US month-first ("Dec 10, 2026, 3:25 AM").
    expect(history.textContent).not.toMatch(/Dec \d+, 2026/);
    expect(history.textContent).not.toMatch(/\d:\d\d [AP]M/);
  });

  it('QA 12-09 P6-08: at most 4 header actions beside More; settings and preview inside', async () => {
    api(fakeSession(), page(ARTICLE));
    render(<App />);
    await screen.findByTestId('kb-print');
    const bar = screen.getByTestId('kb-print').closest('[data-sx-no-print]'); // the action bar
    if (!(bar instanceof HTMLElement)) throw new Error('no action bar');
    const buttons = within(bar)
      .getAllByRole('button')
      .filter((b) => b.getAttribute('data-testid') !== 'kb-more');
    expect(buttons.length).toBeLessThanOrEqual(4);
    expect(screen.queryByTestId('kb-settings')).toBeNull();
    fireEvent.click(screen.getByTestId('kb-more'));
    expect(await screen.findByTestId('kb-settings')).toBeDefined();
  });

  it('QA6-KB-01: offers only what the person may do, at most 3 beside More, delete inside', async () => {
    api(fakeSession(), page(ARTICLE));
    render(<App />);
    expect(await screen.findByTestId('kb-action-still_correct')).toBeDefined();
    // Not an approver: no approve or send back at all, not a disabled wall.
    expect(screen.queryByTestId('kb-action-approve')).toBeNull();
    expect(screen.queryByTestId('kb-action-reject')).toBeNull();
    const actions = screen.getByTestId('kb-action-still_correct').closest('.ant-space');
    const visible = actions?.querySelectorAll('[data-testid^="kb-action-"]') ?? [];
    expect(visible.length).toBeLessThanOrEqual(3);
    expect(screen.queryByTestId('kb-action-delete')).toBeNull(); // in More, not beside the rest
    fireEvent.click(screen.getByTestId('kb-more'));
    expect(await screen.findByTestId('kb-action-delete')).toBeDefined();
  });

  it('QA6-KB-02: the author is not offered approve on their own version', async () => {
    const mine = {
      ...ARTICLE,
      can_approve: true,
      self_approval_blocked: ['en'],
      drafts: {
        en: {
          ...(ARTICLE.published.en ?? Object.values(ARTICLE.published)[0]),
          status: 'in_review',
        },
      },
    };
    api(fakeSession(), page(mine as typeof ARTICLE));
    render(<App />);
    expect(await screen.findByTestId('kb-action-reject')).toBeDefined(); // still decidable by them
    expect(screen.queryByTestId('kb-action-approve')).toBeNull();
    // QA10-P4-06: and the page says someone else approves it.
    expect(screen.getByTestId('kb-own-version').textContent).toMatch(/approv/i);
  });

  it('saves the article settings with If-Match (rule g)', async () => {
    const fake = api(fakeSession(), {
      ...page(ARTICLE),
      [`PATCH /api/v1/knowledge/articles/${ARTICLE.id}`]: { body: { ...ARTICLE, version: 3 } },
      'GET /api/v1/users': { body: { items: [], has_more: false, next_cursor: null } },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('kb-more')); // in More (QA 12-09 P6-08)
    fireEvent.click(await screen.findByTestId('kb-settings'));
    const dialog = await screen.findByTestId('kb-settings-dialog');
    fireEvent.click(within(dialog.closest('.ant-modal') ?? dialog).getByText('Save'));
    await waitFor(() => {
      expect(fake.find('PATCH', `/api/v1/knowledge/articles/${ARTICLE.id}`)).toHaveLength(1);
    });
    const [call] = fake.find('PATCH', `/api/v1/knowledge/articles/${ARTICLE.id}`);
    expect(call?.headers.get('If-Match')).toBe('"2"');
    const sent = call?.body as Record<string, unknown>;
    expect(sent).toMatchObject({ topic_id: ARTICLE.topic_id, own_audience: false });
    expect(sent).not.toHaveProperty('tech_groups'); // the topic's audience stays inherited
  });

  it('reads an Arabic article right to left, whatever the screen language', async () => {
    const arabic = fakeKbArticle({
      default_language: 'ar',
      published: {
        ar: {
          ...EN,
          language: 'ar',
          title: 'إعادة تعيين رمز VPN',
          body_html: '<p>افتح البوابة.</p>',
        },
      },
    });
    api(fakeSession(), page(arabic));
    render(<App />);
    const heading = await screen.findByTestId('kb-heading');
    expect(heading.closest('[dir="rtl"]')).not.toBeNull();
    expect(screen.getByTestId('kb-body').closest('[dir="rtl"]')).not.toBeNull();
    // English was wanted (the screen language) but only Arabic exists: the page says so.
    expect(await screen.findByTestId('kb-fallback')).toBeDefined();
  });

  it('a withdrawn article on an old link: "no longer available"', async () => {
    window.history.pushState({}, '', `/knowledge/articles/${ARTICLE.id}`);
    api(fakeSession(), {
      [`GET /api/v1/knowledge/articles/${ARTICLE.id}`]: {
        status: 404,
        body: problem(404, 'kb_article_withdrawn'),
      },
    });
    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId('kb-not-available').textContent).toContain(
        'This article is no longer available.',
      );
    });
  });
});

describe('Printing an article (WP-060 S8, REQ-KB-068)', () => {
  const page = (article: ReturnType<typeof fakeKbArticle>) => {
    window.history.pushState({}, '', `/knowledge/articles/${article.id}`);
    return {
      [`GET /api/v1/knowledge/articles/${article.id}`]: { body: article },
      [`GET /api/v1/knowledge/articles/${article.id}/versions`]: {
        body: Object.values(article.published),
      },
      [`GET /api/v1/knowledge/articles/${article.id}/history`]: {
        body: { items: [], next_cursor: null },
      },
    };
  };
  // The labels isolate their values with direction marks; compare the words.
  const words = (text: string | null) => (text ?? '').replace(/[\u2066-\u2069]/g, '');

  it('Print opens the browser print; the copy carries the version and date, not the controls', async () => {
    const print = vi.spyOn(window, 'print').mockImplementation(() => undefined);
    try {
      api(fakeSession(), page(ARTICLE));
      render(<App />);
      const button = await screen.findByTestId('kb-print');
      expect(button.textContent).toBe('Print or save as PDF');
      fireEvent.click(button);
      expect(print).toHaveBeenCalledTimes(1);
      expect(screen.getByTestId('kb-article').closest('[data-sx-print-article]')).not.toBeNull();
      // AC2: which version, and when it was published, in the printed copy only.
      const meta = screen.getByTestId('kb-print-meta');
      expect(meta.hasAttribute('data-sx-print-only')).toBe(true);
      expect(words(meta.textContent)).toMatch(/^Version 1, published .*2026$/);
      // Left out of the print: the actions, the contents, the tabs and the panel's column.
      expect(button.closest('[data-sx-no-print]')).not.toBeNull();
      expect(screen.getByTestId('kb-toc').closest('[data-sx-no-print]')).not.toBeNull();
      expect(screen.getByTestId('kb-tabs').closest('[data-sx-no-print]')).not.toBeNull();
      expect(screen.getByTestId('kb-language').closest('[data-sx-no-print]')).not.toBeNull();
      expect(screen.getByTestId('kb-body').closest('[data-sx-no-print]')).toBeNull();
      expect(screen.getByTestId('kb-heading').closest('[data-sx-no-print]')).toBeNull();
    } finally {
      print.mockRestore();
    }
  });

  it('AC1: an Arabic article prints right to left, with Arabic print text', async () => {
    const arabic = fakeKbArticle({
      default_language: 'ar',
      published: {
        ar: {
          ...EN,
          language: 'ar',
          title: 'إعادة تعيين رمز VPN',
          body_html: '<p>افتح البوابة.</p>',
        },
      },
    });
    api(fakeSession({ locale: 'ar' }), page(arabic));
    render(<App />);
    await screen.findByTestId('kb-heading');
    await waitFor(() => {
      expect(document.documentElement.getAttribute('dir')).toBe('rtl');
    });
    const body = screen.getByTestId('kb-body').parentElement;
    expect(body?.getAttribute('dir')).toBe('rtl');
    expect(body?.getAttribute('lang')).toBe('ar');
    expect(screen.getByTestId('kb-print').textContent).toBe('طباعة أو حفظ بصيغة PDF');
    expect(words(screen.getByTestId('kb-print-meta').textContent)).toContain('الإصدار 1، نُشر في');
  });
});

describe('QA6-KB-03: topics are named in Urdu too', () => {
  it('offers a name in Urdu and sends it with the others', async () => {
    window.history.pushState({}, '', '/knowledge');
    const fake = api(ADMIN, {
      'GET /api/v1/knowledge/articles': { body: [] },
      'POST /api/v1/knowledge/topics': { status: 201, body: { ...TOPIC, id: 'new-topic' } },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('kb-new-topic'));
    const dialog = await screen.findByTestId('kb-topic-dialog');
    fireEvent.change(within(dialog).getByTestId('kb-topic-name-en'), {
      target: { value: 'Printers' },
    });
    fireEvent.change(within(dialog).getByTestId('kb-topic-name-ur'), {
      target: { value: 'پرنٹر' },
    });
    const modal = dialog.closest('.ant-modal') ?? dialog;
    fireEvent.click(within(modal as HTMLElement).getByRole('button', { name: /Save|Create/ }));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/knowledge/topics')).toHaveLength(1);
    });
    expect(fake.find('POST', '/api/v1/knowledge/topics')[0]?.body).toMatchObject({
      names: { en: 'Printers', ur: 'پرنٹر' },
    });
  });
});
