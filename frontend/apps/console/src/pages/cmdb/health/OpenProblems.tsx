import { useQueryClient } from '@tanstack/react-query';
import { Flex, Typography } from 'antd';
import { useEffect, useRef } from 'react';

import { monitoringKeys, useCiProblems, type CiHealth } from '@supportx/api-client';
import { ToneTag, useDateTime, useLabel, type Tone } from '@supportx/ui';

const SEVERITY_TONES: Partial<Record<string, Tone>> = {
  critical: 'error',
  major: 'warning',
  minor: 'info',
  warning: 'default',
};

/**
 * A CI's open MonetX problems (REQ-CMDB-012), read-only: severity, state and since from what
 * SupportX keeps, the title read live from MonetX. The title is outside text, so it shows as
 * plain text only; when MonetX can't be read, the problems still show and say their titles are
 * unavailable, never an error. Live: a change in the CI's health answer reads them again.
 */
export function useOpenProblemsSection(ciId: string, health?: CiHealth) {
  const t = useLabel();
  const dates = useDateTime();
  const queryClient = useQueryClient();
  const found = useCiProblems(ciId);
  // Rule 5c: the health chip's answer changes (state, reason, count or since, including MonetX
  // becoming unreachable, which is no event) -> the problems are read again with it (lane C's
  // on-stack check, 12-15: the list stayed "Critical · Open" after the chip said unavailable).
  const signature =
    health === undefined
      ? ''
      : [health.state, health.reason ?? '', health.problem_count, health.since ?? ''].join('|');
  const seen = useRef(signature);
  useEffect(() => {
    if (seen.current === signature) return;
    seen.current = signature;
    void queryClient.invalidateQueries({ queryKey: monitoringKeys.problemsOf(ciId) });
  }, [signature, ciId, queryClient]);
  const data = found.data;
  if (data === undefined) return null;
  if (data.items.length === 0) {
    // A monitored CI whose problems MonetX can't give now says so, never silence (lane C).
    if (!data.titles_unavailable) return null;
    return {
      key: 'monitoring-problems',
      title: t('cmdb.problems.title_unknown'),
      children: (
        <Typography.Text type="secondary" data-testid="ci-problems-unreadable">
          {t('cmdb.problems.unreadable')}
        </Typography.Text>
      ),
    };
  }
  return {
    key: 'monitoring-problems',
    title: t('cmdb.problems.title', { n: data.items.length }),
    children: (
      <Flex vertical gap={8} data-testid="ci-open-problems">
        {data.titles_unavailable && (
          <Typography.Text type="secondary" data-testid="ci-problem-titles-unavailable">
            {t('cmdb.problems.titles_unavailable')}
          </Typography.Text>
        )}
        {data.items.map((p) => (
          <Flex key={p.external_id} vertical gap={2} data-testid={`ci-problem-${p.external_id}`}>
            <Flex gap={6} wrap align="center">
              <ToneTag tone={SEVERITY_TONES[p.severity] ?? 'default'}>
                {t(`monitoring_severity.${p.severity}`)}
              </ToneTag>
              <Typography.Text type="secondary">
                {t(`monitoring_problem_state.${p.state}`)}
              </Typography.Text>
            </Flex>
            {/* MonetX's own words: plain text, isolated, never markup. */}
            {p.title !== null && <bdi dir="auto">{p.title}</bdi>}
            {p.opened_at !== null && (
              <Typography.Text type="secondary">
                {t('cmdb.problems.since', { at: dates.format(p.opened_at) })}
              </Typography.Text>
            )}
          </Flex>
        ))}
      </Flex>
    ),
  };
}
