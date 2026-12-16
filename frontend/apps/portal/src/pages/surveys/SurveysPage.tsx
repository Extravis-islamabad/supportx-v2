import { useQueryClient } from '@tanstack/react-query';
import { Card, Flex, Result, Skeleton, Typography } from 'antd';
import { useState } from 'react';

import { surveyKeys, useAnswerSurvey, usePendingSurveys } from '@supportx/api-client';
import { refreshQueries, usePersonalChannel } from '@supportx/realtime';
import { EmptyText, reportError, useAppearance, useDateTime, useLabel } from '@supportx/ui';

import { MY_SURVEYS_CHANGED } from '../../portalEvents';
import { SurveyForm } from './SurveyForm';

// Sent on your own channel when a survey is sent to you or one of yours is answered.
export { MY_SURVEYS_CHANGED } from '../../portalEvents';

/**
 * Your surveys (survey engine SV2c; REQ-PRT-012, ADM-076): the open ones, each answerable here,
 * so surveys work without mail. Live: a new survey or one answered through its mail link
 * refetches the list. Test sends never show here (the server leaves them out).
 */
export function SurveysPage() {
  const t = useLabel();
  const { locale } = useAppearance();
  const { format } = useDateTime();
  const queryClient = useQueryClient();
  const found = usePendingSurveys(locale);
  const answer = useAnswerSurvey();
  // The answered survey's own thanks (ADM-072), kept here: its card leaves the list once answered.
  const [thanked, setThanked] = useState<{ id: string; text: string }>();
  usePersonalChannel(
    (event) => {
      if (event.type === MY_SURVEYS_CHANGED) refreshQueries(queryClient, surveyKeys.all);
    },
    { covers: [surveyKeys.all] },
  );
  if (found.error) reportError(found.error);
  const rows = found.data ?? [];
  return (
    <Flex vertical gap={16}>
      <Typography.Title level={1} style={{ margin: 0 }}>
        {t('portal.surveys.title')}
      </Typography.Title>
      <Typography.Paragraph type="secondary" style={{ margin: 0 }}>
        {t('portal.surveys.intro')}
      </Typography.Paragraph>
      {thanked !== undefined && (
        <div data-testid="portal-survey-thanks">
          <Result
            status="success"
            title={
              thanked.text.trim() !== '' ? <bdi>{thanked.text}</bdi> : t('portal.surveys.thanks')
            }
          />
        </div>
      )}
      {found.isLoading ? (
        <Skeleton active />
      ) : rows.length === 0 ? (
        <Card>
          <EmptyText>{t('portal.surveys.none')}</EmptyText>
        </Card>
      ) : (
        rows.map((row) => (
          <Card
            key={row.invite_id}
            title={row.survey.name}
            extra={
              <Typography.Text type="secondary">
                {t('portal.surveys.open_until', { date: format(row.expires_at) })}
              </Typography.Text>
            }
            data-testid={`portal-survey-${row.invite_id}`}
          >
            <SurveyForm
              survey={row.survey}
              testId={`portal-survey-form-${row.invite_id}`}
              sending={answer.isPending && answer.variables.inviteId === row.invite_id}
              error={answer.variables?.inviteId === row.invite_id ? answer.error : null}
              onSend={(answers) => {
                answer.mutate(
                  { inviteId: row.invite_id, answers, language: locale },
                  {
                    onSuccess: () => {
                      setThanked({ id: row.invite_id, text: row.survey.thanks });
                    },
                  },
                );
              }}
            />
          </Card>
        ))
      )}
    </Flex>
  );
}
