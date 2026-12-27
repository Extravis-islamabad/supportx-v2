import { Result, Skeleton, Typography } from 'antd';
import { useState } from 'react';

import { ApiError, usePublicAnswerSurvey, usePublicPeekSurvey } from '@supportx/api-client';
import { describeError, useAppearance, useLabel } from '@supportx/ui';

import { linkTenant, useFragmentToken } from '../publicLink';
import { surveysOwnWords } from './closedWords';
import { SurveyForm } from './SurveyForm';

function levelInLink(): string | null {
  return new URLSearchParams(window.location.search).get('level');
}

/**
 * A survey from its mail link, without sign-in (survey engine SV2c; D-191). The token rides in
 * the URL fragment (never sent to a server by the browser) and leaves the page only in a POST
 * body. Opening the page records nothing: the level picked in the mail is only preselected, and
 * the answer goes when the button is pressed (mail scanners open links). The page never names
 * the record: it cannot know who is reading (the coordinator's condition).
 */
export function PublicSurveyPage() {
  const t = useLabel();
  const { locale } = useAppearance();
  const token = useFragmentToken();
  const [tenant] = useState(linkTenant);
  const [level] = useState(levelInLink);
  const peek = usePublicPeekSurvey(token, tenant, locale);
  const answer = usePublicAnswerSurvey();
  const [done, setDone] = useState(false);

  let content;
  if (token === undefined) {
    content = <Result status="warning" title={t('errors.survey_invite_not_found')} />;
  } else if (peek.isLoading) {
    content = <Skeleton active />;
  } else if (peek.error) {
    content = (
      <div data-testid="public-survey-refused">
        <Result
          status="info"
          title={
            // ADM-072: the survey's own words for a closed link, as plain text, when it has some.
            surveysOwnWords(peek.error) !== null ? (
              <bdi data-testid="public-survey-own-words">{surveysOwnWords(peek.error)}</bdi>
            ) : peek.error instanceof ApiError ? (
              describeError(peek.error, t).title
            ) : (
              t('errors.internal_error')
            )
          }
        />
      </div>
    );
  } else if (done) {
    content = (
      <div data-testid="public-survey-done">
        <Result
          status="success"
          title={
            // ADM-072: the survey's own thanks when the admin wrote one, as plain text.
            peek.data !== undefined && peek.data.survey.thanks.trim() !== '' ? (
              <bdi>{peek.data.survey.thanks}</bdi>
            ) : (
              t('portal.surveys.thanks')
            )
          }
        />
      </div>
    );
  } else if (peek.data !== undefined) {
    const survey = peek.data.survey;
    content = (
      <>
        <Typography.Title level={1}>{survey.name}</Typography.Title>
        <SurveyForm
          survey={survey}
          initialLevel={level}
          testId="public-survey-form"
          sending={answer.isPending}
          error={answer.error}
          onSend={(answers) => {
            answer.mutate(
              { token, tenant, language: locale, answers },
              {
                onSuccess: () => {
                  setDone(true);
                },
              },
            );
          }}
        />
      </>
    );
  }
  return (
    <main style={{ maxWidth: 640, margin: '0 auto', padding: 16 }} data-testid="public-survey">
      {content}
    </main>
  );
}
