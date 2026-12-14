import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import type { CatalogQuestion } from '@supportx/api-client';

import { renderUi } from '../test/render';
import { ItemQuestions } from './ItemQuestions';

// Lane C's #659 note: the server names a table's cell in its error ("devices.1.serial"); the
// form shows it under that cell, not as one message for the whole table.

const devices = {
  key: 'devices',
  kind: 'table',
  label: { en: 'Devices' },
  required: false,
  max_rows: 5,
  columns: [
    { key: 'model', kind: 'text', label: { en: 'Model' }, required: true },
    { key: 'serial', kind: 'text', label: { en: 'Serial' }, required: true },
  ],
} as unknown as CatalogQuestion; // only the fields the form reads

describe('a table question shows each cell error under its cell', () => {
  it('row 2 serial says the problem; row 1 and the table itself stay quiet', () => {
    renderUi(
      <ItemQuestions
        questions={[devices]}
        sections={[]}
        shown={new Set(['devices'])}
        required={new Set()}
        answers={{ devices: [{ model: 'X1', serial: 'A' }, { model: 'X2' }] }}
        onChange={() => undefined}
        problems={{ 'devices.1.serial': 'Answer this.' }}
        locale="en"
      />,
    );
    const said = screen.getByText('Answer this.');
    const row = said.closest('.ant-card');
    expect(row?.textContent).toContain('Row 2');
    expect(said.closest('.ant-form-item')?.textContent).toContain('Serial');
    expect(screen.getAllByText('Answer this.')).toHaveLength(1);
  });
});
