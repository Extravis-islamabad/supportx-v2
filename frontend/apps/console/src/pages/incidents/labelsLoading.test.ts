import { describe, expect, it } from 'vitest';

import { fakeIncidentCatalogue } from '@supportx/api-client/testing';

import { closureCodeLabel, levelLabel, reasonValueLabel } from './labels';

// QA P2-01: while the catalogue loads, a level or reason showed "Unknown value" for a moment.
// Loading says nothing; "Unknown value" stays for a code the loaded catalogue doesn't have.
const t = (key: string) => (key === 'incidents.unknown_value' ? 'Unknown value' : key);

describe('incident labels while the catalogue loads', () => {
  it('say nothing until it has loaded', () => {
    expect(levelLabel(t, undefined, 'l2', 'en')).toBe('');
    expect(reasonValueLabel(t, undefined, 'needs_information', 'en')).toBe('');
    expect(closureCodeLabel(t, undefined, 'fixed', 'en')).toBe('');
  });

  it('still say "Unknown value" for a code the loaded catalogue lacks', () => {
    const catalogue = fakeIncidentCatalogue();
    expect(levelLabel(t, catalogue, 'no-such-level', 'en')).toBe('Unknown value');
    expect(reasonValueLabel(t, catalogue, 'no-such-reason', 'en')).toBe('Unknown value');
  });
});
