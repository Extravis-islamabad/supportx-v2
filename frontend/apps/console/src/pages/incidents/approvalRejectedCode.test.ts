import { describe, expect, it } from 'vitest';

import { fakeIncidentCatalogue } from '@supportx/api-client/testing';

import { closureCodeChoices, closureCodeLabel } from './labels';

// Seed v8 (lane A, 2026-12-11): an approval rejection that closes a change or a request closes it
// with "approval_rejected". Nobody chooses it, so the close dialog never offers it; the record,
// its history and reports still show its name.
const t = (key: string) => key;

describe('the approval rejection closure code', () => {
  const base = fakeIncidentCatalogue();
  const [first] = base.closure_codes;
  if (first === undefined) throw new Error('the fake catalogue has closure codes');
  const catalogue = {
    ...base,
    closure_codes: [
      ...base.closure_codes,
      { ...first, code: 'approval_rejected', labels: null, disabled: false },
    ],
  };

  it('is never offered when closing', () => {
    const offered = closureCodeChoices(t, catalogue, 'en').map((c) => c.value);
    expect(offered).not.toContain('approval_rejected');
    expect(offered).toContain(first.code); // the others still are
  });

  it('still reads by its name on a closed record', () => {
    expect(closureCodeLabel(t, catalogue, 'approval_rejected', 'en')).toBe(
      'closure_code.approval_rejected',
    );
  });
});
