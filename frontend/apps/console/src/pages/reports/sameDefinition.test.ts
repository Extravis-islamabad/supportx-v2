import { describe, expect, it } from 'vitest';

import type { ReportDefinition } from '@supportx/api-client';
import { fromDsl, toDsl } from '@supportx/forms';

import { sameDefinition } from './sameDefinition';

// QA P8-08: the survey reports opened as "changed" and Reset changed nothing. The server returns
// `"value": null` on a condition whose operator takes none; the builder writes it without.
const SHIPPED = {
  entity: 'survey_invite',
  filter: { field: 'sent_at', op: 'last_month', value: null },
  group_by: [{ field: 'survey', bucket: null }],
  measures: ['response_rate', 'count'],
  chart: 'bar',
} as unknown as ReportDefinition;

const opened = (definition: ReportDefinition): ReportDefinition => ({
  ...definition,
  filter: toDsl(
    fromDsl(definition.filter) ?? { join: 'and', rows: [] },
  ) as ReportDefinition['filter'],
});

describe('sameDefinition (QA P8-08)', () => {
  it('a report opened as shipped is not changed', () => {
    expect(JSON.stringify(opened(SHIPPED))).not.toBe(JSON.stringify(SHIPPED)); // the old check
    expect(sameDefinition(opened(SHIPPED), SHIPPED)).toBe(true);
  });

  it('an empty filter, absent on the page and null from the server, is the same', () => {
    const none = { ...SHIPPED, filter: null } as ReportDefinition;
    expect(sameDefinition(opened(none), none)).toBe(true);
  });

  it('the same definition with its keys in another order is the same (lane C, #889)', () => {
    const reordered = {
      chart: 'bar',
      measures: ['response_rate', 'count'],
      group_by: [{ bucket: null, field: 'survey' }],
      filter: { value: null, op: 'last_month', field: 'sent_at' },
      entity: 'survey_invite',
    } as unknown as ReportDefinition;
    expect(sameDefinition(reordered, SHIPPED)).toBe(true);
    expect(sameDefinition(opened(reordered), SHIPPED)).toBe(true);
  });

  it('a real change still counts', () => {
    const thisMonth = {
      ...SHIPPED,
      filter: { field: 'sent_at', op: 'this_month' },
    } as unknown as ReportDefinition;
    expect(sameDefinition(opened(thisMonth), SHIPPED)).toBe(false);
    expect(sameDefinition({ ...opened(SHIPPED), chart: 'table' }, SHIPPED)).toBe(false);
  });
});
