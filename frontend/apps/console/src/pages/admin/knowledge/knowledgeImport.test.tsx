import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import type { KbImport } from '@supportx/api-client';
import { en } from '@supportx/labels';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';

import { App } from '../../../App';
import { consoleApi, fakeSession } from '../../../test/api';
import { columnText, failureText, rowProblemText } from './importText';

// Admin › Import articles (WP-060 S7; REQ-KB-088): upload, a dry run whose rows show in words,
// then the run with If-Match; the history; Arabic and Urdu read right to left.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const t = ((key: string, params: Record<string, string | number> = {}) =>
  ((en as Record<string, string>)[key] ?? key).replace(/\{\{(\w+)\}\}/g, (_, name: string) =>
    String(params[name] ?? ''),
  )) as never;

const ME = '01900000-0000-7000-8000-000000000101';
const grant = (key: string) => ({ key, scope: 'all', scopes: ['all'], conditional: false });

const CHECKED: KbImport = {
  id: '01900000-0000-7000-8000-0000000c1001',
  mode: 'create',
  dry_run: true,
  publish: false,
  file_name: 'articles.csv',
  file_format: 'csv',
  file_id: '01900000-0000-7000-8000-0000000f1001',
  status: 'checked',
  total: 3,
  processed: 3,
  created_count: 2,
  updated_count: 0,
  failed_count: 1,
  topics_planned: 2,
  topics_created: [],
  problems: [{ row: 4, field: 'topic_path', code: 'topic_too_deep' }],
  results: [
    { row: 2, outcome: 'created', new_topics: 2 },
    { row: 3, outcome: 'created', new_topics: 0 },
  ],
  failure: null,
  failure_detail: null,
  created_by: ME,
  created_at: '2026-12-02T08:00:00Z',
  checked_at: '2026-12-02T08:00:05Z',
  finished_at: null,
  version: 4,
};

function importApi({
  permissions = ['knowledge.view', 'knowledge.import'],
  locale = 'en',
  routes = {},
}: {
  permissions?: string[];
  locale?: 'en' | 'ar' | 'ur';
  routes?: Record<string, unknown>;
} = {}) {
  const fake = consoleApi({
    me: fakeSession(
      { roles: ['tenant_admin'], locale },
      { permissions: permissions.map(grant) as never },
    ),
    routes: {
      'GET /api/v1/knowledge/imports': { body: [] },
      ...routes,
    },
  });
  restore = fake.restore;
  return fake;
}

describe('console: knowledge article import (WP-060 S7)', () => {
  it('columns, row problems and failures are words, never codes', () => {
    expect(columnText(t, 'topic_path')).toBe('Topic path');
    expect(columnText(t, 'row')).toBe('Whole row');
    expect(rowProblemText(t, 'topic_too_deep')).toBe('Topics can be at most 6 levels deep.');
    expect(rowProblemText(t, 'kb_draft_in_review')).toBe(en['errors.kb_draft_in_review']);
    expect(rowProblemText(t, 'no_such_code')).toBe(en['errors.internal_error']);
    expect(failureText(t, { ...CHECKED, failure: 'missing_column', failure_detail: 'title' })).toBe(
      'The file needs the column Title.',
    );
    expect(failureText(t, { ...CHECKED, failure: 'importer_inactive' })).toBe(
      'The person who started this import is no longer active, so it was not run.',
    );
    expect(failureText(t, { ...CHECKED, failure: 'too_many_rows' })).toBe(
      'The file has more than 10,000 rows.',
    );
  });

  it('upload, a dry run with each row in words, then the run with If-Match', async () => {
    window.history.pushState({}, '', '/admin/knowledge-import');
    const fake = importApi({
      routes: {
        'POST /api/v1/knowledge/imports': {
          status: 201,
          body: {
            ...CHECKED,
            status: 'queued',
            processed: 0,
            results: [],
            problems: [],
            version: 1,
          },
        },
        [`GET /api/v1/knowledge/imports/${CHECKED.id}`]: { body: CHECKED },
        [`POST /api/v1/knowledge/imports/${CHECKED.id}/run`]: {
          body: { ...CHECKED, dry_run: false, status: 'queued', version: 5 },
        },
      },
    });
    render(<App />);
    const page = await screen.findByTestId('kb-import-page');
    await waitFor(() => {
      expect(page.textContent).toContain('up to 5 MB and 10,000 rows');
    });
    expect(within(page).getByTestId('kb-import-sample').getAttribute('download')).toBe(
      'knowledge-import-sample.csv',
    );
    fireEvent.click(within(page).getByTestId('kb-import-publish-tick'));
    // The fake API reads every body as JSON: the file's content here is "1".
    fireEvent.change(within(page).getByTestId('kb-import-file'), {
      target: { files: [new File(['1'], 'articles.csv')] },
    });
    fireEvent.click(within(page).getByTestId('kb-import-check'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/knowledge/imports')).toHaveLength(1);
    });
    const upload = fake.find('POST', '/api/v1/knowledge/imports')[0];
    expect(upload?.url.searchParams.get('dry_run')).toBe('true');
    expect(upload?.url.searchParams.get('mode')).toBe('create');
    expect(upload?.url.searchParams.get('publish')).toBe('true');
    expect(upload?.url.searchParams.get('name')).toBe('articles.csv');
    expect(upload?.headers.get('Idempotency-Key')).not.toBeNull();
    expect((await screen.findByTestId('kb-import-counts')).textContent).toBe(
      'Would create 2 and update 0. Rows with problems: 1.',
    );
    expect(screen.getByTestId('kb-import-topics').textContent).toBe(
      'New topics it would create: 2',
    );
    // Publishing was asked but not allowed: the server says drafts, and so does the page.
    expect(screen.getByTestId('kb-import-publish').textContent).toBe(
      'Articles are saved as drafts.',
    );
    const problems = screen.getByTestId('kb-import-problems');
    expect(problems.textContent).toContain('Topic path');
    expect(problems.textContent).toContain('Topics can be at most 6 levels deep.');
    expect(problems.textContent).not.toContain('topic_too_deep');
    expect(screen.getByTestId('kb-import-results').textContent).toContain('Created');
    fireEvent.click(screen.getByTestId('kb-import-run'));
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/knowledge/imports/${CHECKED.id}/run`)).toHaveLength(1);
    });
    expect(
      fake.find('POST', `/api/v1/knowledge/imports/${CHECKED.id}/run`)[0]?.headers.get('If-Match'),
    ).toBe('"4"');
  });

  it('a file over 5 MB is refused in words before any upload', async () => {
    window.history.pushState({}, '', '/admin/knowledge-import');
    const fake = importApi();
    render(<App />);
    const huge = new File(['1'], 'huge.csv');
    Object.defineProperty(huge, 'size', { value: 5 * 1024 * 1024 + 1 });
    fireEvent.change(await screen.findByTestId('kb-import-file'), { target: { files: [huge] } });
    fireEvent.click(screen.getByTestId('kb-import-check'));
    const shown = await screen.findByTestId('kb-import-problem');
    expect(shown.textContent).toContain('The file is larger than 5 MB.');
    expect(fake.find('POST', '/api/v1/knowledge/imports')).toHaveLength(0);
  });

  it('the history shows each import with its file, status and counts in words', async () => {
    window.history.pushState({}, '', '/admin/knowledge-import');
    importApi({
      routes: {
        'GET /api/v1/knowledge/imports': {
          body: [{ ...CHECKED, dry_run: false, status: 'done', checked_at: null }],
        },
      },
    });
    render(<App />);
    const history = await screen.findByTestId('kb-import-history');
    await waitFor(() => {
      expect(history.textContent).toContain('articles.csv');
    });
    expect(history.textContent).toContain('Finished');
    expect(history.textContent).toContain('Created 2, updated 0, problems 1');
    expect(within(history).getByTestId(`kb-import-download-${CHECKED.id}`)).toBeDefined();
    expect(history.textContent).not.toContain('done');
  });

  it('a purged file shows as removed, with no download', async () => {
    window.history.pushState({}, '', '/admin/knowledge-import');
    importApi({
      routes: {
        'GET /api/v1/knowledge/imports': {
          body: [
            {
              ...CHECKED,
              status: 'done',
              file_id: null,
              file_purged_at: '2027-03-02T00:00:00Z',
            },
          ],
        },
      },
    });
    render(<App />);
    const removed = await screen.findByTestId(`kb-import-purged-${CHECKED.id}`);
    expect(removed.textContent).toBe('File removed after 90 days');
    expect(screen.queryByTestId(`kb-import-download-${CHECKED.id}`)).toBeNull();
  });

  it('without knowledge.import the page says so', async () => {
    window.history.pushState({}, '', '/admin/knowledge-import');
    importApi({ permissions: ['knowledge.view', 'knowledge.manage_settings'] });
    render(<App />);
    await waitFor(() => {
      expect(screen.queryByTestId('kb-import-page')).toBeNull();
    });
    expect(await screen.findByText('Import articles')).toBeDefined();
  });

  it('reads right to left in Arabic and Urdu, with no codes', async () => {
    for (const locale of ['ar', 'ur'] as const) {
      window.history.pushState({}, '', '/admin/knowledge-import');
      const fake = importApi({ locale });
      const { unmount } = render(<App />);
      const page = await screen.findByTestId('kb-import-page');
      await waitFor(() => {
        expect(document.documentElement.getAttribute('dir')).toBe('rtl');
      });
      expect(page.textContent).toContain(locale === 'ar' ? 'تنزيل الملف النموذجي' : 'نمونہ فائل');
      expect(page.textContent).not.toMatch(/kb_import|knowledge\.import/);
      unmount();
      fake.restore();
    }
  });
});
