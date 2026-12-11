import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { fakeKbArticle, problem, type FakeRoute } from '@supportx/api-client/testing';

import { App } from '../../App';
import { consoleApi, fakeSession } from '../../test/api';

// "Preview as…" (WP-060 S6, REQ-KB-047): pick an audience, read the article as they would.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

const ARTICLE = fakeKbArticle({ can_edit: true, can_approve: false, drafts: {} });
const PREVIEW = `/api/v1/knowledge/preview/articles/${ARTICLE.id}`;
const RIYADH = '01900000-0000-7000-8000-00000000c001';
const NETWORK = '01900000-0000-7000-8000-00000000c002';
const FINANCE = '01900000-0000-7000-8000-00000000c003';

const READER = {
  id: ARTICLE.id,
  display_id: ARTICLE.display_id,
  topic_id: ARTICLE.topic_id,
  type_code: ARTICLE.type_code,
  default_language: 'en',
  published: {
    en: {
      id: '01900000-0000-7000-8000-00000000b101',
      language: 'en',
      number: 1,
      title: 'Reset your VPN token',
      body_html: '<p>Open the portal.</p>',
      keywords: [],
      updated_at: '2026-10-29T08:00:00Z',
      published_at: '2026-10-29T08:00:00Z',
    },
  },
  featured: false,
  version: 3,
  updated_at: '2026-10-29T08:00:00Z',
  my_vote: null,
};

function open(
  options: {
    article?: ReturnType<typeof fakeKbArticle>;
    preview?: FakeRoute;
    locale?: 'en' | 'ar';
  } = {},
) {
  const article = options.article ?? ARTICLE;
  window.history.pushState({}, '', `/knowledge/articles/${article.id}`);
  const fake = consoleApi({
    me: fakeSession({ locale: options.locale ?? 'en' }),
    routes: {
      'GET /api/v1/knowledge/topics': { body: [] },
      'GET /api/v1/knowledge/types': { body: [] },
      'GET /api/v1/knowledge/approvals/count': { body: { count: 0 } },
      [`GET /api/v1/knowledge/articles/${article.id}`]: { body: article },
      [`GET /api/v1/knowledge/articles/${article.id}/versions`]: {
        body: Object.values(article.published),
      },
      'GET /api/v1/organization/sites': { body: [{ id: RIYADH, name: 'Riyadh' }] },
      'GET /api/v1/organization/groups': { body: [{ id: NETWORK, name: 'Network' }] },
      'GET /api/v1/organization/departments': {
        body: [{ id: FINANCE, name: 'Finance', disabled: false }],
      },
      [`GET ${PREVIEW}`]: options.preview ?? { body: READER },
    },
  });
  restore = fake.restore;
  return fake;
}

function selectorOf(select: HTMLElement): Element {
  const found = select.querySelector('.ant-select-selector');
  if (found === null) throw new Error('not an Ant Design Select');
  return found;
}

async function choose(testId: string, name: string) {
  fireEvent.mouseDown(selectorOf(await screen.findByTestId(testId)));
  const options = await screen.findAllByText(name, { selector: '.ant-select-item-option-content' });
  const option = options.at(-1);
  if (option === undefined) throw new Error(`no option ${name}`);
  fireEvent.click(option);
}

/** "Preview as…" sits in the header's More for people who work on the article (QA 12-09 P6-08). */
async function openPreview() {
  fireEvent.click(await screen.findByTestId('kb-more'));
  fireEvent.click(await screen.findByTestId('kb-preview'));
}

describe('Preview as a reader (REQ-KB-047)', () => {
  it('picks a site, group and department and shows the article under a banner', async () => {
    const fake = open();
    render(<App />);
    await openPreview();
    const drawer = await screen.findByTestId('kb-preview-drawer');
    await choose('kb-preview-site', 'Riyadh');
    await choose('kb-preview-group', 'Network');
    await choose('kb-preview-department', 'Finance');
    expect(fake.find('GET', PREVIEW)).toHaveLength(0); // nothing until asked: each is audited
    fireEvent.click(within(drawer).getByTestId('kb-preview-show'));

    const banner = await screen.findByTestId('kb-preview-banner');
    expect(banner.textContent).toBe('Preview: requesters at Riyadh / Network / Finance');
    expect((await screen.findByTestId('kb-preview-title')).textContent).toBe(
      'Reset your VPN token',
    );
    expect(screen.getByTestId('kb-preview-body').textContent).toContain('Open the portal.');
    const [asked] = fake.find('GET', PREVIEW);
    expect(Object.fromEntries(asked?.url.searchParams ?? [])).toEqual({
      as_site: RIYADH,
      as_group: NETWORK,
      as_department: FINANCE,
    });
  });

  it('says so when the audience cannot see the article', async () => {
    open({ preview: { status: 404, body: problem(404, 'kb_article_not_found') } });
    render(<App />);
    await openPreview();
    await choose('kb-preview-site', 'Riyadh');
    fireEvent.click(screen.getByTestId('kb-preview-show'));
    expect((await screen.findByTestId('kb-preview-hidden')).textContent).toBe(
      "This audience can't see this article.",
    );
    expect(screen.getByTestId('kb-preview-banner').textContent).toBe(
      'Preview: requesters at Riyadh',
    );
    expect(screen.queryByTestId('kb-preview-article')).toBeNull();
  });

  it('no audience picked: requesters with no site, group or department', async () => {
    open();
    render(<App />);
    await openPreview();
    fireEvent.click(await screen.findByTestId('kb-preview-show'));
    expect((await screen.findByTestId('kb-preview-banner')).textContent).toBe(
      'Preview: requesters with no site, group or department',
    );
  });

  it('is not offered to a technician who neither wrote, owns nor edits the article', async () => {
    open({
      article: fakeKbArticle({
        can_edit: false,
        can_approve: false,
        drafts: {},
        owner_id: '01900000-0000-7000-8000-000000000999',
      }),
    });
    render(<App />);
    await screen.findByTestId('kb-heading');
    expect(screen.queryByTestId('kb-preview')).toBeNull();
  });

  it('reads right to left in Arabic, in Arabic labels', async () => {
    open({ locale: 'ar' });
    render(<App />);
    await openPreview();
    await waitFor(() => {
      expect(document.documentElement.getAttribute('dir')).toBe('rtl');
    });
    fireEvent.click(await screen.findByTestId('kb-preview-show'));
    await waitFor(() => {
      expect(screen.getByTestId('kb-preview-banner').textContent).toContain('معاينة:');
    });
    // The audience is isolated inside the sentence (bidi marks around an interpolated value).
    expect(screen.getByTestId('kb-preview-banner').textContent).toContain(
      'مقدّمو طلبات بلا موقع أو مجموعة أو قسم',
    );
    // The drawer opens at the end of the reading direction: the left in Arabic.
    expect(
      document.querySelector('.ant-drawer-content-wrapper')?.closest('.ant-drawer-left'),
    ).not.toBeNull();
  });
});
