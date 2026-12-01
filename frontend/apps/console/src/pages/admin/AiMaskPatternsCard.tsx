import { App, Button, Flex, Input, List, Select, Space, Switch, Table, Typography } from 'antd';
import { useState } from 'react';

import {
  type MaskPattern,
  queryKeys,
  useAddMaskPattern,
  useMaskingReport,
  useMaskPatterns,
  useRemoveMaskPattern,
  useToggleMaskPattern,
  useTryMaskPattern,
} from '@supportx/api-client';
import { useTenantChannel } from '@supportx/realtime';
import {
  lengthLimit,
  reportError,
  SettingsCard,
  useDateTime,
  useLabel,
  useLicence,
} from '@supportx/ui';

import { fieldProblems } from './branding/checks';
import { FieldProblem } from './branding/FieldProblem';

// WP-059a S2b (REQ-AI-019): the tenant's own masking patterns (an account number, a customer ID
// format), masked in every AI call like the built-in kinds. A pattern is tried on sample text
// before it is saved (nothing is kept). The report says how many values of each kind each
// feature masked per day: counts, never the values. Each pattern applies on its own (add,
// switch, remove), so this card sits outside the page's save bar. Live: another admin's change
// shows at once (ai.settings.changed).

const REPORT_DAYS = [7, 30, 90] as const;

export function AiMaskPatternsCard() {
  const t = useLabel();
  const { writable } = useLicence();
  const { formatDay } = useDateTime();
  const { message } = App.useApp();
  const patterns = useMaskPatterns();
  const [days, setDays] = useState<number>(30);
  const report = useMaskingReport(days);
  useTenantChannel(
    (m) => {
      if (m.type === 'ai.settings_changed') {
        void patterns.refetch();
        void report.refetch();
      }
    },
    { covers: [queryKeys.ai.maskPatterns] },
  );
  const add = useAddMaskPattern();
  const toggle = useToggleMaskPattern();
  const remove = useRemoveMaskPattern();
  const tryIt = useTryMaskPattern();
  const [name, setName] = useState('');
  const [pattern, setPattern] = useState('');
  const [sample, setSample] = useState('');

  const problems = { ...fieldProblems(add.error), ...fieldProblems(tryIt.error) };
  const said = (field: string) => {
    const found = problems[field];
    return found ? found.map((p) => t(p.key, p.params)).join(' ') : null;
  };

  const onAdd = () => {
    add.mutate(
      { name: name.trim(), pattern },
      {
        onSuccess: () => {
          setName('');
          setPattern('');
          setSample('');
          tryIt.reset();
          void message.success(t('ai.mask.added'));
        },
        onError: (error) => {
          if (Object.keys(fieldProblems(error)).length === 0) reportError(error);
        },
      },
    );
  };
  const onTry = () => {
    tryIt.mutate(
      { pattern, sample },
      {
        onError: (error) => {
          if (Object.keys(fieldProblems(error)).length === 0) reportError(error);
        },
      },
    );
  };

  return (
    <SettingsCard title={t('ai.mask.title')} testId="ai-card-mask-patterns">
      <Space direction="vertical" size="middle" style={{ width: '100%' }}>
        <Typography.Text type="secondary">{t('ai.mask.help')}</Typography.Text>
        <List
          data-testid="ai-mask-patterns"
          locale={{ emptyText: t('ai.mask.none') }}
          dataSource={patterns.data ?? []}
          renderItem={(row: MaskPattern) => (
            <List.Item
              data-testid={`ai-mask-pattern-${row.id}`}
              actions={[
                <Switch
                  key="on"
                  size="small"
                  checked={row.enabled}
                  disabled={!writable}
                  aria-label={t('ai.mask.enabled', { name: row.name })}
                  onChange={(enabled) => {
                    toggle.mutate({ pattern: row, enabled }, { onError: reportError });
                  }}
                />,
                <Button
                  key="remove"
                  type="link"
                  danger
                  disabled={!writable}
                  data-testid={`ai-mask-remove-${row.id}`}
                  onClick={() => {
                    remove.mutate(row, { onError: reportError });
                  }}
                >
                  {t('ai.mask.remove')}
                </Button>,
              ]}
            >
              <List.Item.Meta
                title={row.name}
                description={
                  // A pattern is code-like text: left to right even in an Arabic or Urdu screen.
                  <Typography.Text code dir="ltr">
                    {row.pattern}
                  </Typography.Text>
                }
              />
            </List.Item>
          )}
        />
        <Flex vertical gap="small" data-testid="ai-mask-new">
          <Typography.Text strong>{t('ai.mask.new')}</Typography.Text>
          <FieldProblem testId="ai-mask-name-field" id="ai-mask-name-error" message={said('name')}>
            <Input
              value={name}
              count={lengthLimit(80)}
              disabled={!writable}
              placeholder={t('ai.mask.name')}
              aria-label={t('ai.mask.name')}
              data-testid="ai-mask-name"
              onChange={(e) => {
                setName(e.target.value);
              }}
            />
          </FieldProblem>
          <FieldProblem
            testId="ai-mask-pattern-field"
            id="ai-mask-pattern-error"
            message={said('pattern')}
          >
            <Input
              value={pattern}
              count={lengthLimit(200)}
              dir="ltr"
              disabled={!writable}
              placeholder={t('ai.mask.pattern')}
              aria-label={t('ai.mask.pattern')}
              aria-describedby="ai-mask-pattern-error"
              data-testid="ai-mask-pattern"
              onChange={(e) => {
                setPattern(e.target.value);
                tryIt.reset();
              }}
            />
          </FieldProblem>
          <Input.TextArea
            value={sample}
            count={lengthLimit(2000)}
            rows={2}
            disabled={!writable}
            placeholder={t('ai.mask.sample')}
            aria-label={t('ai.mask.sample')}
            data-testid="ai-mask-sample"
            onChange={(e) => {
              setSample(e.target.value);
            }}
          />
          {tryIt.data && (
            <div data-testid="ai-mask-tried" role="status">
              <Typography.Text type="secondary">
                {t('ai.mask.caught', { count: tryIt.data.caught })}
              </Typography.Text>
              <Typography.Paragraph code style={{ whiteSpace: 'pre-wrap', marginBottom: 0 }}>
                {tryIt.data.masked}
              </Typography.Paragraph>
            </div>
          )}
          <Space wrap>
            <Button
              disabled={!writable || pattern === '' || sample === ''}
              loading={tryIt.isPending}
              data-testid="ai-mask-try"
              onClick={onTry}
            >
              {t('ai.mask.try')}
            </Button>
            <Button
              type="primary"
              disabled={!writable || name.trim() === '' || pattern === ''}
              loading={add.isPending}
              data-testid="ai-mask-add"
              onClick={onAdd}
            >
              {t('ai.mask.add')}
            </Button>
          </Space>
        </Flex>
        <Flex vertical gap="small" data-testid="ai-mask-report">
          <Flex justify="space-between" align="center" wrap gap="small">
            <Typography.Text strong>{t('ai.mask.report')}</Typography.Text>
            <Select
              value={days}
              onChange={setDays}
              aria-label={t('ai.mask.report_period')}
              data-testid="ai-mask-report-days"
              options={REPORT_DAYS.map((n) => ({
                value: n,
                label: t('ai.mask.last_days', { count: n }),
              }))}
            />
          </Flex>
          <Table
            size="small"
            pagination={false}
            scroll={{ x: true }}
            rowKey={(r) => `${r.day}-${r.feature}-${r.kind}`}
            dataSource={report.data ?? []}
            locale={{ emptyText: t('ai.mask.report_empty') }}
            columns={[
              {
                title: t('ai.mask.day'),
                dataIndex: 'day',
                render: (day: string) => formatDay(day),
              },
              {
                title: t('ai.mask.feature'),
                dataIndex: 'feature',
                render: (code: string) => t(`ai_feature.${code}`),
              },
              {
                title: t('ai.mask.kind'),
                dataIndex: 'kind',
                render: (code: string) => t(`ai_mask_kind.${code.toLowerCase()}`),
              },
              { title: t('ai.mask.count'), dataIndex: 'count', align: 'end' },
            ]}
          />
        </Flex>
      </Space>
    </SettingsCard>
  );
}
