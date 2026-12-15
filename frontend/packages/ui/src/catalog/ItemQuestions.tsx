import { Form, Typography } from 'antd';
import type { ReactNode } from 'react';

import type { CatalogFormSection, CatalogQuestion } from '@supportx/api-client';

import { QuestionField, type QuestionFieldProps } from './QuestionField';
import { textIn, type QuestionValue } from './answers';

// An item's questions as the form shows them (WP-047b S2a; REQ-CAT-011): the questions outside
// any section first, then each section on the form with a heading and its questions. What is
// shown and required comes from the item's form rules (`ruledItemForm` in @supportx/forms),
// worked out by the caller; this only lays it out. The portal, the console's raise page and the
// admin preview share it, so an item looks the same everywhere.

export interface ItemQuestionsProps {
  questions: readonly CatalogQuestion[];
  sections: readonly CatalogFormSection[];
  /** Question keys on the form after the rules. */
  shown: ReadonlySet<string>;
  /** Question keys that must be answered after the rules. */
  required: ReadonlySet<string>;
  answers: Record<string, QuestionValue>;
  onChange: (key: string, value: QuestionValue) => void;
  /** Field problems by question key (the server's field errors, in words). */
  problems?: Record<string, string>;
  locale: string;
  disabled?: boolean;
  renderPerson?: QuestionFieldProps['renderPerson'];
  renderFiles?: QuestionFieldProps['renderFiles'];
  /** The requested-for person, for asset lookups scoped to "mine" (WP-047b S2c). */
  forUser?: string | null;
  testId?: string;
}

export function ItemQuestions({
  questions,
  sections,
  shown,
  required,
  answers,
  onChange,
  problems = {},
  locale,
  disabled = false,
  renderPerson,
  renderFiles,
  forUser = null,
  testId = 'item-questions',
}: ItemQuestionsProps) {
  const known = new Set(sections.map((s) => s.key));
  // A table's cell errors come as "<table>.<row>.<column>": each goes under its own cell.
  const cellsOf = (key: string): Record<string, string> =>
    Object.fromEntries(
      Object.entries(problems)
        .filter(([name]) => name.startsWith(`${key}.`))
        .map(([name, words]) => [name.slice(key.length + 1), words]),
    );
  const field = (q: CatalogQuestion): ReactNode => (
    <Form.Item
      key={q.key}
      label={textIn(q.label, locale) || q.key}
      required={required.has(q.key)}
      extra={textIn(q.help, locale) || undefined}
      htmlFor={`sr-q-${q.key}`}
      validateStatus={problems[q.key] !== undefined ? 'error' : undefined}
      help={problems[q.key]}
    >
      <QuestionField
        question={q}
        value={answers[q.key] ?? null}
        onChange={(value) => {
          onChange(q.key, value);
        }}
        locale={locale}
        disabled={disabled}
        renderPerson={renderPerson}
        renderFiles={renderFiles}
        forUser={forUser}
        cellProblems={q.kind === 'table' ? cellsOf(q.key) : undefined}
      />
    </Form.Item>
  );
  const loose = questions.filter(
    (q) => shown.has(q.key) && (q.section == null || !known.has(q.section)),
  );
  return (
    <div data-testid={testId}>
      {loose.map(field)}
      {sections.map((s) => {
        const inside = questions.filter((q) => q.section === s.key && shown.has(q.key));
        if (inside.length === 0) return null;
        const title = textIn(s.label, locale) || s.key;
        const help = textIn(s.help, locale);
        return (
          <fieldset
            key={s.key}
            data-testid={`${testId}-section-${s.key}`}
            style={{ border: 0, padding: 0, margin: '8px 0 0', minWidth: 0 }}
          >
            <legend style={{ border: 0, marginBottom: 8 }}>
              <Typography.Title level={3} style={{ margin: 0, fontSize: 16 }}>
                <bdi dir="auto">{title}</bdi>
              </Typography.Title>
            </legend>
            {help !== '' && (
              <Typography.Paragraph type="secondary" style={{ marginTop: -4 }}>
                {help}
              </Typography.Paragraph>
            )}
            {inside.map(field)}
          </fieldset>
        );
      })}
    </div>
  );
}
