import { render, screen, within } from '@testing-library/react';
import type { ReactNode } from 'react';
import { describe, expect, it } from 'vitest';

import { AppearanceProvider, TAG_TONES, contrastRatio } from '@supportx/ui';

import { ApprovalTag, SlaBadge, StatusSlaCard, type SlaFields } from './RecordGlance';

// The panel's first card (QA 12-12, Haider): status, priority and SLA at a glance, shared by
// incidents, service requests and changes.

const format = (iso: string | null) => iso ?? '';
const shown = (node: ReactNode, locale: 'en' | 'ar' = 'en') =>
  render(<AppearanceProvider initialLocale={locale}>{node}</AppearanceProvider>);
const POLICY = '01a1a2b3-0000-7000-8000-0000000051a1';
const HOUR = 3_600_000;
const iso = (offset: number) => new Date(Date.now() + offset).toISOString();
const tone = (el: HTMLElement) => el.querySelector('[data-tone]')?.getAttribute('data-tone');

const SLA: SlaFields = {
  sla_policy_id: POLICY,
  first_response_due_at: null,
  first_response_sla_state: null,
  first_responded_at: null,
  resolution_due_at: null,
  resolution_sla_state: null,
  resolved_at: null,
};

describe('SlaBadge', () => {
  it('counts down in blue while running, as a timer not read every minute', () => {
    shown(
      <SlaBadge
        dueAt={iso(5 * HOUR)}
        state="running"
        metAt={null}
        breached={false}
        format={format}
        testId="b"
      />,
    );
    const badge = screen.getByTestId('b');
    expect(badge.getAttribute('data-state')).toBe('running');
    expect(tone(badge)).toBe('info');
    expect(badge.textContent).toMatch(/^Due in 4 h 5\d min/);
    expect(within(badge).getByRole('timer').getAttribute('aria-live')).toBe('off');
  });

  it('turns amber past its warning point', () => {
    shown(
      <SlaBadge
        dueAt={iso(HOUR)}
        state="warning"
        metAt={null}
        breached={false}
        format={format}
        testId="b"
      />,
    );
    expect(tone(screen.getByTestId('b'))).toBe('warning');
  });

  it('turns red and says by how much once overdue, even before the server says breached', () => {
    shown(
      <SlaBadge
        dueAt={iso(-26 * HOUR)}
        state="running"
        metAt={null}
        breached={false}
        format={format}
        testId="b"
      />,
    );
    const badge = screen.getByTestId('b');
    expect(badge.getAttribute('data-state')).toBe('breached');
    expect(tone(badge)).toBe('error');
    expect(badge.textContent).toMatch(/^Overdue by 1 d 2 h/);
  });

  it('is grey with no countdown while paused', () => {
    shown(
      <SlaBadge
        dueAt={iso(HOUR)}
        state="paused"
        metAt={null}
        breached={false}
        format={format}
        testId="b"
      />,
    );
    const badge = screen.getByTestId('b');
    expect(tone(badge)).toBe('default');
    expect(within(badge).queryByRole('timer')).toBeNull();
  });

  it('is green when met on time and red when met late, compared as moments', () => {
    shown(
      <>
        <SlaBadge
          dueAt="2026-12-12T12:00:00Z"
          state="met"
          metAt="2026-12-12T16:30:00+05:00"
          breached={false}
          format={format}
          testId="on"
        />
        <SlaBadge
          dueAt="2026-12-12T12:00:00Z"
          state="met"
          metAt="2026-12-12T17:30:00+05:00"
          breached={false}
          format={format}
          testId="late"
        />
      </>,
    );
    expect(screen.getByTestId('on').getAttribute('data-state')).toBe('met_on_time');
    expect(tone(screen.getByTestId('on'))).toBe('success');
    expect(screen.getByTestId('late').getAttribute('data-state')).toBe('met_late');
    expect(tone(screen.getByTestId('late'))).toBe('error');
  });

  it('says its state politely to screen readers, in Arabic too', () => {
    shown(
      <SlaBadge
        dueAt={iso(HOUR)}
        state="warning"
        metAt={null}
        breached={false}
        format={format}
        testId="b"
      />,
      'ar',
    );
    const polite = screen.getByTestId('b').querySelector('[aria-live="polite"]');
    expect(polite?.textContent).not.toBe('');
    expect(polite?.textContent).not.toContain('warning'); // a label, never the code (rule d)
  });
});

describe('ApprovalTag', () => {
  it.each([
    ['approved', 'success', 'Approved'],
    ['rejected', 'error', 'Rejected'],
    ['pending', 'warning', 'Awaiting approval'],
  ])('%s reads in its tone with its words', (status, expected, words) => {
    shown(<ApprovalTag status={status} testId="a" />);
    const tag = screen.getByTestId('a');
    expect(tone(tag)).toBe(expected);
    expect(tag.textContent).toBe(words);
  });
});

describe('StatusSlaCard', () => {
  it('shows status, priority, both targets and the closure code once closed', () => {
    shown(
      <StatusSlaCard
        testId="g"
        item={{ ...SLA, first_response_due_at: iso(HOUR), resolution_due_at: iso(9 * HOUR) }}
        statusTag={<span>In progress</span>}
        priorityTag={<span>P3 – Medium</span>}
        closure="Fixed"
        format={format}
      />,
    );
    const card = screen.getByTestId('g');
    expect(card.textContent).toContain('In progress');
    expect(card.textContent).toContain('P3 – Medium');
    expect(screen.getByTestId('g-response')).toBeDefined();
    expect(screen.getByTestId('g-resolution')).toBeDefined();
    expect(screen.getByTestId('g-closure').textContent).toBe('Fixed');
  });

  it('says no SLA applies instead of empty targets', () => {
    shown(
      <StatusSlaCard
        testId="g"
        item={{ ...SLA, sla_policy_id: null }}
        statusTag="x"
        format={format}
      />,
    );
    expect(screen.getByTestId('g').textContent).toContain('No SLA applies');
    expect(screen.queryByTestId('g-response')).toBeNull();
  });

  it('shows an approval only when there is one to show', () => {
    const { rerender } = shown(
      <StatusSlaCard testId="g" item={SLA} statusTag="x" approval="not_needed" format={format} />,
    );
    expect(screen.queryByTestId('g-approval')).toBeNull();
    rerender(
      <AppearanceProvider>
        <StatusSlaCard testId="g" item={SLA} statusTag="x" approval="approved" format={format} />
      </AppearanceProvider>,
    );
    expect(screen.getByTestId('g-approval').textContent).toBe('Approved');
  });
});

describe('the badge tones', () => {
  // Measured directly: axe skips contrast on Arabic text (lane C memory), so the tones the
  // badges use are checked against their own fills in every mode.
  for (const mode of ['light', 'dark', 'high_contrast'] as const) {
    for (const t of ['default', 'info', 'success', 'warning', 'error'] as const) {
      it(`${t} reads at 4.5:1 or more in ${mode}`, () => {
        const c = TAG_TONES[mode][t];
        expect(contrastRatio(c.color, c.background)).toBeGreaterThanOrEqual(4.5);
      });
    }
  }
});
