import { DeleteOutlined, EditOutlined, LinkOutlined, PlusOutlined } from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import {
  App,
  Button,
  Flex,
  Form,
  Input,
  InputNumber,
  Modal,
  Progress,
  Select,
  Typography,
} from 'antd';
import { useState } from 'react';
import { Link } from 'react-router';

import {
  ApiError,
  contractLinesKey,
  useContractLine,
  useContractLines,
  type Contract,
  type ContractEntitlementUnit,
  type ContractLine,
  type ContractLineInput,
  type ContractLinePeriod,
} from '@supportx/api-client';
import { useRecordChannel } from '@supportx/realtime';
import {
  EmptyText,
  WriteButton,
  lengthLimit,
  reportError,
  useAccess,
  useAppearance,
  useDateTime,
  useLabel,
} from '@supportx/ui';

import { IncidentPicker } from '../incidents/IncidentPicker';
import { lastDay } from './period';

const PERIODS: readonly ContractLinePeriod[] = ['term', 'per_year', 'per_month'];
const UNITS: readonly ContractEntitlementUnit[] = ['none', 'hours', 'call_outs'];
const CLOSED = new Set(['canceled', 'renewed']);

function money(locale: string, currency: string, amount: string | null | undefined) {
  if (amount == null) return null;
  return new Intl.NumberFormat(locale, {
    style: 'currency',
    currency,
    currencyDisplay: 'code',
  }).format(Number(amount));
}

/**
 * A contract's line items and their entitlements (WP-065 B6; REQ-CON-018, REQ-CON-009): what
 * it covers, line by line, with costs only for readers holding contracts.view_costs (D-164),
 * and for a line with an entitlement, how much of this period is used. Use is fed from linked
 * work, never typed: each incident logged against a line is one call-out, and its logged time
 * counts as hours. A titled section of the Details tab (QA-1222-3). Live on the contract's
 * channel (a line change moves the contract).
 */
export function ContractLines({ contract }: { contract: Contract }) {
  const t = useLabel();
  const dates = useDateTime();
  const { locale } = useAppearance();
  const { can } = useAccess();
  const { modal } = App.useApp();
  const queryClient = useQueryClient();
  const key = contractLinesKey(contract.id);
  const found = useContractLines(contract.id);
  const change = useContractLine(contract.id);
  const manage =
    can('contracts.edit') && !CLOSED.has(contract.status) && contract.deleted_at === null;
  const costs = can('contracts.view_costs');
  const [editing, setEditing] = useState<ContractLine | 'new' | null>(null);
  const [linking, setLinking] = useState<ContractLine | null>(null);
  useRecordChannel(
    'contract',
    contract.id,
    (message) => {
      if (message.covered === true) return; // a refresh: `covers` refetched them
      void queryClient.invalidateQueries({ queryKey: key });
    },
    { covers: [key] },
  );
  const data = found.data;
  const lines = data?.lines ?? [];
  const currency = data?.currency ?? contract.currency;
  return (
    <Flex vertical gap={8} data-testid="contract-lines">
      <Flex justify="space-between" align="center" gap={8} wrap>
        <Typography.Text strong>{t('contract.section.lines')}</Typography.Text>
        {manage && (
          <WriteButton
            icon={<PlusOutlined />}
            onClick={() => {
              setEditing('new');
            }}
            data-testid="contract-line-add"
          >
            {t('contract.lines.add')}
          </WriteButton>
        )}
      </Flex>
      {found.isSuccess && lines.length === 0 && <EmptyText>{t('contract.lines.none')}</EmptyText>}
      {lines.map((line) => (
        <Flex
          key={line.id}
          vertical
          gap={4}
          data-testid="contract-line"
          style={{ borderTop: '1px solid var(--ant-color-split)', paddingTop: 8 }}
        >
          <Flex justify="space-between" align="center" gap={8} wrap>
            <Flex gap={8} wrap align="baseline">
              <Typography.Text strong>
                <bdi>{line.description}</bdi>
              </Typography.Text>
              <Typography.Text type="secondary">× {line.quantity}</Typography.Text>
              {costs && line.line_total != null && (
                <bdi dir="ltr" data-testid="contract-line-total">
                  {money(locale, currency, line.line_total)}
                </bdi>
              )}
            </Flex>
            {manage && (
              <Flex gap={4}>
                {line.entitlement_unit !== 'none' && (
                  <Button
                    size="small"
                    icon={<LinkOutlined />}
                    onClick={() => {
                      setLinking(line);
                    }}
                    data-testid="contract-line-link"
                  >
                    {t('contract.lines.link_work')}
                  </Button>
                )}
                <Button
                  type="text"
                  size="small"
                  icon={<EditOutlined />}
                  aria-label={t('contract.lines.edit', { description: line.description })}
                  onClick={() => {
                    setEditing(line);
                  }}
                  data-testid="contract-line-edit"
                />
                <Button
                  type="text"
                  size="small"
                  danger
                  icon={<DeleteOutlined />}
                  aria-label={t('contract.lines.remove', { description: line.description })}
                  onClick={() => {
                    modal.confirm({
                      title: t('contract.lines.remove_confirm', { description: line.description }),
                      okText: t('contract.lines.remove_ok'),
                      okButtonProps: { danger: true },
                      cancelText: t('actions.cancel'),
                      onOk: () =>
                        change
                          .mutateAsync({ op: 'remove', lineId: line.id, version: contract.version })
                          .catch(reportError),
                    });
                  }}
                  data-testid="contract-line-remove"
                />
              </Flex>
            )}
          </Flex>
          {line.entitlement_unit !== 'none' && line.entitlement != null && (
            <Flex vertical gap={2} data-testid="contract-line-usage">
              <Typography.Text type="secondary">
                {t(`contract_entitlement_unit.${line.entitlement_unit}`)} ·{' '}
                {t(`contract_line_period.${line.period}`)}
              </Typography.Text>
              {line.usage ? (
                <>
                  <Progress
                    percent={Math.min(line.usage.percent, 100)}
                    status={line.usage.percent >= line.alert_percent ? 'exception' : 'normal'}
                    showInfo={false}
                    size="small"
                    aria-label={t('contract.lines.used_of', {
                      used: line.usage.used,
                      entitled: line.usage.entitled,
                      remaining: line.usage.remaining,
                    })}
                  />
                  <Typography.Text data-testid="contract-line-used">
                    {t('contract.lines.used_of', {
                      used: new Intl.NumberFormat(locale).format(Number(line.usage.used)),
                      entitled: new Intl.NumberFormat(locale).format(Number(line.usage.entitled)),
                      remaining: new Intl.NumberFormat(locale).format(Number(line.usage.remaining)),
                    })}
                  </Typography.Text>
                  {Number(line.usage.over) > 0 && (
                    <Typography.Text type="danger">
                      {t('contract.lines.over', {
                        over: new Intl.NumberFormat(locale).format(Number(line.usage.over)),
                      })}
                    </Typography.Text>
                  )}
                  <Typography.Text type="secondary">
                    {t('contract.lines.period_span', {
                      start: dates.formatDay(line.usage.period_start),
                      end:
                        line.usage.period_end === null
                          ? '…'
                          : dates.formatDay(lastDay(line.usage.period_end)),
                    })}
                  </Typography.Text>
                </>
              ) : (
                <Typography.Text type="secondary">
                  {t('contract.lines.outside_term')}
                </Typography.Text>
              )}
            </Flex>
          )}
          {line.work.length > 0 && (
            <Flex vertical gap={2} data-testid="contract-line-work">
              <Typography.Text type="secondary">{t('contract.lines.work')}</Typography.Text>
              <Flex gap={8} wrap>
                {line.work.map((w) => (
                  <Flex key={w.use_id} gap={4} align="center" data-testid="contract-line-work-item">
                    {w.restricted ? (
                      <Typography.Text type="secondary">
                        {t('contract.lines.restricted')}
                      </Typography.Text>
                    ) : (
                      <Link to={`/incidents/${w.work_item_id}`}>
                        <bdi>{w.display_id}</bdi>
                        {w.subject ? (
                          <>
                            {' '}
                            <bdi>{w.subject}</bdi>
                          </>
                        ) : null}
                      </Link>
                    )}
                    {manage && (
                      <Button
                        type="text"
                        size="small"
                        danger
                        icon={<DeleteOutlined />}
                        aria-label={t('contract.lines.unlink', {
                          work: w.display_id ?? t('contract.lines.restricted'),
                        })}
                        onClick={() => {
                          change
                            .mutateAsync({
                              op: 'unlink',
                              lineId: line.id,
                              useId: w.use_id,
                              version: contract.version,
                            })
                            .catch(reportError);
                        }}
                        data-testid="contract-line-unlink"
                      />
                    )}
                  </Flex>
                ))}
              </Flex>
            </Flex>
          )}
        </Flex>
      ))}
      {costs && data?.lines_total != null && lines.length > 0 && (
        <Typography.Text data-testid="contract-lines-total">
          {t('contract.lines.total')}{' '}
          <bdi dir="ltr">{money(locale, currency, data.lines_total)}</bdi>
        </Typography.Text>
      )}
      {editing !== null && (
        <LineDialog
          contract={contract}
          line={editing === 'new' ? undefined : editing}
          costs={costs}
          currency={currency}
          onClose={() => {
            setEditing(null);
          }}
        />
      )}
      {linking !== null && (
        <LinkDialog
          contract={contract}
          line={linking}
          onClose={() => {
            setLinking(null);
          }}
        />
      )}
    </Flex>
  );
}

interface LineDraft {
  description: string;
  quantity: number;
  unit_cost: number | null;
  period: ContractLinePeriod;
  entitlement_unit: ContractEntitlementUnit;
  entitlement: number | null;
  alert_percent: number;
}

function LineDialog({
  contract,
  line,
  costs,
  currency,
  onClose,
}: {
  contract: Contract;
  line?: ContractLine;
  costs: boolean;
  currency: string;
  onClose: () => void;
}) {
  const t = useLabel();
  const [form] = Form.useForm<LineDraft>();
  const change = useContractLine(contract.id);
  // Undefined until the field mounts: the line's own unit (or none) until then.
  const watched = Form.useWatch('entitlement_unit', form) as ContractEntitlementUnit | undefined;
  const unit = watched ?? line?.entitlement_unit ?? 'none';
  const initial: LineDraft = {
    description: line?.description ?? '',
    quantity: line?.quantity ?? 1,
    unit_cost: line?.unit_cost == null ? null : Number(line.unit_cost),
    period: line?.period ?? 'term',
    entitlement_unit: line?.entitlement_unit ?? 'none',
    entitlement: line?.entitlement == null ? null : Number(line.entitlement),
    alert_percent: line?.alert_percent ?? 80,
  };
  const save = (draft: LineDraft) => {
    const body: ContractLineInput = {
      description: draft.description.trim(),
      quantity: draft.quantity,
      period: draft.period,
      entitlement_unit: draft.entitlement_unit,
      entitlement:
        draft.entitlement_unit === 'none' || draft.entitlement == null
          ? null
          : String(draft.entitlement),
      alert_percent: draft.alert_percent,
      // A cost is sent only by someone who may see costs (D-164: else the server refuses it).
      ...(costs ? { unit_cost: draft.unit_cost == null ? null : draft.unit_cost.toFixed(2) } : {}),
    };
    const sent =
      line === undefined
        ? change.mutateAsync({ op: 'add', body, version: contract.version })
        : change.mutateAsync({ op: 'change', lineId: line.id, body, version: contract.version });
    sent.then(onClose).catch((error: unknown) => {
      if (error instanceof ApiError && error.fieldErrors.length > 0) {
        form.setFields(
          error.fieldErrors.map((f) => ({
            name: f.field.replace(/^body\./, '') as keyof LineDraft,
            errors: [t(f.message_key, f.params)],
          })),
        );
        return;
      }
      reportError(error);
    });
  };
  return (
    <Modal
      open
      title={
        line === undefined
          ? t('contract.lines.add')
          : t('contract.lines.edit', { description: line.description })
      }
      okText={t('actions.save')}
      cancelText={t('actions.cancel')}
      confirmLoading={change.isPending}
      onOk={() => {
        form.submit();
      }}
      onCancel={onClose}
      destroyOnHidden
      data-testid="contract-line-dialog"
      okButtonProps={{ 'data-testid': 'contract-line-save' }}
    >
      <Form<LineDraft> form={form} layout="vertical" initialValues={initial} onFinish={save}>
        <Form.Item
          name="description"
          label={t('contract.lines.description')}
          rules={[{ required: true, whitespace: true }]}
        >
          <Input count={lengthLimit(300)} data-testid="contract-line-description" />
        </Form.Item>
        <Flex gap={12} wrap>
          <Form.Item
            name="quantity"
            label={t('contract.lines.quantity')}
            style={{ flex: '1 1 120px' }}
          >
            <InputNumber min={1} max={1_000_000} precision={0} style={{ width: '100%' }} />
          </Form.Item>
          {costs && (
            <Form.Item
              name="unit_cost"
              label={t('contract.lines.unit_cost_in', { currency })}
              style={{ flex: '1 1 180px' }}
            >
              <InputNumber min={0} step={0.01} precision={2} style={{ width: '100%' }} />
            </Form.Item>
          )}
        </Flex>
        <Flex gap={12} wrap>
          <Form.Item
            name="entitlement_unit"
            label={t('contract.lines.entitlement_unit')}
            style={{ flex: '1 1 180px' }}
          >
            <Select
              data-testid="contract-line-unit"
              options={UNITS.map((u) => ({ value: u, label: t(`contract_entitlement_unit.${u}`) }))}
            />
          </Form.Item>
          {unit !== 'none' && (
            <Form.Item
              name="entitlement"
              label={t('contract.lines.entitlement')}
              rules={[{ required: true }]}
              style={{ flex: '1 1 140px' }}
            >
              <InputNumber
                min={0.01}
                step={1}
                precision={unit === 'call_outs' ? 0 : 2}
                style={{ width: '100%' }}
                data-testid="contract-line-entitlement"
              />
            </Form.Item>
          )}
        </Flex>
        {unit !== 'none' && (
          <Flex gap={12} wrap>
            <Form.Item
              name="period"
              label={t('contract.lines.period')}
              style={{ flex: '1 1 180px' }}
            >
              <Select
                data-testid="contract-line-period"
                options={PERIODS.map((p) => ({ value: p, label: t(`contract_line_period.${p}`) }))}
              />
            </Form.Item>
            <Form.Item
              name="alert_percent"
              label={t('contract.lines.alert_percent')}
              style={{ flex: '1 1 140px' }}
            >
              <InputNumber min={1} max={100} precision={0} style={{ width: '100%' }} />
            </Form.Item>
          </Flex>
        )}
      </Form>
    </Modal>
  );
}

function LinkDialog({
  contract,
  line,
  onClose,
}: {
  contract: Contract;
  line: ContractLine;
  onClose: () => void;
}) {
  const t = useLabel();
  const change = useContractLine(contract.id);
  const [chosen, setChosen] = useState<string | null>(null);
  return (
    <Modal
      open
      title={t('contract.lines.link_work_title', { description: line.description })}
      okText={t('contract.lines.link_work')}
      okButtonProps={{ disabled: chosen === null, 'data-testid': 'contract-line-link-save' }}
      cancelText={t('actions.cancel')}
      confirmLoading={change.isPending}
      onOk={() => {
        if (chosen === null) return;
        change
          .mutateAsync({
            op: 'link',
            lineId: line.id,
            workItemId: chosen,
            version: contract.version,
          })
          .then(onClose)
          .catch(reportError);
      }}
      onCancel={onClose}
      destroyOnHidden
      data-testid="contract-line-link-dialog"
    >
      <Flex vertical gap={8}>
        <Typography.Text type="secondary">{t('contract.lines.work_help')}</Typography.Text>
        <IncidentPicker
          value={chosen}
          onChange={(id) => {
            setChosen(id);
          }}
          ariaLabel={t('contract.lines.work_item')}
          testId="contract-line-work-picker"
        />
      </Flex>
    </Modal>
  );
}
