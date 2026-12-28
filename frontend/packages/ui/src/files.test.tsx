import { fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { FileRules, StoredFile } from '@supportx/api-client';
import { fakeApi } from '@supportx/api-client/testing';
import { label } from '@supportx/labels';

import { Attachments, extensionOf, FileStateTag, formatSize, refusal } from './files';
import { RichTextView } from './richtext';
import { inlineImageIds } from './richtext/inlineImage';
import { renderUi } from './test/render';

const t = (key: string, params?: Record<string, unknown>) => label(key, 'en', params as never);

const RULES: FileRules = {
  max_file_mb: 1,
  max_batch: 2,
  blocked_extensions: ['exe', 'js'],
  version: 1,
};

function stored(overrides: Partial<StoredFile> = {}): StoredFile {
  return {
    id: '01a17826-97b9-747c-b630-0d20263b86e9',
    name: 'report.pdf',
    size: 2_400_000,
    content_type: 'application/pdf',
    kind: 'pdf',
    state: 'clean',
    openable: true,
    previewable: true,
    has_thumbnail: false,
    owner_type: 'work_item',
    owner_id: '01a17826-9745-76b0-91c1-3930c5929a68',
    record_type: 'incident',
    record_id: '01a17826-9745-76b0-91c1-3930c5929a68',
    inline: false,
    uploaded_by: null,
    created_at: '2026-10-26T10:00:00Z',
    version: 1,
    ...overrides,
  };
}

describe('file rules in the browser (REQ-INC-079 AC2)', () => {
  it('refuses too-large and blocked files before sending, with the limit in words', () => {
    const big = new File([new Uint8Array(1_000_001)], 'video.mp4');
    expect(refusal(big, RULES, t)).toBe('video.mp4 is larger than the limit of 1 MB.');
    const script = new File(['x'], 'run.JS');
    expect(refusal(script, RULES, t)).toBe('run.JS: files of this type (.js) are not allowed.');
    expect(refusal(new File(['x'], 'notes.txt'), RULES, t)).toBeNull();
    expect(refusal(big, undefined, t)).toBeNull(); // the server still checks
  });

  it('reads extensions and sizes like the API', () => {
    expect(extensionOf('archive.tar.GZ')).toBe('gz');
    expect(extensionOf('.bashrc')).toBe('');
    expect(extensionOf('README')).toBe('');
    expect(formatSize(2_400_000, 'en')).toBe('2.4 MB');
    // QA-1221-4: bytes in words, with their plural, in every language (never "402 byte").
    expect(formatSize(512, 'en')).toBe('512 bytes');
    expect(formatSize(1, 'en')).toBe('1 byte');
    expect(formatSize(402, 'ur')).toContain('بائٹس');
    expect(formatSize(402, 'ur')).not.toContain('byte');
    expect(formatSize(402, 'ar')).toContain('بايت');
    expect(formatSize(2_400_000, 'ar')).not.toContain('MB'); // the unit in Arabic
  });
});

describe('Attachments', () => {
  it('shows each file with its state in words; only ready files open', () => {
    const fake = fakeApi({ 'GET /api/v1/files/settings/rules': { body: RULES } });
    renderUi(
      <Attachments
        files={[
          stored(),
          stored({
            id: '01a17826-97b9-747c-b630-0d20263b86ea',
            name: 'eicar.txt',
            state: 'infected',
            openable: false,
            previewable: false,
            kind: 'other',
          }),
        ]}
        canRemove
      />,
    );
    expect(screen.getByText('Ready')).toBeTruthy();
    expect(screen.getByText('Blocked: malware found')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Preview: report.pdf' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Download: report.pdf' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Download: eicar.txt' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Delete: eicar.txt' })).toBeTruthy();
    // No target: nothing can be added here.
    expect(document.querySelector('input[type="file"]')).toBeNull();
    fake.restore();
  });

  it('refuses a too-large file on the spot and lists why', async () => {
    const fake = fakeApi({ 'GET /api/v1/files/settings/rules': { body: RULES } });
    renderUi(
      <Attachments
        files={[]}
        target={{ ownerType: 'work_item', ownerId: '01a17826-9745-76b0-91c1-3930c5929a68' }}
      />,
    );
    await waitFor(() => {
      expect(
        screen.getByText(
          'Up to 1 MB each. Files are checked for malware before anyone can open them.',
        ),
      ).toBeTruthy();
    });
    const input = document.querySelector('input[type="file"]');
    expect(input).not.toBeNull();
    fireEvent.change(input as HTMLInputElement, {
      target: { files: [new File([new Uint8Array(1_000_001)], 'huge.iso')] },
    });
    // Other alerts (a notification from an earlier test's request) may be on the page too.
    await waitFor(() => {
      expect(screen.getAllByRole('alert').map((a) => a.textContent)).toContain(
        'huge.iso is larger than the limit of 1 MB.',
      );
    });
    expect(fake.calls.some((c) => c.method === 'POST')).toBe(false);
    fake.restore();
  });

  it('an upload in progress shows its name in its own direction (#1072 follow-up)', async () => {
    // An upload that never finishes: the row stays "in progress" for the check.
    class PendingRequest {
      upload: { onprogress: ((event: ProgressEvent) => void) | null } = { onprogress: null };
      open() {
        return undefined;
      }
      setRequestHeader() {
        return undefined;
      }
      send() {
        return undefined;
      }
      abort() {
        return undefined;
      }
    }
    vi.stubGlobal('XMLHttpRequest', PendingRequest);
    const fake = fakeApi({ 'GET /api/v1/files/settings/rules': { body: RULES } });
    renderUi(
      <Attachments
        files={[]}
        target={{ ownerType: 'work_item', ownerId: '01a17826-9745-76b0-91c1-3930c5929a68' }}
      />,
      { locale: 'ar' },
    );
    const input = await waitFor(() => {
      const found = document.querySelector('input[type="file"]');
      expect(found).not.toBeNull();
      return found as HTMLInputElement;
    });
    const name = 'تقرير-الربع-الرابع.pdf';
    fireEvent.change(input, { target: { files: [new File(['x'], name)] } });
    const row = await screen.findByTestId('file-upload-pending');
    const shown = row.querySelector('bdi');
    expect(shown?.textContent).toBe(name);
    expect(shown?.getAttribute('dir')).toBe('auto');
    fake.restore();
    vi.unstubAllGlobals();
  });

  it('marks a private note’s files as staff only', () => {
    const fake = fakeApi({ 'GET /api/v1/files/settings/rules': { body: RULES } });
    renderUi(<Attachments files={[stored()]} staffOnly />);
    expect(screen.getByText('Staff only')).toBeTruthy();
    fake.restore();
  });
});

describe('file states', () => {
  it.each([
    ['scanning', 'Checking for malware'],
    ['scan_failed', 'Could not be checked'],
    ['not_scanned', 'Not scanned'],
  ] as const)('%s reads "%s" (and in Arabic)', (state, english) => {
    const { unmount } = renderUi(<FileStateTag state={state} />);
    expect(screen.getByRole('status').textContent).toBe(english);
    unmount();
    renderUi(<FileStateTag state={state} />, { locale: 'ar' });
    expect(screen.getByRole('status').textContent).not.toBe(english);
  });
});

describe('inline images (REQ-INC-064 AC2)', () => {
  it('finds the file IDs to attach when saving', () => {
    const html =
      '<p>see</p><img data-file-id="01a17826-97b9-747c-b630-0d20263b86e9" alt="x"><img alt="y">';
    expect(inlineImageIds(html)).toEqual(['01a17826-97b9-747c-b630-0d20263b86e9']);
  });

  it('shows stored images through the files API and nothing else', () => {
    renderUi(
      <RichTextView
        html='<p><img data-file-id="01a17826-97b9-747c-b630-0d20263b86e9" alt="Pasted image"><img data-file-id="nope" alt="bad"></p>'
        testId="view"
      />,
    );
    const images = screen.getByTestId('view').querySelectorAll('img');
    expect(images[0]?.getAttribute('src')).toBe(
      '/api/v1/files/01a17826-97b9-747c-b630-0d20263b86e9/inline',
    );
    expect(images[1]?.getAttribute('src')).toBeNull();
  });
});

describe('attachments in a portal preview (PRT-032)', () => {
  it('are disabled with the reason, and no download link is ever made', () => {
    const fake = fakeApi({});
    try {
      renderUi(<Attachments files={[stored()]} lockedReason="Not available while previewing" />);
      const download = screen.getByRole('button', { name: /Download: report\.pdf/ });
      expect((download as HTMLButtonElement).disabled).toBe(true);
      fireEvent.click(download);
      expect(fake.calls.some((c) => c.path.endsWith('/link'))).toBe(false);
      const preview = screen.getByRole('button', { name: /Preview: report\.pdf/ });
      expect((preview as HTMLButtonElement).disabled).toBe(true);
    } finally {
      fake.restore();
    }
  });
});

describe('attachments on a phone (QA-1222-8)', () => {
  function phone() {
    vi.stubGlobal('matchMedia', (query: string) => {
      const min = /min-width:\s*([\d.]+)px/.exec(query);
      const max = /max-width:\s*([\d.]+)px/.exec(query);
      const matches =
        (min === null || 390 >= Number(min[1])) && (max === null || 390 <= Number(max[1]));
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
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it.each(['en', 'ar'] as const)(
    'put the actions on their own row under the name, which wraps at the edge (%s)',
    async (locale) => {
      phone();
      fakeApi({ 'GET /api/v1/files/settings/rules': { body: RULES } });
      const name = 'QA-1221-licence-agreement-with-a-long-name.pdf';
      const { container } = renderUi(<Attachments files={[stored({ name })]} canRemove />, {
        locale,
      });
      await waitFor(() => {
        expect(container.querySelector('.ant-list-vertical')).not.toBeNull();
      });
      const row = screen.getByTestId(`file-${stored().id}`);
      const actions = row.querySelector('.ant-list-item-action');
      const meta = row.querySelector('.ant-list-item-meta');
      expect(actions).not.toBeNull();
      // Below the name, size and state, not beside them.
      expect(meta?.compareDocumentPosition(actions as Node)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
      // The name is isolated in its own direction (jsdom lays nothing out, so the browser's
      // bidi algorithm is trusted for where ".pdf" lands; this pins the markup that drives it).
      const shown = screen.getByText(name);
      expect(shown.tagName).toBe('BDI');
      expect(shown.getAttribute('dir')).toBe('auto');
      expect(shown.parentElement?.style.overflowWrap).toBe('anywhere');
      if (locale === 'ar') expect(container.querySelector('.ant-list-rtl')).not.toBeNull();
    },
  );
});
