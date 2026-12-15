import { Flex, Typography } from 'antd';

import { useCiProblems } from '@supportx/api-client';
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
 * unavailable, never an error. Live: under the health key, a health change refreshes it.
 */
export function useOpenProblemsSection(ciId: string) {
  const t = useLabel();
  const dates = useDateTime();
  const found = useCiProblems(ciId);
  const data = found.data;
  if (data === undefined || data.items.length === 0) return null;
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
