import { useQueryClient } from '@tanstack/react-query';
import { Button, Descriptions, Flex, Select, Table, Typography } from 'antd';
import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router';

import {
  queryKeys,
  useAiCall,
  useAiCalls,
  useAiSettings,
  type AiCall,
  type AiCallStatus,
} from '@supportx/api-client';
import { refreshList, useListChannel, type RealtimeMessage } from '@supportx/realtime';
import {
  Drawer,
  NoAccess,
  PageHeader,
  ToneTag,
  useAccess,
  useDateTime,
  useLabel,
  type Tone,
} from '@supportx/ui';

// Admin › AI › Log (WP-059a S4b; REQ-AI-033): what the AI did, for `ai.view_logs` holders (a
// bank's compliance team). Newest first, filtered by feature, status and outcome. The list shows
// facts only; the masked text is read when one entry is opened, and each opening is audited.

const STATUSES: AiCallStatus[] = ['ok', 'failed', 'refused'];
const OUTCOMES = ['accepted', 'edited', 'rejected', 'ignored'] as const;
const STATUS_TONES: Record<string, Tone> = { ok: 'success', failed: 'error', refused: 'warning' };
const PAGE = 50;
const MAX_SHOWN = 200; // the server's page cap; past it, narrow the filters

/** A busy tenant's AI calls refresh the log at most once every 2 s. */
export const AI_LOG_REFRESH_MS = 2000;

/**
 * Live AI log (rule c; #667 review): a call written or its outcome given arrives on the log's
 * own channel, which only `ai.view_logs` holders join, with no ID in it. A burst is one trailing
 * refresh; the rows already shown, and an open entry, are fetched again in one pass, as #769's
 * run log does.
 */
function useLiveAiLog(allowed: boolean): void {
  const queryClient = useQueryClient();
  const key = queryKeys.ai.calls;
  const last = useRef(0);
  const pending = useRef<number | null>(null);
  const refresh = (message: RealtimeMessage) => {
    if (message.covered === true || pending.current !== null) return;
    const wait = Math.max(0, last.current + AI_LOG_REFRESH_MS - Date.now());
    pending.current = window.setTimeout(() => {
      pending.current = null;
      last.current = Date.now();
      refreshList(queryClient, key);
    }, wait);
  };
  useListChannel(allowed ? 'ai_calls' : null, refresh, { covers: [key] });
  useEffect(
    () => () => {
      if (pending.current !== null) window.clearTimeout(pending.current);
    },
    [],
  );
}

export function AiLogPage() {
  const t = useLabel();
  const dates = useDateTime();
  const { can } = useAccess();
  const allowed = can('ai.view_logs');
  const features = useAiSettings(allowed, true).data?.features ?? [];
  const [feature, setFeature] = useState<string | undefined>();
  const [status, setStatus] = useState<AiCallStatus | undefined>();
  const [outcome, setOutcome] = useState<string | undefined>();
  const [shown, setShown] = useState(PAGE);
  const [open, setOpen] = useState<string | null>(null);
  const page = useAiCalls({ feature, status, outcome, limit: shown }, allowed);
  useLiveAiLog(allowed);
  if (!allowed) return <NoAccess titleKey="ai_log.title" />;
  const rows = page.data?.items ?? [];
  const more = page.data?.has_more === true;
  const reset = () => {
    setShown(PAGE);
  };
  return (
    <Flex vertical gap={12} data-testid="ai-log">
      <PageHeader title={t('ai_log.title')} />
      <Typography.Paragraph type="secondary" style={{ marginBottom: 0 }}>
        {t('ai_log.intro')}
      </Typography.Paragraph>
      <Flex gap={8} wrap>
        <Select<string>
          allowClear
          style={{ minWidth: 200 }}
          placeholder={t('ai_log.any_feature')}
          aria-label={t('ai_log.feature')}
          value={feature}
          onChange={(value) => {
            setFeature(value);
            reset();
          }}
          options={features.map((f) => ({ value: f.code, label: t(`ai_feature.${f.code}`) }))}
          data-testid="ai-log-feature"
        />
        <Select<AiCallStatus>
          allowClear
          style={{ minWidth: 160 }}
          placeholder={t('ai_log.any_status')}
          aria-label={t('ai_log.status')}
          value={status}
          onChange={(value) => {
            setStatus(value);
            reset();
          }}
          options={STATUSES.map((s) => ({ value: s, label: t(`ai_call_status.${s}`) }))}
          data-testid="ai-log-status"
        />
        <Select<string>
          allowClear
          style={{ minWidth: 160 }}
          placeholder={t('ai_log.any_outcome')}
          aria-label={t('ai_log.outcome')}
          value={outcome}
          onChange={(value) => {
            setOutcome(value);
            reset();
          }}
          options={OUTCOMES.map((o) => ({ value: o, label: t(`ai_outcome.${o}`) }))}
          data-testid="ai-log-outcome"
        />
      </Flex>
      <Table<AiCall>
        rowKey="id"
        size="small"
        loading={page.isLoading}
        dataSource={rows}
        pagination={false}
        scroll={{ x: 800 }}
        locale={{ emptyText: t('ai_log.empty') }}
        onRow={(row) => ({
          onClick: () => {
            setOpen(row.id);
          },
          style: { cursor: 'pointer' },
        })}
        columns={[
          {
            key: 'when',
            title: t('ai_log.when'),
            render: (_: unknown, row) => dates.format(row.created_at),
          },
          {
            key: 'feature',
            title: t('ai_log.feature'),
            render: (_: unknown, row) => t(`ai_feature.${row.feature}`),
          },
          {
            key: 'status',
            title: t('ai_log.status'),
            render: (_: unknown, row) => (
              <ToneTag tone={STATUS_TONES[row.status] ?? 'default'}>
                {t(`ai_call_status.${row.status}`)}
              </ToneTag>
            ),
          },
          {
            key: 'outcome',
            title: t('ai_log.outcome'),
            render: (_: unknown, row) =>
              row.outcome ? t(`ai_outcome.${row.outcome}`) : t('ai_log.no_outcome'),
          },
          {
            key: 'model',
            title: t('ai_log.model'),
            render: (_: unknown, row) => <bdi dir="ltr">{row.model}</bdi>,
          },
          {
            key: 'open',
            title: <span className="sx-visually-hidden">{t('ai_log.open')}</span>,
            render: (_: unknown, row) => (
              <Button
                type="link"
                size="small"
                onClick={(event) => {
                  event.stopPropagation();
                  setOpen(row.id);
                }}
                data-testid={`ai-log-open-${row.id}`}
              >
                {t('ai_log.open')}
              </Button>
            ),
          },
        ]}
      />
      {more && rows.length < MAX_SHOWN && (
        <Button
          onClick={() => {
            setShown((n) => Math.min(n + PAGE, MAX_SHOWN));
          }}
          data-testid="ai-log-more"
        >
          {t('ai_log.more')}
        </Button>
      )}
      {more && rows.length >= MAX_SHOWN && (
        <Typography.Text type="secondary">{t('ai_log.narrow')}</Typography.Text>
      )}
      <AiCallDrawer
        id={open}
        onClose={() => {
          setOpen(null);
        }}
      />
      <Link to="/admin/ai">{t('ai_log.back')}</Link>
    </Flex>
  );
}

/** One entry: read (and audited) only while it is open. */
function AiCallDrawer({ id, onClose }: { id: string | null; onClose: () => void }) {
  const t = useLabel();
  const dates = useDateTime();
  const entry = useAiCall(id);
  const row = entry.data;
  return (
    <Drawer
      open={id !== null}
      onClose={onClose}
      title={t('ai_log.entry')}
      width={560}
      destroyOnHidden
      data-testid="ai-log-entry"
    >
      {row && (
        <Flex vertical gap={12}>
          <Descriptions column={1} size="small" bordered>
            <Descriptions.Item label={t('ai_log.when')}>
              {dates.format(row.created_at)}
            </Descriptions.Item>
            <Descriptions.Item label={t('ai_log.feature')}>
              {t(`ai_feature.${row.feature}`)}
            </Descriptions.Item>
            <Descriptions.Item label={t('ai_log.model')}>
              <bdi dir="ltr">{row.model}</bdi>
            </Descriptions.Item>
            <Descriptions.Item label={t('ai_log.status')}>
              {t(`ai_call_status.${row.status}`)}
            </Descriptions.Item>
            <Descriptions.Item label={t('ai_log.outcome')}>
              {row.outcome ? t(`ai_outcome.${row.outcome}`) : t('ai_log.no_outcome')}
              {row.edit_ratio !== null
                ? ` · ${t('ai_log.changed', { percent: row.edit_ratio })}`
                : ''}
            </Descriptions.Item>
            <Descriptions.Item label={t('ai_log.masked')}>
              {t('ai_log.masked_count', { count: row.masked_values })}
            </Descriptions.Item>
            <Descriptions.Item label={t('ai_log.tokens')}>
              {t('ai_log.tokens_value', {
                input: row.input_tokens ?? 0,
                output: row.output_tokens ?? 0,
              })}
            </Descriptions.Item>
          </Descriptions>
          <Typography.Title level={3} style={{ fontSize: 15, margin: 0 }}>
            {t('ai_log.sent')}
          </Typography.Title>
          <Typography.Paragraph
            style={{ whiteSpace: 'pre-wrap', margin: 0 }}
            data-testid="ai-log-sent"
          >
            {row.masked_input ?? t('ai_log.no_text')}
          </Typography.Paragraph>
          <Typography.Title level={3} style={{ fontSize: 15, margin: 0 }}>
            {t('ai_log.answer')}
          </Typography.Title>
          <Typography.Paragraph style={{ whiteSpace: 'pre-wrap', margin: 0 }}>
            {row.output ?? t('ai_log.no_text')}
          </Typography.Paragraph>
        </Flex>
      )}
    </Drawer>
  );
}
