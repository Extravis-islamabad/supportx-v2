import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import type { components } from './schema';

// Answering surveys (survey engine SV2c; REQ-PRT-012, D-191): the portal's pending list and the
// mailed link's page. The link's token travels only in a POST body, never in a URL.

export type ShownSurvey = components['schemas']['SurveyShownOut'];
export type ShownSurveyQuestion = components['schemas']['SurveyQuestionOut'];
export type PendingSurvey = components['schemas']['PendingSurveyOut'];
/** Answers by question key: a code, codes, yes / no, or text (the server checks each). */
export type SurveyAnswers = Record<string, string | string[] | boolean>;

export const surveyKeys = {
  all: ['portal-surveys'] as const,
  pending: (language: string) => ['portal-surveys', 'pending', language] as const,
};

/** Your open surveys in your language, newest first (not answered, not expired). */
export function usePendingSurveys(language: string) {
  return useQuery({
    queryKey: surveyKeys.pending(language),
    queryFn: () => call(api.GET('/api/v1/portal/surveys', { params: { query: { language } } })),
  });
}

/** Answer one of your surveys, once; the list refetches (the answered one leaves it). */
export function useAnswerSurvey() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true }, // the form says what is wrong
    mutationFn: ({
      inviteId,
      answers,
      language,
    }: {
      inviteId: string;
      answers: SurveyAnswers;
      /** For a closed survey's own words (ADM-072). */
      language?: string;
    }) =>
      call(
        api.POST('/api/v1/portal/surveys/{invite_id}/answer', {
          params: { path: { invite_id: inviteId }, query: { language } },
          body: { answers },
        }),
      ),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: surveyKeys.all });
    },
  });
}

/** What a mailed survey link shows, without sign-in; never acts. `tenant` is the `?t=` slug. */
export function usePublicPeekSurvey(
  token: string | undefined,
  tenant: string | null | undefined,
  language: string,
) {
  return useQuery({
    queryKey: ['survey-links', 'peek', token ?? '', tenant ?? '', language],
    queryFn: () =>
      call(
        api.POST('/api/v1/public/survey-links/peek', {
          body: { token: token ?? '', tenant: tenant ?? null, language },
        }),
      ),
    enabled: token !== undefined && token !== '',
    retry: false,
    staleTime: Infinity,
    meta: { silent: true }, // the page says why a link does nothing
  });
}

/** Answer through a mailed link without sign-in, once (the link stops working). */
export function usePublicAnswerSurvey() {
  return useMutation({
    meta: { silent: true },
    mutationFn: ({
      token,
      tenant,
      language,
      answers,
    }: {
      token: string;
      tenant?: string | null;
      language: string;
      answers: SurveyAnswers;
    }) =>
      call(
        api.POST('/api/v1/public/survey-links/answer', {
          body: { token, tenant: tenant ?? null, language, answers },
        }),
      ),
  });
}
