import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen } from '@testing-library/react';
import type { ReactNode } from 'react';
import { describe, expect, it } from 'vitest';

import { queryKeys, type CiHealth } from '@supportx/api-client';
import type { Locale } from '@supportx/labels';
import { AppearanceProvider } from '@supportx/ui';

import { CiHealthChip } from './CiHealthChip';

// REQ-CMDB-012: a CI's health from MonetX as a chip; the state in words (never colour alone),
// the open MonetX problems, "Health unavailable" when MonetX couldn't be read (AC2), and nothing
// for a CI MonetX doesn't watch.

const CI = 'a0000000-0000-7000-8000-000000000003';

function health(state: string, extra: Partial<CiHealth> = {}): CiHealth {
  return { ci_id: CI, state, since: null, problem_count: 0, reason: null, ...extra };
}

function show(ui: ReactNode, locale: Locale = 'en') {
  const client = new QueryClient();
  // Signed out: dates use the browser's zone, and nothing is fetched.
  client.setQueryData(queryKeys.session, null);
  return render(
    <QueryClientProvider client={client}>
      <AppearanceProvider initialLocale={locale}>{ui}</AppearanceProvider>
    </QueryClientProvider>,
  );
}

describe('REQ-CMDB-012: the health chip', () => {
  it.each([
    ['up', 'Up', 'success'],
    ['degraded', 'Degraded', 'warning'],
    ['down', 'Down', 'error'],
    ['unknown', 'Unknown', 'default'],
  ])('says %s in words, in its tone, with an accessible name', (state, words, tone) => {
    show(<CiHealthChip health={health(state)} />);
    const chip = screen.getByTestId('ci-health');
    expect(chip.textContent).toContain(words);
    expect(chip.getAttribute('data-state')).toBe(state);
    expect(chip.getAttribute('aria-label')).toBe(`Health from MonetX: ${words}`);
    expect(chip.querySelector(`[data-tone="${tone}"]`)).not.toBeNull();
    expect(screen.queryByTestId('ci-health-problems')).toBeNull();
  });

  it('counts the open MonetX problems when there are any', () => {
    show(<CiHealthChip health={health('down', { problem_count: 2 })} />);
    expect(screen.getByTestId('ci-health-problems').textContent).toContain('2 problems');
    expect(screen.getByTestId('ci-health').getAttribute('aria-label')).toBe(
      'Health from MonetX: Down, 2 open MonetX problems',
    );
  });

  it('says since when in a tooltip, in the shared date format', async () => {
    show(<CiHealthChip health={health('degraded', { since: '2026-11-10T09:00:00Z' })} focusable />);
    const chip = screen.getByTestId('ci-health');
    expect(chip.getAttribute('tabindex')).toBe('0');
    fireEvent.mouseEnter(chip);
    expect(await screen.findByText(/^Since .*2026/)).not.toBeNull();
  });

  it('shows nothing for a CI MonetX does not watch, or one not read yet', () => {
    const { container } = show(
      <>
        <CiHealthChip health={health('unmonitored')} />
        <CiHealthChip />
      </>,
    );
    expect(container.querySelector('[data-testid^="ci-health"]')).toBeNull();
    expect(container.querySelector('.ant-tag')).toBeNull();
  });

  it('AC2: says "Health unavailable" when MonetX could not be read', () => {
    show(<CiHealthChip health={health('unknown', { reason: 'monitoring_unreachable' })} />);
    expect(screen.getByTestId('ci-health').textContent).toContain('Health unavailable');
    expect(screen.queryByTestId('ci-health-unavailable')).not.toBeNull();
  });

  it('AC2: a failed read is unavailable too, whatever was read before', () => {
    show(<CiHealthChip health={health('up')} unavailable />);
    expect(screen.getByTestId('ci-health').textContent).toContain('Health unavailable');
  });

  it('reads in Arabic, with no raw code', () => {
    show(<CiHealthChip health={health('down', { problem_count: 3 })} />, 'ar');
    const chip = screen.getByTestId('ci-health');
    expect(chip.textContent).toContain('متوقف');
    expect(chip.textContent).not.toMatch(/down|monitoring_health/);
  });
});
