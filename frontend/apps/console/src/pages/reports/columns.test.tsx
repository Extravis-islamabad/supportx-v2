import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import type { ReportField } from '@supportx/api-client';

import { columnGroup, matching, moved } from './columns';
import { ColumnChooser } from './RecordsView';
import type { ReportWords } from './names';

// REQ-RPT-026: the column chooser finds columns by their heading, shows them under headings with
// custom fields apart, and reorders by keyboard (buttons) exactly as a drag would.
const field = (name: string, type: string, extra: Partial<ReportField> = {}): ReportField => ({
  name,
  type,
  dimension: null,
  multiple: false,
  values: [],
  ...extra,
});
const FIELDS: ReportField[] = [
  field('display_id', 'string'),
  field('priority', 'string'),
  field('due_at', 'datetime'),
  field('response_due_at', 'datetime'),
  field('created_at', 'datetime'),
  field('requester_id', 'uuid', {
    dimension: { field: 'requester_id', kind: 'reference', reference: 'user' } as never,
  }),
  field('custom.f1', 'string'),
];
const HEADINGS: Record<string, string> = {
  display_id: 'ID',
  priority: 'Priority',
  due_at: 'Due by',
  response_due_at: 'Response due by',
  created_at: 'Created',
  requester_id: 'Requester',
  'custom.f1': 'Cost centre',
};
const words = { field: (name: string) => HEADINGS[name] ?? name } as unknown as ReportWords;

describe('column chooser (REQ-RPT-026)', () => {
  it('AC1: "due" finds the due dates and nothing else', () => {
    expect(matching(FIELDS, 'due', words.field).map((f) => f.name)).toEqual([
      'due_at',
      'response_due_at',
    ]);
    expect(matching(FIELDS, '  ', words.field)).toHaveLength(FIELDS.length);
  });

  it('AC2: fields sit under headings, custom fields apart', () => {
    expect(FIELDS.map(columnGroup)).toEqual([
      'record',
      'record',
      'dates',
      'dates',
      'dates',
      'people',
      'custom',
    ]);
    render(
      <ColumnChooser
        open
        onClose={vi.fn()}
        fields={FIELDS}
        chosen={['display_id']}
        words={words}
        onChange={vi.fn()}
      />,
    );
    const custom = screen.getByTestId('report-columns-group-custom');
    expect(within(custom).getByText('Cost centre')).toBeTruthy();
    expect(within(custom).queryByText('Priority')).toBeNull();
    fireEvent.change(screen.getByTestId('report-columns-search'), { target: { value: 'due' } });
    expect(screen.queryByTestId('report-columns-group-record')).toBeNull();
    expect(
      within(screen.getByTestId('report-columns-group-dates')).getAllByRole('checkbox'),
    ).toHaveLength(2);
  });

  it('AC3: moving by keyboard gives the order a drag would', () => {
    expect(moved(['a', 'b', 'c'], 0, 1)).toEqual(['b', 'a', 'c']);
    expect(moved(['a', 'b', 'c'], 2, -1)).toEqual(['a', 'c', 'b']);
    expect(moved(['a', 'b', 'c'], 0, -1)).toEqual(['a', 'b', 'c']);
    const onChange = vi.fn();
    render(
      <ColumnChooser
        open
        onClose={vi.fn()}
        fields={FIELDS}
        chosen={['display_id', 'priority', 'due_at']}
        words={words}
        onChange={onChange}
      />,
    );
    const down = screen.getAllByRole('button', { name: /down/i })[0];
    expect(down).toBeTruthy();
    if (down) fireEvent.click(down);
    expect(onChange).toHaveBeenLastCalledWith(['priority', 'display_id', 'due_at']);
    fireEvent.click(screen.getByTestId('report-columns-reset'));
    expect(onChange).toHaveBeenLastCalledWith(null);
  });
});
