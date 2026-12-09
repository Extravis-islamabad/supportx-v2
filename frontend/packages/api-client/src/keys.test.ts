import { describe, expect, it } from 'vitest';

import { queryKeys } from './keys';

// QA P2-07: two queries of different shapes under one key share one cache entry; the History
// tab's "Automation" filter read the automation run log as history pages and crashed the page.
describe('query keys', () => {
  it("a record's history entries never share a key with its run log or SLA panel", () => {
    const id = 'r-1';
    const others = [queryKeys.incidents.automation(id), queryKeys.incidents.sla(id)].map((k) =>
      JSON.stringify(k),
    );
    for (const actors of ['all', 'people', 'automation', 'sla']) {
      expect(others).not.toContain(JSON.stringify(queryKeys.incidents.history(id, actors)));
    }
    // Still under the record's history, so whatever refreshes the history refreshes them all.
    for (const key of [
      queryKeys.incidents.history(id, 'all'),
      queryKeys.incidents.automation(id),
    ]) {
      expect(key.slice(0, 3)).toEqual(['incidents', 'history', id]);
    }
  });
});
