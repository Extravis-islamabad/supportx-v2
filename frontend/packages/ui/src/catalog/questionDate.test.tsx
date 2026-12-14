import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import type { CatalogQuestion } from '@supportx/api-client';

import { AppearanceProvider } from '../AppearanceProvider';
import { QuestionField } from './QuestionField';

// QA P4-13: a date answer reads as the person's date format, never "2026-12-25".
describe('a date question', () => {
  it('shows the picked day in the chosen date format', () => {
    const question = {
      key: 'needed_by',
      kind: 'date',
      label: { en: 'Needed by' },
      required: false,
      options: [],
      option_labels: {},
      help: {},
    } as unknown as CatalogQuestion; // only what a date question reads
    const { container } = render(
      <AppearanceProvider initialMode="light">
        <QuestionField
          question={question}
          value="2026-12-25"
          onChange={() => undefined}
          locale="en"
        />
      </AppearanceProvider>,
    );
    const box = container.querySelector('input');
    expect(box?.value).toBe('25 Dec 2026');
  });
});
