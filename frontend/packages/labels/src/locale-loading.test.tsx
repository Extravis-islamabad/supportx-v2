import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { forgetLocalesForTests, loadAllLocales } from './label';
import { LabelsProvider } from './react';
import { useLocaleStatus } from './localeStatus';
import { useLabels } from './useLabels';

function Probe() {
  const t = useLabels();
  const { unavailable, retry } = useLocaleStatus();
  return (
    <>
      <span data-testid="text">{t('actions.save')}</span>
      <span data-testid="status">{unavailable ?? 'ok'}</span>
      <button onClick={retry}>retry</button>
    </>
  );
}

describe('Arabic and Urdu on demand (REQ-PRT-023)', () => {
  afterEach(async () => {
    cleanup();
    vi.doUnmock('./resources/ar');
    vi.resetModules();
    await loadAllLocales(); // the other tests expect every language at hand
  });

  it('shows nothing before Arabic is in, then Arabic: never English first', async () => {
    forgetLocalesForTests();
    const { container } = render(
      <LabelsProvider locale="ar">
        <Probe />
      </LabelsProvider>,
    );
    expect(container.textContent).toBe(''); // no "Save" flash
    expect(await screen.findByText('حفظ')).toBeTruthy();
    expect(screen.getByTestId('status').textContent).toBe('ok');
  });

  it('a language that cannot load shows English with the reason, then retries', async () => {
    forgetLocalesForTests();
    vi.doMock('./resources/ar', () => {
      throw new Error('offline');
    });
    render(
      <LabelsProvider locale="ar">
        <Probe />
      </LabelsProvider>,
    );
    expect(await screen.findByText('Save')).toBeTruthy(); // English, never a raw key
    expect(screen.getByTestId('status').textContent).toBe('ar');
    // Back online: the next navigation's retry brings Arabic.
    vi.doUnmock('./resources/ar');
    await act(async () => {
      screen.getByRole('button').click();
      await Promise.resolve();
    });
    expect(await screen.findByText('حفظ')).toBeTruthy();
    expect(screen.getByTestId('status').textContent).toBe('ok');
  });
});
