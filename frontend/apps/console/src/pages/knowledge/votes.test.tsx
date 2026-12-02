import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import type { KbVersion } from '@supportx/api-client';
import { fakeKbArticle, type FakeRoute } from '@supportx/api-client/testing';

import { App } from '../../App';
import { consoleApi, fakeSession } from '../../test/api';

// "Did this help?" and the Feedback tab (REQ-KB-069, WP-034 s1, D-125).

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

const SOMEONE_ELSE = '01900000-0000-7000-8000-000000000999';
const READER = fakeArticle(false);
const EDITOR = fakeArticle(true);
const VERSION = (READER.published.en ?? {}) as KbVersion;
const VOTE = `/api/v1/knowledge/articles/${READER.id}/vote`;
const SCORES = `/api/v1/knowledge/articles/${READER.id}/votes`;
const FEEDBACK = `/api/v1/knowledge/articles/${READER.id}/feedback`;

function fakeArticle(canEdit: boolean) {
  // Owned by someone else: the signed-in technician is no owner unless a test says so.
  return fakeKbArticle({
    can_edit: canEdit,
    can_approve: false,
    drafts: {},
    owner_id: SOMEONE_ELSE,
  });
}

const NO_SCORES = { helpful: 0, not_helpful: 0, versions: [], feedback: [] };

function feedbackPage(items: unknown[], next: string | null = null) {
  return { body: { items, next_cursor: next, has_more: next !== null } };
}

const AISHA = {
  id: '01900000-0000-7000-8000-000000000501',
  version_number: 1,
  language: 'en',
  reason: 'steps_did_not_work',
  comment: 'Step 3 fails.',
  at: '2026-11-03T08:00:00Z',
  voter_id: '01900000-0000-7000-8000-000000000301',
  voter_name: 'Aisha Requester',
};

function open(
  article: ReturnType<typeof fakeKbArticle>,
  routes: Record<string, FakeRoute> = {},
  me = fakeSession(),
) {
  window.history.pushState({}, '', `/knowledge/articles/${article.id}`);
  const fake = consoleApi({
    me,
    routes: {
      'GET /api/v1/knowledge/topics': { body: [] },
      'GET /api/v1/knowledge/types': { body: [] },
      'GET /api/v1/knowledge/approvals/count': { body: { count: 0 } },
      [`GET /api/v1/knowledge/articles/${article.id}`]: { body: article },
      [`GET /api/v1/knowledge/articles/${article.id}/versions`]: {
        body: Object.values(article.published),
      },
      [`PUT ${VOTE}`]: {
        body: {
          version_id: VERSION.id,
          helpful: true,
          reason: null,
          comment: null,
          updated_at: '2026-11-03T08:00:00Z',
        },
      },
      ...routes,
    },
  });
  restore = fake.restore;
  return fake;
}

describe('Did this help? (REQ-KB-069)', () => {
  it('a yes votes on the version shown', async () => {
    const fake = open(READER);
    render(<App />);
    fireEvent.click(await screen.findByTestId('kb-vote-yes'));
    await waitFor(() => {
      expect(fake.find('PUT', VOTE)).toHaveLength(1);
    });
    expect(fake.find('PUT', VOTE)[0]?.body).toEqual({
      version_id: VERSION.id,
      helpful: true,
      reason: null,
      comment: null,
    });
  });

  it('a no asks why, then sends the reason and the comment', async () => {
    const fake = open(READER);
    render(<App />);
    fireEvent.click(await screen.findByTestId('kb-vote-no'));
    const why = await screen.findByTestId('kb-vote-why');
    fireEvent.click(within(why).getByText('It is out of date'));
    fireEvent.change(screen.getByTestId('kb-vote-comment'), {
      target: { value: '  The menu moved.  ' },
    });
    fireEvent.click(screen.getByTestId('kb-vote-send'));
    await waitFor(() => {
      expect(fake.find('PUT', VOTE)).toHaveLength(1);
    });
    expect(fake.find('PUT', VOTE)[0]?.body).toEqual({
      version_id: VERSION.id,
      helpful: false,
      reason: 'out_of_date',
      comment: 'The menu moved.',
    });
  });

  it('a reader who voted sees their answer and may change it', async () => {
    open({
      ...READER,
      my_vote: {
        version_id: VERSION.id,
        helpful: true,
        reason: null,
        comment: null,
        updated_at: '2026-11-03T08:00:00Z',
      },
    });
    render(<App />);
    expect((await screen.findByTestId('kb-vote-done')).textContent).toContain(
      'You said this article helped',
    );
    fireEvent.click(screen.getByTestId('kb-vote-change'));
    expect(await screen.findByTestId('kb-vote-yes')).toBeDefined();
  });
});

describe('The Feedback tab', () => {
  it('approvers who may not edit see the score and what readers said, never who', async () => {
    const fake = open(
      { ...READER, can_approve: true },
      {
        [`GET ${SCORES}`]: {
          body: {
            helpful: 3,
            not_helpful: 1,
            versions: [
              { version_id: VERSION.id, language: 'en', number: 1, helpful: 3, not_helpful: 1 },
            ],
            feedback: [
              {
                version_number: 1,
                language: 'en',
                reason: 'steps_did_not_work',
                comment: 'Step 3 fails.',
                at: '2026-11-03T08:00:00Z',
              },
            ],
          },
        },
      },
    );
    render(<App />);
    fireEvent.click(await screen.findByRole('tab', { name: 'Feedback' }));
    expect((await screen.findByTestId('kb-feedback-score')).textContent).toBe(
      '3 of 4 readers found the current version helpful.',
    );
    const item = screen.getByTestId('kb-feedback-item');
    expect(item.textContent).toContain('The steps did not work');
    expect(item.textContent).toContain('Step 3 fails.');
    expect(fake.find('GET', FEEDBACK)).toHaveLength(0);
  });

  it("editors see readers' feedback with who said it, newest first (REQ-KB-070)", async () => {
    open(EDITOR, {
      [`GET ${SCORES}`]: { body: NO_SCORES },
      [`GET ${FEEDBACK}`]: feedbackPage([AISHA]),
    });
    render(<App />);
    fireEvent.click(await screen.findByRole('tab', { name: 'Feedback' }));
    const item = await screen.findByTestId('kb-owner-feedback-item');
    expect(item.textContent).toContain('Aisha Requester');
    expect(item.textContent).toContain('The steps did not work');
    expect(item.textContent).toContain('Version 1');
    expect(item.textContent).toContain('Step 3 fails.');
    expect(item.textContent).not.toContain('@');
  });

  it('the owner sees the list even without edit rights, and an empty list says so', async () => {
    const fake = open(
      { ...READER, owner_id: '01900000-0000-7000-8000-000000000101' },
      { [`GET ${FEEDBACK}`]: feedbackPage([]) },
    );
    render(<App />);
    fireEvent.click(await screen.findByRole('tab', { name: 'Feedback' }));
    expect(
      await screen.findByText('No reader has said “not helpful” with a comment yet.'),
    ).toBeDefined();
    expect(fake.find('GET', SCORES)).toHaveLength(0); // scores stay with editors and approvers
  });

  it('reads right to left in Arabic, the name and comment kept whole', async () => {
    open(
      EDITOR,
      {
        [`GET ${SCORES}`]: { body: NO_SCORES },
        [`GET ${FEEDBACK}`]: feedbackPage([AISHA]),
      },
      fakeSession({ locale: 'ar' }),
    );
    render(<App />);
    fireEvent.click(await screen.findByRole('tab', { name: 'الملاحظات' }));
    const item = await screen.findByTestId('kb-owner-feedback-item');
    await waitFor(() => {
      expect(document.documentElement.dir).toBe('rtl');
    });
    expect(item.textContent).toContain('Aisha Requester');
    expect(item.textContent).toContain('Step 3 fails.');
    expect(item.querySelectorAll('bdi')).toHaveLength(2); // name and comment isolated
  });

  it('pages on with Show more', async () => {
    const fake = open(EDITOR, {
      [`GET ${SCORES}`]: { body: NO_SCORES },
      [`GET ${FEEDBACK}`]: feedbackPage([AISHA], 'next-page'),
    });
    render(<App />);
    fireEvent.click(await screen.findByRole('tab', { name: 'Feedback' }));
    fireEvent.click(await screen.findByTestId('kb-owner-feedback-more'));
    await waitFor(() => {
      expect(fake.find('GET', FEEDBACK)).toHaveLength(2);
    });
  });

  it('readers who may not edit are told who sees scores, and nothing is fetched', async () => {
    const fake = open(READER);
    render(<App />);
    fireEvent.click(await screen.findByRole('tab', { name: 'Feedback' }));
    expect(
      await screen.findByText(
        'Scores and feedback are shown to those who edit or approve this article.',
      ),
    ).toBeDefined();
    expect(fake.find('GET', SCORES)).toHaveLength(0);
  });
});
