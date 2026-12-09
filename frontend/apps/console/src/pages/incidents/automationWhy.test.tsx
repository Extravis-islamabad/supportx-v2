import { renderHook } from '@testing-library/react';
import type { ReactNode } from 'react';
import { describe, expect, it } from 'vitest';

import { LabelsProvider } from '@supportx/labels';

import { useAutomationWhy } from './automationWhy';

const BILAL = '01900000-0000-7000-8000-0000000003c2';
const people = { [BILAL]: { display_name: 'Bilal Ahmed', email: 'bilal@demo.test' } };

describe('the why-line of an automated change', () => {
  it('D-154 rules: a step that could not assign its person says who and why', () => {
    const { result } = renderHook(() => useAutomationWhy(), {
      wrapper: ({ children }: { children: ReactNode }) => (
        <LabelsProvider locale="en">{children}</LabelsProvider>
      ),
    });
    const why = result.current(
      {
        kind: 'sla_escalation',
        target: 'resolution',
        level: 2,
        unavailable: 'away',
        person_id: BILAL,
      },
      people,
    );
    expect(why).toContain('level 2');
    expect(why).toContain('Bilal Ahmed is Away, so it went to the group with nobody on it');
    const rule = result.current(
      {
        kind: 'business_rule',
        rule: 'Send to Bilal',
        unavailable: 'not_in_group',
        person_id: BILAL,
      },
      people,
    );
    expect(rule).toContain('Send to Bilal');
    expect(rule).toContain('not in that group any more');
    // A code the screen does not know is never shown.
    expect(
      result.current(
        { kind: 'business_rule', rule: 'R', unavailable: 'zzz', person_id: BILAL },
        people,
      ),
    ).not.toContain('zzz');
  });

  it("REQ-ASG-013: routing by the record's site, and a category group serving another site", () => {
    const { result } = renderHook(() => useAutomationWhy(), {
      wrapper: ({ children }: { children: ReactNode }) => (
        <LabelsProvider locale="en">{children}</LabelsProvider>
      ),
    });
    expect(result.current({ kind: 'routing', reason: 'site', serves_site: true }, {})).toBe(
      "Routed to a group that serves the record's site.",
    );
    expect(result.current({ kind: 'routing', reason: 'category', serves_site: false }, {})).toBe(
      "Routed to the category's group, which does not serve the record's site.",
    );
    // Serving the site, or no site on the record: the plain category line, as before.
    expect(result.current({ kind: 'routing', reason: 'category', serves_site: true }, {})).toBe(
      "Routed to the category's group.",
    );
    expect(result.current({ kind: 'routing', reason: 'category' }, {})).toBe(
      "Routed to the category's group.",
    );
  });
});

describe('REQ-ASG-015: who auto-assignment considered', () => {
  it('names each member with why, only when the server sent them (automation admins)', () => {
    const { result } = renderHook(() => useAutomationWhy(), {
      wrapper: ({ children }: { children: ReactNode }) => (
        <LabelsProvider locale="en">{children}</LabelsProvider>
      ),
    });
    const sara = '01900000-0000-7000-8000-0000000003c3';
    const named = { ...people, [sara]: { display_name: 'Sara Khan', email: 's@demo.test' } };
    const admin = result.current(
      {
        kind: 'auto_assign',
        method: 'round_robin',
        candidates: [
          { user_id: sara, outcome: 'picked', load: 2, open_count: 1 },
          { user_id: BILAL, outcome: 'away', load: 0, open_count: 0 },
        ],
      },
      named,
    );
    expect(admin).toContain('Who was considered: Sara Khan (Picked), Bilal Ahmed (Away)');
    // Anyone else gets the method only (the server leaves the candidates out).
    const viewer = result.current({ kind: 'auto_assign', method: 'round_robin' }, named);
    expect(viewer).not.toContain('Who was considered');
  });
});
