import { Alert, Form, Typography } from 'antd';
import { useState } from 'react';

import type { CatalogItemInput } from '@supportx/api-client';
import { asFormRules, ruledItemForm, withRuleValues } from '@supportx/forms';
import {
  Drawer,
  ItemQuestions,
  type QuestionValue,
  requesterQuestions,
  RichTextView,
  startingAnswers,
  textIn,
  useAppearance,
  useLabel,
} from '@supportx/ui';

/**
 * The item as a requester sees it (WP-031 plan, REQ-CAT-024 AC1): the summary, the description
 * first, then the form with only the questions shown to requesters, in the admin's language.
 * Read-only: nothing here can be submitted. The unsaved draft is what is shown.
 */
export function PreviewDrawer({
  draft,
  onClose,
}: {
  draft: CatalogItemInput;
  onClose: () => void;
}) {
  const t = useLabel();
  const { locale } = useAppearance();
  const questions = requesterQuestions(draft.questions ?? []);
  const [answers] = useState<Record<string, QuestionValue>>(() => startingAnswers(questions));
  const description = textIn(draft.descriptions ?? undefined, locale);
  const ruled = ruledItemForm(
    questions,
    (draft.form_sections ?? []).map((section) => section.key),
    asFormRules(draft.form_rules ?? []),
    answers,
    null,
  );
  return (
    <Drawer
      open
      width={560}
      title={t('catalog_admin.preview_title', { name: textIn(draft.names ?? undefined, locale) })}
      onClose={onClose}
      data-testid="cat-preview-drawer"
    >
      <Alert
        type="info"
        showIcon
        message={t('catalog_admin.preview_note')}
        style={{ marginBottom: 16 }}
      />
      <Typography.Paragraph>{textIn(draft.summaries ?? undefined, locale)}</Typography.Paragraph>
      {description !== '' && <RichTextView html={description} testId="cat-preview-description" />}
      {/* The raise form's own layout, section headings included (QA P4-12), with its rules. */}
      <Form layout="vertical" disabled component="div" style={{ marginTop: 16 }}>
        <ItemQuestions
          questions={questions}
          sections={draft.form_sections ?? []}
          shown={ruled.shown}
          required={ruled.required}
          answers={withRuleValues(ruled, answers)}
          onChange={() => undefined}
          locale={locale}
          disabled
          testId="cat-preview-questions"
        />
      </Form>
    </Drawer>
  );
}
