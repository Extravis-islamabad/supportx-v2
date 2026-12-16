import { Button, Descriptions, Flex, Typography } from 'antd';
import { useEffect, useRef } from 'react';

import type { CatalogQuestion } from '@supportx/api-client';
import { FormFooter, questionLabel, SPACE, useAnswerWords, useLabel } from '@supportx/ui';

import { FormCard } from '../FormCard';
import { PreviewLocked } from '../../preview/PreviewLocked';

export interface ReviewLine {
  key: string;
  label: string;
  value: string;
}

/**
 * "Check your request" before it is sent (the coordinator's portal review, G6): who it is for,
 * its title, every shown answer, the files by name only, the quantity, and what happens next
 * (the estimate when prices are shown, the approval path, the delivery time). The form stays
 * filled behind it: "Back to edit" returns to it with nothing lost, and the same idempotency key
 * is sent however often the person goes back and forth, so one request is ever made.
 */
export function ReviewStep({
  forWhom,
  title,
  questions,
  answers,
  locale,
  files,
  facts,
  sending,
  onBack,
  onSend,
}: {
  forWhom: string;
  title: string | null;
  questions: CatalogQuestion[];
  answers: Record<string, unknown>;
  locale: string;
  files: string[];
  /** Quantity, estimate, approval path and delivery time, each only when it says something. */
  facts: ReviewLine[];
  sending: boolean;
  onBack: () => void;
  onSend: () => void;
}) {
  const t = useLabel();
  const answerWords = useAnswerWords();
  const heading = useRef<HTMLHeadingElement>(null);
  // Focus moves to the step's heading, so a screen reader says where the person is now.
  useEffect(() => {
    heading.current?.focus();
  }, []);
  return (
    <FormCard testId="portal-cat-review">
      <Flex vertical gap={SPACE.md}>
        <div>
          <Typography.Title level={2} style={{ margin: 0 }}>
            <span ref={heading} tabIndex={-1} data-testid="portal-cat-review-heading">
              {t('portal.catalog.review.title')}
            </span>
          </Typography.Title>
          <Typography.Text type="secondary">{t('portal.catalog.review.intro')}</Typography.Text>
        </div>
        <Descriptions size="small" column={1} data-testid="portal-cat-review-answers">
          <Descriptions.Item label={t('portal.report.for_whom')}>
            <bdi>{forWhom}</bdi>
          </Descriptions.Item>
          {title !== null && (
            <Descriptions.Item label={t('portal.request.subject')}>
              <bdi>{title}</bdi>
            </Descriptions.Item>
          )}
          {questions.map((q) => {
            const words = answerWords(q, answers[q.key]);
            return (
              <Descriptions.Item
                key={q.key}
                label={questionLabel(q.label[locale] ?? q.label.en ?? q.key)}
              >
                {words !== '' ? (
                  <bdi>{words}</bdi>
                ) : (
                  <Typography.Text type="secondary">
                    {t('catalog.answer.not_given')}
                  </Typography.Text>
                )}
              </Descriptions.Item>
            );
          })}
          {files.length > 0 && (
            <Descriptions.Item label={t('files.title')}>
              <span data-testid="portal-cat-review-files">
                {files.map((name, i) => (
                  <span key={`${name}-${String(i)}`}>
                    {i > 0 && ', '}
                    <bdi>{name}</bdi>
                  </span>
                ))}
              </span>
            </Descriptions.Item>
          )}
          {facts.map((fact) => (
            <Descriptions.Item key={fact.key} label={fact.label}>
              <span data-testid={`portal-cat-review-${fact.key}`}>{fact.value}</span>
            </Descriptions.Item>
          ))}
        </Descriptions>
        <FormFooter
          testId="portal-cat-review-footer"
          inset={SPACE.sm}
          cancel={
            <Button size="large" onClick={onBack} data-testid="portal-cat-review-back">
              {t('portal.catalog.review.back')}
            </Button>
          }
          primary={
            <PreviewLocked>
              <Button
                type="primary"
                size="large"
                loading={sending}
                onClick={onSend}
                data-testid="portal-cat-review-send"
              >
                {t('portal.catalog.send')}
              </Button>
            </PreviewLocked>
          }
        />
      </Flex>
    </FormCard>
  );
}
