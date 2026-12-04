import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

import { type FormRule } from './evaluate';
import { answersToSend, ruledItemForm } from './itemForm';

// REQ-CAT-011 AC2: the same cases as the server's test_item_form_rules_domain.py, never a copy.
interface Vectors {
  cases: {
    name: string;
    questions: { key: string; required?: boolean; section?: string }[];
    sections: string[];
    rules: FormRule[];
    answers: Record<string, unknown>;
    quantity: number | null;
    expect: {
      shown: string[];
      required: string[];
      keep: string[];
      set_answers: Record<string, unknown>;
    };
  }[];
}

const vectors = JSON.parse(
  readFileSync(
    resolve(process.cwd(), '../../../docs/architecture/item-form-vectors.json'),
    'utf-8',
  ),
) as Vectors;

describe('item form rules: the shared vectors', () => {
  it.each(vectors.cases.map((c) => [c.name, c] as const))('%s', (_name, item) => {
    const form = ruledItemForm(
      item.questions,
      item.sections,
      item.rules,
      item.answers,
      item.quantity,
    );
    expect([...form.shown].sort()).toEqual(item.expect.shown);
    expect([...form.required].sort()).toEqual(item.expect.required);
    expect([...form.keep].sort()).toEqual(item.expect.keep);
    expect(form.setAnswers).toEqual(item.expect.set_answers);
  });
});

describe('answersToSend', () => {
  it('drops hidden answers, keeps kept ones and fills rule values', () => {
    const form = {
      shown: new Set(['device', 'floor']),
      required: new Set<string>(),
      keep: new Set(['note']),
      setAnswers: { floor: '3' },
      sections: new Set<string>(),
    };
    expect(answersToSend(form, { device: 'desktop', ram: '16', note: 'x', floor: '' })).toEqual({
      device: 'desktop',
      note: 'x',
      floor: '3',
    });
  });
});
