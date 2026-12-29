import { describe, expect, it } from 'vitest';

import { historyLine as isolated, type LineWords } from './historyLine';

// VMQA-79 (BID-009): what changed, from what to what, in words; never an ID or a code.
const labels: Record<string, string> = {
  'assets.history.changed': '{{field}} changed',
  'assets.history.cleared': '{{field}} cleared',
  'assets.history.from_to': '{{field}}: {{from}} → {{to}}',
  'assets.history.not_set': 'Not set',
  'assets.history.set': '{{field}} set to {{value}}',
  'assets.history.unnamed': 'Not shown to you',
  'assets.history.another_asset': 'another asset',
  'assets.history.link_added': 'Relationship added: {{link}} {{asset}}',
  'assets.history.link_added_plain': 'Relationship added: {{asset}}',
  'assets.history.link_removed': 'Relationship removed: {{link}} {{asset}}',
  'assets.history.link_removed_plain': 'Relationship removed: {{asset}}',
  'assets.history.scan_recorded': 'Scan recorded',
  'assets.history.disposal_request.pending': 'Disposal requested',
  'assets.history.disposal_request.pending_again': 'Disposal requested again',
  'assets.history.disposal_request.approved': 'Disposal request approved',
  'assets.history.disposal_request.completed': 'Disposed of as approved',
  'assets.history.disposal_request.changed': 'Disposal request changed',
  'assets.history.data_wipe.recorded': 'Data wipe recorded: {{method}}',
  'assets.history.data_wipe.changed': 'Data-wipe record changed',
  'assets.history.data_wipe.removed': 'Data-wipe record removed',
  'assets.history.data_wipe_check.recorded': 'Disposed of after a data wipe: {{method}}',
  'asset_wipe_method.degauss': 'Degauss',
  'asset_wipe_method.overwrite': 'Overwrite',
  'asset_depreciation.straight_line': 'Straight line',
  'asset_depreciation.declining_balance': 'Declining balance',
};
const words: LineWords = {
  field: (name) =>
    ({ owner_user_id: 'Holder', state_id: 'State', location: 'Location' })[name] ?? name,
  t: (key, values = {}) =>
    (labels[key] ?? key).replace(/\{\{(\w+)\}\}/g, (_, name: string) => values[name] ?? ''),
  day: (iso) => `day(${iso})`,
  amount: (value) => value.toFixed(2),
  stateName: (id) => ({ s1: 'In stock', s2: 'In use' })[id],
  typeName: () => undefined,
  linkKind: (kind, end) =>
    (({ runs_on: { out: 'Runs on', in: 'Runs' } }) as Record<string, Record<string, string>>)[
      kind
    ]?.[end],
};
// The lines as read, without the direction isolates (tested on their own below).
const historyLine = (...args: Parameters<typeof isolated>) =>
  isolated(...args).replace(/[\u2068\u2069]/g, '');
const ID = '01a2a77d-61bd-7480-ba9e-43712c8d9cd4';

describe('historyLine (VMQA-79)', () => {
  it('names a holder change by the people, never their IDs', () => {
    const line = historyLine(
      {
        field: 'owner_user_id',
        old: ID,
        new: 'x',
        old_name: 'Sana Malik',
        new_name: 'Bilal Ahmed',
      },
      words,
    );
    expect(line).toBe('Holder: Sana Malik → Bilal Ahmed');
    expect(line).not.toContain(ID);
  });

  it('names a state from the page’s own list, and says so when one is unknown', () => {
    expect(historyLine({ field: 'state_id', old: 's1', new: 's2' }, words)).toBe(
      'State: In stock → In use',
    );
    expect(historyLine({ field: 'state_id', old: 's1', new: ID }, words)).toBe(
      'State: In stock → Not shown to you',
    );
  });

  it('says set and cleared, with text as typed', () => {
    expect(historyLine({ field: 'location', old: null, new: 'Floor 3' }, words)).toBe(
      'Location set to Floor 3',
    );
    expect(historyLine({ field: 'location', old: 'Floor 3', new: null }, words)).toBe(
      'Location cleared',
    );
    expect(historyLine({ field: 'location', old: 'Floor 2', new: 'Floor 3' }, words)).toBe(
      'Location: Floor 2 → Floor 3',
    );
  });

  it('only says it changed for hidden money, long text and custom fields', () => {
    expect(historyLine({ field: 'purchase_price', hidden: true }, words)).toBe(
      'purchase_price changed',
    );
    expect(historyLine({ field: 'description', old: 'a', new: 'b' }, words)).toBe(
      'description changed',
    );
    expect(historyLine({ field: 'custom.colour', old: 'a', new: 'b' }, words)).toBe(
      'custom.colour changed',
    );
  });

  it('writes days, amounts and depreciation methods as the app does', () => {
    expect(historyLine({ field: 'acquired_on', old: '2026-01-01', new: '2026-02-01' }, words)).toBe(
      'acquired_on: day(2026-01-01) → day(2026-02-01)',
    );
    expect(historyLine({ field: 'purchase_price', old: '1000', new: '1180.5' }, words)).toBe(
      'purchase_price: 1000.00 → 1180.50',
    );
    expect(
      historyLine(
        { field: 'depreciation_method', old: 'straight_line', new: 'declining_balance' },
        words,
      ),
    ).toBe('depreciation_method: Straight line → Declining balance');
  });

  it('isolates each value, so a Latin serial keeps its place around the arrow in Arabic', () => {
    expect(isolated({ field: 'serial_number', old: 'SN-100 A', new: 'SN-200 B' }, words)).toBe(
      'serial_number: \u2068SN-100 A\u2069 → \u2068SN-200 B\u2069',
    );
    expect(isolated({ field: 'location', old: null, new: 'Floor 3' }, words)).toBe(
      'Location set to \u2068Floor 3\u2069',
    );
  });

  it('puts each amount’s currency before it, so a currency change never reads as a price rise', () => {
    expect(
      historyLine(
        {
          field: 'purchase_price',
          old: '1450',
          new: '406000',
          old_currency: 'USD',
          new_currency: 'PKR',
        },
        words,
      ),
    ).toBe('purchase_price: USD 1450.00 → PKR 406000.00');
    // Unknown (a filtered list): the amount alone, never a guessed currency.
    expect(historyLine({ field: 'purchase_price', old: '1', new: '2' }, words)).toBe(
      'purchase_price: 1.00 → 2.00',
    );
  });

  it('reads a relationship from this asset’s end, naming the other only when it may be seen', () => {
    expect(
      historyLine(
        { field: 'relationship', old: null, new: `runs_on:out:${ID}`, new_name: 'SX-SRV-1 Host' },
        words,
      ),
    ).toBe('Relationship added: Runs on SX-SRV-1 Host');
    expect(historyLine({ field: 'relationship', old: `runs_on:in:${ID}`, new: null }, words)).toBe(
      'Relationship removed: Runs another asset',
    );
    // An asset the reader may not see comes without its ID (`<kind>:<end>:`): still read.
    expect(historyLine({ field: 'relationship', old: null, new: 'runs_on:out:' }, words)).toBe(
      'Relationship added: Runs on another asset',
    );
    // Made before the end was recorded: no kind (its direction is unknown), never an ID.
    const older = historyLine(
      { field: 'relationship', old: null, new: `runs_on:${ID}`, new_name: 'SX-SRV-1 Host' },
      words,
    );
    expect(older).toBe('Relationship added: SX-SRV-1 Host');
    expect(older).not.toContain(ID);
    // A kind it does not know: no code on screen.
    expect(historyLine({ field: 'relationship', old: null, new: `mystery:out:${ID}` }, words)).toBe(
      'Relationship added: another asset',
    );
  });

  it('says a scan was recorded', () => {
    expect(historyLine({ field: 'scan', old: null, new: ID }, words)).toBe('Scan recorded');
  });

  it('WP-065 B9: a disposal request step reads by its new status; "again" after an earlier one', () => {
    const line = (old: unknown, next: unknown) =>
      historyLine({ field: 'disposal_request', old, new: next }, words);
    expect(line(null, 'pending')).toBe('Disposal requested');
    expect(line('rejected', 'pending')).toBe('Disposal requested again');
    expect(line('pending', 'approved')).toBe('Disposal request approved');
    expect(line('approved', 'completed')).toBe('Disposed of as approved');
    // An unknown status: plain words, never the code.
    expect(line('pending', 'something_new')).toBe('Disposal request changed');
  });
});

describe('the data-wipe lines (D-257)', () => {
  const line = (field: string, old: unknown, next: unknown) =>
    historyLine({ field, old, new: next }, words);

  it('says the record was made, changed or removed, with the method in words', () => {
    expect(line('data_wipe', null, 'degauss')).toBe('Data wipe recorded: Degauss');
    expect(line('data_wipe', 'degauss', 'overwrite')).toBe('Data-wipe record changed');
    expect(line('data_wipe', 'degauss', null)).toBe('Data-wipe record removed');
  });

  it('names the rule that applied at disposal, never a code', () => {
    expect(line('data_wipe_check', null, 'overwrite')).toBe(
      'Disposed of after a data wipe: Overwrite',
    );
    const unknown = line('data_wipe_check', null, 'laser_ablation');
    expect(unknown).toBe('Data-wipe record changed');
    expect(unknown).not.toContain('laser_ablation');
  });
});
