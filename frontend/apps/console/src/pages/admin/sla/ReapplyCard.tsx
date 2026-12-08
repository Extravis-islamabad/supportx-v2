import { useQueryClient } from '@tanstack/react-query';
import { Alert, Button, Card, Checkbox, Modal, Progress, Space, Spin, Typography } from 'antd';
import { useState } from 'react';

import {
  queryKeys,
  SLA_REAPPLY_CHANGED,
  useSlaReapply,
  useSlaReapplyCount,
  useSlaReapplyJob,
} from '@supportx/api-client';
import { usePersonalChannel } from '@supportx/realtime';
import { FormProblem, useFormProblem, useLabel } from '@supportx/ui';

/**
 * REQ-SLA-031 AC2: re-apply a policy's current version to the open records still on an older
 * one. Records already running keep their version until this is asked (AC1). It runs as a
 * background job; its counts arrive live on the admin's own channel.
 */
export function ReapplyCard({ recordType, policyId }: { recordType: string; policyId: string }) {
  const t = useLabel();
  const start = useSlaReapply(recordType);
  const problem = useFormProblem();
  const [jobId, setJobId] = useState<string>();
  const [asking, setAsking] = useState(false);
  const [blindOk, setBlindOk] = useState(false);
  const queryClient = useQueryClient();
  usePersonalChannel(
    (message) => {
      if (jobId === undefined || message.type !== SLA_REAPPLY_CHANGED) return;
      if (!message.ids.includes(jobId)) return;
      void queryClient.invalidateQueries({ queryKey: queryKeys.sla.reapplyJob(jobId) });
    },
    { covers: jobId === undefined ? [] : [queryKeys.sla.reapplyJob(jobId)] },
  );
  const job = useSlaReapplyJob(jobId).data;
  // F3 (QA 12-08): the confirmation says how many open records move, counted when it opens.
  const count = useSlaReapplyCount(recordType, policyId, asking);
  const counted = count.data;
  const none = counted?.open_records === 0;
  // A failed count says so plainly; starting then needs a second, explicit confirmation, so
  // nobody re-applies without knowing (coordinator, on lane C's review).
  const countFailed = count.isError;
  const close = () => {
    setAsking(false);
    setBlindOk(false);
  };
  const running = job !== undefined && (job.status === 'queued' || job.status === 'running');
  return (
    <Card size="small" title={t('sla.reapply.title')} data-testid="sla-reapply">
      <Space direction="vertical" style={{ width: '100%' }}>
        <Typography.Text type="secondary">{t('sla.reapply.help')}</Typography.Text>
        <FormProblem problem={problem} />
        <Button
          loading={start.isPending || running}
          onClick={() => {
            setAsking(true);
          }}
          data-testid="sla-reapply-start"
        >
          {t('sla.reapply.start')}
        </Button>
        {job !== undefined && (
          <div data-testid="sla-reapply-job" aria-live="polite">
            <Progress
              percent={job.total === 0 ? 100 : Math.round((job.processed / job.total) * 100)}
              status={job.status === 'failed' ? 'exception' : undefined}
              aria-label={t('sla.reapply.progress')}
            />
            <Typography.Text>
              {job.status === 'done' || job.status === 'failed'
                ? t(`sla_reapply_status.${job.status}`, {
                    done: job.done_count,
                    skipped: job.skipped_count,
                    total: job.total,
                  })
                : t('sla.reapply.running', { processed: job.processed, total: job.total })}
            </Typography.Text>
          </div>
        )}
        {job?.status === 'failed' && (
          <Alert
            type="error"
            showIcon
            message={t('sla.reapply.failed')}
            description={
              job.failure_code == null ? undefined : t(`sla_reapply_failure.${job.failure_code}`)
            }
            data-testid="sla-reapply-failed"
          />
        )}
      </Space>
      <Modal
        open={asking}
        title={t('sla.reapply.confirm_title')}
        okText={t('sla.reapply.start')}
        cancelText={t('actions.cancel')}
        okButtonProps={{
          disabled: countFailed ? !blindOk : counted === undefined || none,
        }}
        onCancel={close}
        onOk={() => {
          close();
          problem.clear();
          start.mutate(
            { key: crypto.randomUUID(), policyId },
            {
              onSuccess: (made) => {
                setJobId(made.id);
              },
              onError: (error) => {
                problem.show(error);
              },
            },
          );
        }}
      >
        <Space direction="vertical">
          <Typography.Text>{t('sla.reapply.confirm_body')}</Typography.Text>
          <Typography.Text strong data-testid="sla-reapply-count" aria-live="polite">
            {countFailed ? (
              <Typography.Text type="danger">{t('sla.reapply.count_failed')}</Typography.Text>
            ) : counted === undefined ? (
              <Space>
                <Spin size="small" />
                {t('sla.reapply.counting')}
              </Space>
            ) : none ? (
              t('sla.reapply.confirm_none')
            ) : (
              t('sla.reapply.confirm_count', {
                count: counted.open_records,
                version: counted.policy_version,
              })
            )}
          </Typography.Text>
          {countFailed && (
            <Checkbox
              checked={blindOk}
              onChange={(event) => {
                setBlindOk(event.target.checked);
              }}
              data-testid="sla-reapply-blind-ok"
            >
              {t('sla.reapply.confirm_unchecked')}
            </Checkbox>
          )}
        </Space>
      </Modal>
    </Card>
  );
}
