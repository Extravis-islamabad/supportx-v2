import { Button, Checkbox, Empty, Flex, List, Space, Typography } from 'antd';
import { useQueryClient } from '@tanstack/react-query';
import { useSearchParams } from 'react-router';

import { queryKeys, useRunLog, type RunOut } from '@supportx/api-client';
import { useListChannel, type RealtimeMessage } from '@supportx/realtime';
import { ToneTag, useDateTime, useLabel, type Tone } from '@supportx/ui';

import { AUTOMATION_TYPES, useAutomationType } from './automationTypes';

const TONE: Record<string, Tone> = {
  applied: 'success',
  partial: 'warning',
  failed: 'error',
  no_change: 'default',
  own_change: 'default',
};
const KNOWN = new Set(Object.keys(TONE));

/**
 * The trigger run log of the open record type (REQ-RUL-027 AC2; WP-048a S3): newest first, kept
 * 30 days, "Failed only" a quick filter. A failing-rule notice opens it on that rule
 * (`?automation=…&outcome=failed`). Rows name the rule and the outcome, never a record's values;
 * the server shows only the record types the reader may see. Live (rule c): a run that changed
 * a record arrives with that record type's list event, a failed or partly failed one on the run
 * log's own channel; a run that changed nothing and did not fail is the known gap.
 */
export function RunLogTab() {
  const t = useLabel();
  const dates = useDateTime();
  const recordType = useAutomationType();
  const queryClient = useQueryClient();
  const covers = [queryKeys.automation.runLogs(recordType)];
  const refresh = (message: RealtimeMessage) => {
    if (message.covered !== true) void queryClient.invalidateQueries({ queryKey: covers[0] });
  };
  const list = AUTOMATION_TYPES.find((type) => type.code === recordType)?.list ?? null;
  useListChannel(list, refresh, { covers });
  useListChannel(`automation_runs.${recordType}`, refresh, { covers });
  const [params, setParams] = useSearchParams();
  const automationId = params.get('automation') ?? undefined;
  const failedOnly = params.get('outcome') === 'failed';
  const log = useRunLog({
    recordType,
    automationId,
    outcome: failedOnly ? 'failed' : undefined,
  });
  const rows = (log.data?.pages ?? []).flatMap((page) => page.items);
  const setParam = (key: string, value: string | undefined) => {
    setParams(
      (now) => {
        const next = new URLSearchParams(now);
        if (value === undefined) next.delete(key);
        else next.set(key, value);
        return next;
      },
      { replace: true },
    );
  };
  return (
    <Flex vertical gap={8} data-testid="run-log">
      <Space wrap>
        <Checkbox
          checked={failedOnly}
          onChange={(event) => {
            setParam('outcome', event.target.checked ? 'failed' : undefined);
          }}
          data-testid="run-log-failed"
        >
          {t('automation.run_log.failed_only')}
        </Checkbox>
        {automationId !== undefined && (
          <Button
            size="small"
            onClick={() => {
              setParam('automation', undefined);
            }}
            data-testid="run-log-all-rules"
          >
            {t('automation.run_log.all_rules')}
          </Button>
        )}
      </Space>
      <List<RunOut>
        loading={log.isPending}
        dataSource={rows}
        locale={{
          emptyText: (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={t('automation.run_log.empty')}
            />
          ),
        }}
        renderItem={(run) => (
          <List.Item data-testid={`run-log-${run.id}`}>
            <Space wrap>
              <Typography.Text strong>
                <bdi>{run.automation_name ?? t('automation.someone_rule')}</bdi>
              </Typography.Text>
              {KNOWN.has(run.outcome) && (
                <ToneTag tone={TONE[run.outcome] ?? 'default'}>
                  {t(`automation_outcome.${run.outcome}`)}
                </ToneTag>
              )}
              <Typography.Text type="secondary">{dates.format(run.occurred_at)}</Typography.Text>
            </Space>
          </List.Item>
        )}
      />
      {log.hasNextPage && (
        <Button
          onClick={() => void log.fetchNextPage()}
          loading={log.isFetchingNextPage}
          data-testid="run-log-more"
        >
          {t('automation.run_log.more')}
        </Button>
      )}
    </Flex>
  );
}
