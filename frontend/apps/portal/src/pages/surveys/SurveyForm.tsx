import { Alert, Button, Checkbox, Flex, Form, Input, Radio, Typography } from 'antd';
import { useState } from 'react';

import {
  ApiError,
  type ShownSurvey,
  type ShownSurveyQuestion,
  type SurveyAnswers,
} from '@supportx/api-client';
import { ruleMatches, type RuleCondition } from '@supportx/forms';
import { describeError, lengthLimit, useLabel } from '@supportx/ui';

import { surveysOwnWords } from './closedWords';

const TEXT_MAX = 2000; // the server's TEXT_ANSWER_MAX

type Value = SurveyAnswers[string];

function empty(value: Value | undefined): boolean {
  return value === undefined || (Array.isArray(value) && value.length === 0) || value === '';
}

/** Shown when its condition holds over the earlier answers, as the server decides (`not_shown`). */
function shown(question: ShownSurveyQuestion, answers: SurveyAnswers): boolean {
  if (question.show_when == null) return true;
  const values: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(answers)) values[`answers.${key}`] = value;
  return ruleMatches(question.show_when as unknown as RuleCondition, values);
}

/** Only the questions that show, without blanks: what the server takes. */
function answersToSend(survey: ShownSurvey, answers: SurveyAnswers): SurveyAnswers {
  const out: SurveyAnswers = {};
  for (const question of survey.questions) {
    const value = answers[question.key];
    if (!shown(question, out) || empty(value) || value === undefined) continue;
    out[question.key] = typeof value === 'string' ? value.trim() : value;
  }
  return out;
}

function needed(question: ShownSurveyQuestion): boolean {
  return question.required || question.kind === 'rating';
}

export interface SurveyFormProps {
  survey: ShownSurvey;
  /** A level picked in the mail (`?level=`): the rating starts on it, nothing is sent yet. */
  initialLevel?: string | null;
  sending: boolean;
  error: unknown;
  onSend: (answers: SurveyAnswers) => void;
  testId: string;
}

/**
 * One survey's questions (survey engine SV2c): a rating on the survey's scale, one or several
 * options, yes / no, or text. A conditional question shows only once its condition holds;
 * nothing is sent until the person presses the button (mail scanners open links).
 */
export function SurveyForm({
  survey,
  initialLevel,
  sending,
  error,
  onSend,
  testId,
}: SurveyFormProps) {
  const t = useLabel();
  const [answers, setAnswers] = useState<SurveyAnswers>(() => {
    const rating = survey.questions.find((q) => q.kind === 'rating');
    const level = survey.scale.find((s) => s.code === initialLevel);
    return rating !== undefined && level !== undefined ? { [rating.key]: level.code } : {};
  });
  const set = (key: string, value: Value | undefined) => {
    setAnswers((current) => {
      const rest = Object.fromEntries(Object.entries(current).filter(([k]) => k !== key));
      return value === undefined ? rest : { ...rest, [key]: value };
    });
  };
  const visible = survey.questions.filter((q) => shown(q, answersToSend(survey, answers)));
  const missing = visible.some((q) => needed(q) && empty(answers[q.key]));
  return (
    <Form layout="vertical" data-testid={testId}>
      {survey.intro !== '' && (
        <Typography.Paragraph style={{ whiteSpace: 'pre-line' }}>
          {survey.intro}
        </Typography.Paragraph>
      )}
      {visible.map((question) => {
        const id = `${testId}-q-${question.key}`;
        const value = answers[question.key];
        let control;
        if (question.kind === 'rating' || question.kind === 'single') {
          const choices = question.kind === 'rating' ? survey.scale : question.options;
          control = (
            <Radio.Group
              id={id}
              data-testid={id}
              value={typeof value === 'string' ? value : undefined}
              onChange={(e) => {
                set(question.key, String(e.target.value));
              }}
              optionType={question.kind === 'rating' ? 'button' : 'default'}
              options={choices.map((c) => ({ value: c.code, label: c.label }))}
            />
          );
        } else if (question.kind === 'multi') {
          control = (
            <Checkbox.Group
              data-testid={id}
              value={Array.isArray(value) ? value : []}
              onChange={(codes) => {
                set(question.key, codes.map(String));
              }}
              options={question.options.map((c) => ({ value: c.code, label: c.label }))}
            />
          );
        } else if (question.kind === 'yes_no') {
          control = (
            <Radio.Group
              id={id}
              data-testid={id}
              value={typeof value === 'boolean' ? value : undefined}
              onChange={(e) => {
                set(question.key, e.target.value === true);
              }}
              options={[
                { value: true, label: t('portal.surveys.yes') },
                { value: false, label: t('portal.surveys.no') },
              ]}
            />
          );
        } else {
          control = (
            <Input.TextArea
              id={id}
              data-testid={id}
              value={typeof value === 'string' ? value : ''}
              count={lengthLimit(TEXT_MAX)}
              autoSize={{ minRows: 3 }}
              onChange={(e) => {
                set(question.key, e.target.value === '' ? undefined : e.target.value);
              }}
            />
          );
        }
        // A label's `for` names only the text box; a group of choices is named on the group
        // itself, so a screen reader reads the question with its options (lane C).
        const isText = question.kind === 'text';
        return (
          <Form.Item
            key={question.key}
            label={question.label}
            htmlFor={isText ? id : undefined}
            required={needed(question)}
          >
            {isText ? (
              control
            ) : (
              <div
                role={question.kind === 'multi' ? 'group' : 'radiogroup'}
                aria-label={question.label}
                // ARIA 1.2 allows aria-required on a radiogroup, not on a plain group (lane C).
                aria-required={question.kind === 'multi' ? undefined : needed(question)}
              >
                {control}
              </div>
            )}
          </Form.Item>
        );
      })}
      {error != null && (
        <Alert
          type="error"
          showIcon
          style={{ marginBottom: 16 }}
          message={
            surveysOwnWords(error) !== null ? (
              <bdi data-testid={`${testId}-own-words`}>{surveysOwnWords(error)}</bdi>
            ) : error instanceof ApiError ? (
              describeError(error, t).title
            ) : (
              t('errors.internal_error')
            )
          }
        />
      )}
      <Flex gap={8} align="center" wrap>
        <Button
          type="primary"
          size="large"
          loading={sending}
          disabled={missing}
          data-testid={`${testId}-send`}
          onClick={() => {
            onSend(answersToSend(survey, answers));
          }}
        >
          {t('portal.surveys.send')}
        </Button>
        {missing && (
          <Typography.Text type="secondary">{t('portal.surveys.answer_required')}</Typography.Text>
        )}
      </Flex>
    </Form>
  );
}
