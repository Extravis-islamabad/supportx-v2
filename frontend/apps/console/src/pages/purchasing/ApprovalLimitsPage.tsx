import { useQueryClient } from '@tanstack/react-query';
import {
  App,
  Button,
  Card,
  Empty,
  Flex,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Select,
  Table,
  Typography,
} from 'antd';
import { useState } from 'react';

import {
  ApiError,
  approvalLimitsKey,
  useApprovalLimitChange,
  useApprovalLimits,
  useRoles,
  useUnits,
  type ApprovalLimit,
} from '@supportx/api-client';
import { useListFormat } from '@supportx/labels';
import { useTenantChannel } from '@supportx/realtime';
import {
  NoAccess,
  PageHeader,
  lengthLimit,
  reportError,
  useAccess,
  useAppearance,
  useLabel,
  usePageCrumbs,
} from '@supportx/ui';

import { GroupPicker, UserPicker } from '../incidents/pickers';
import { formatMoney } from './look';

/**
 * Purchase order approval limits (WP-065 B2; purchase_orders.configure). Per currency, bands of
 * an order's total incl. tax, [from, to), each with its approval stages: people, groups or roles,
 * and how a stage decides. An order below every band of its currency is approved at once; one in
 * a currency with no band, or in a gap, can't be submitted (the server refuses, never converts).
 * Changing a band never touches an order already waiting: its stages were fixed at submit.
 * Live: another admin's change arrives on the tenant broadcast.
 */

type Kind = 'person' | 'group' | 'role';
type Rule = 'any' | 'all' | 'majority';

interface ApproverDraft {
  kind: Kind;
  id: string | null;
}

interface StageDraft {
  rule: Rule;
  approvers: ApproverDraft[];
}

interface Draft {
  currency: string;
  min_total: number | null;
  max_total: number | null;
  stages: StageDraft[];
}

const RULES: Rule[] = ['any', 'all', 'majority'];
const KINDS: Kind[] = ['person', 'group', 'role'];
const EMPTY: Draft = {
  currency: '',
  min_total: 0,
  max_total: null,
  stages: [{ rule: 'any', approvers: [{ kind: 'person', id: null }] }],
};

function draftOf(limit: ApprovalLimit): Draft {
  return {
    currency: limit.currency,
    min_total: Number(limit.min_total),
    max_total: limit.max_total === null ? null : Number(limit.max_total),
    stages: limit.stages.map((s) => ({
      rule: s.rule,
      approvers: s.approvers.map((a) => ({ kind: a.kind, id: a.id })),
    })),
  };
}

function bodyOf(draft: Draft) {
  return {
    currency: draft.currency.trim().toUpperCase(),
    min_total: String(draft.min_total ?? 0),
    max_total: draft.max_total == null ? null : String(draft.max_total),
    stages: draft.stages.map((s) => ({
      rule: s.rule,
      approvers: s.approvers
        .filter((a): a is { kind: Kind; id: string } => a.id !== null)
        .map((a) => ({ kind: a.kind, id: a.id })),
    })),
  };
}

export function ApprovalLimitsPage() {
  const t = useLabel();
  const list = useListFormat();
  const { locale } = useAppearance();
  const { can } = useAccess();
  const allowed = can('purchase_orders.configure');
  const limits = useApprovalLimits(allowed);
  const change = useApprovalLimitChange();
  const roles = useRoles(allowed);
  const groups = useUnits('groups', allowed);
  const queryClient = useQueryClient();
  const { message } = App.useApp();
  const [editing, setEditing] = useState<ApprovalLimit | 'new' | null>(null);
  usePageCrumbs([
    { label: t('nav.purchasing'), path: '/purchasing' },
    { label: t('purchase_order.limits.title') },
  ]);
  useTenantChannel(
    (event) => {
      if (event.covered === true) return;
      if (event.type === 'procurement.approval_limits_changed') {
        void queryClient.invalidateQueries({ queryKey: approvalLimitsKey });
      }
    },
    { covers: [approvalLimitsKey] },
  );
  if (!allowed) return <NoAccess titleKey="purchase_order.limits.title" />;

  const people = limits.data?.people ?? {};
  const nameOf = (kind: string, id: string): string => {
    if (kind === 'person') return people[id] ?? t('purchase_order.limits.unknown_person');
    if (kind === 'group')
      return groups.data?.find((g) => g.id === id)?.name ?? t('purchase_order.limits.gone');
    return roles.data?.find((r) => r.id === id)?.name ?? t('purchase_order.limits.gone');
  };
  const rows = limits.data?.items ?? [];

  return (
    <Flex vertical gap={16}>
      <PageHeader
        title={t('purchase_order.limits.title')}
        description={t('purchase_order.limits.help')}
        extra={
          <Button
            type="primary"
            onClick={() => {
              setEditing('new');
            }}
            data-testid="approval-limits-add"
          >
            {t('purchase_order.limits.add')}
          </Button>
        }
      />
      <Card>
        <Table<ApprovalLimit>
          rowKey="id"
          loading={limits.isPending}
          dataSource={rows}
          pagination={false}
          data-testid="approval-limits-table"
          locale={{ emptyText: <Empty description={t('purchase_order.limits.empty')} /> }}
          columns={[
            {
              key: 'range',
              title: t('purchase_order.limits.column.total'),
              render: (_, row) => (
                <bdi data-testid="approval-limit-range">
                  {row.max_total === null
                    ? t('purchase_order.limits.from', {
                        min: formatMoney(locale, row.currency, row.min_total) ?? '',
                      })
                    : t('purchase_order.limits.between', {
                        min: formatMoney(locale, row.currency, row.min_total) ?? '',
                        max: formatMoney(locale, row.currency, row.max_total) ?? '',
                      })}
                </bdi>
              ),
            },
            {
              key: 'stages',
              title: t('purchase_order.limits.column.stages'),
              render: (_, row) => (
                <Flex vertical gap={2} data-testid="approval-limit-stages">
                  {row.stages.map((stage, i) => (
                    <Typography.Text key={i}>
                      {t('purchase_order.limits.stage_line', {
                        number: i + 1,
                        who: list(stage.approvers.map((a) => nameOf(a.kind, a.id))),
                        rule: t(`po_approval_rule.${stage.rule}`),
                      })}
                    </Typography.Text>
                  ))}
                </Flex>
              ),
            },
            {
              key: 'actions',
              title: '',
              align: 'end',
              render: (_, row) => (
                <Flex gap={8} justify="end">
                  <Button
                    size="small"
                    onClick={() => {
                      setEditing(row);
                    }}
                    data-testid="approval-limit-edit"
                  >
                    {t('actions.edit')}
                  </Button>
                  <Popconfirm
                    title={t('purchase_order.limits.remove_confirm')}
                    okText={t('purchase_order.limits.remove')}
                    cancelText={t('actions.cancel')}
                    onConfirm={() => {
                      change
                        .mutateAsync({ op: 'remove', id: row.id, version: row.version })
                        .then(() => void message.success(t('purchase_order.limits.removed')))
                        .catch(reportError);
                    }}
                  >
                    <Button size="small" danger data-testid="approval-limit-remove">
                      {t('purchase_order.limits.remove')}
                    </Button>
                  </Popconfirm>
                </Flex>
              ),
            },
          ]}
        />
      </Card>
      {editing !== null && (
        <LimitDialog
          limit={editing === 'new' ? undefined : editing}
          people={people}
          roles={(roles.data ?? []).map((r) => ({ value: r.id, label: r.name }))}
          onClose={() => {
            setEditing(null);
          }}
        />
      )}
      {groups.isError && (
        <Typography.Text type="danger">{t('errors.network_error')}</Typography.Text>
      )}
    </Flex>
  );
}

function LimitDialog({
  limit,
  people,
  roles,
  onClose,
}: {
  limit: ApprovalLimit | undefined;
  people: Record<string, string>;
  roles: { value: string; label: string }[];
  onClose: () => void;
}) {
  const t = useLabel();
  const [form] = Form.useForm<Draft>();
  const change = useApprovalLimitChange();
  const [key] = useState(() => crypto.randomUUID());
  const [problem, setProblem] = useState<string | null>(null);
  const save = (draft: Draft) => {
    setProblem(null);
    const body = bodyOf(draft);
    const sent =
      limit === undefined
        ? change.mutateAsync({ op: 'add', key, body })
        : change.mutateAsync({ op: 'change', id: limit.id, version: limit.version, body });
    sent.then(onClose).catch((error: unknown) => {
      if (error instanceof ApiError && error.fieldErrors.length > 0) {
        form.setFields(
          error.fieldErrors.map((f) => ({
            name: f.field.replace(/^body\./, '').split('.') as never,
            errors: [t(f.message_key, f.params)],
          })),
        );
        return;
      }
      if (error instanceof ApiError) {
        setProblem(t(error.messageKey, error.params));
        return;
      }
      reportError(error);
    });
  };
  return (
    <Modal
      open
      width={720}
      title={t(limit === undefined ? 'purchase_order.limits.add' : 'purchase_order.limits.edit')}
      okText={t('actions.save')}
      cancelText={t('actions.cancel')}
      confirmLoading={change.isPending}
      onOk={() => {
        form.submit();
      }}
      onCancel={onClose}
      destroyOnHidden
      data-testid="approval-limit-dialog"
      okButtonProps={{ 'data-testid': 'approval-limit-save' }}
    >
      {problem !== null && (
        <Typography.Paragraph type="danger" data-testid="approval-limit-problem">
          {problem}
        </Typography.Paragraph>
      )}
      <Form<Draft>
        form={form}
        layout="vertical"
        initialValues={limit === undefined ? EMPTY : draftOf(limit)}
        onFinish={save}
      >
        <Flex gap={12} wrap>
          <Form.Item
            name="currency"
            label={t('purchase_order.limits.currency')}
            rules={[{ required: true, len: 3 }]}
            style={{ flex: '0 1 120px' }}
          >
            <Input count={lengthLimit(3)} data-testid="approval-limit-currency" />
          </Form.Item>
          <Form.Item
            name="min_total"
            label={t('purchase_order.limits.min_total')}
            rules={[{ required: true }]}
            style={{ flex: '1 1 180px' }}
          >
            <InputNumber
              min={0}
              precision={2}
              style={{ width: '100%' }}
              data-testid="approval-limit-min"
            />
          </Form.Item>
          <Form.Item
            name="max_total"
            label={t('purchase_order.limits.max_total')}
            extra={t('purchase_order.limits.max_help')}
            style={{ flex: '1 1 180px' }}
          >
            <InputNumber
              min={0}
              precision={2}
              style={{ width: '100%' }}
              data-testid="approval-limit-max"
            />
          </Form.Item>
        </Flex>
        <Form.List name="stages">
          {(stages, stageOps) => (
            <Flex vertical gap={12}>
              {stages.map((stage, i) => (
                <Card
                  key={stage.key}
                  size="small"
                  title={t('purchase_order.limits.stage', { number: i + 1 })}
                  extra={
                    stages.length > 1 ? (
                      <Button
                        size="small"
                        onClick={() => {
                          stageOps.remove(stage.name);
                        }}
                      >
                        {t('purchase_order.limits.remove_stage')}
                      </Button>
                    ) : null
                  }
                  data-testid="approval-limit-stage"
                >
                  <Form.Item name={[stage.name, 'rule']} label={t('purchase_order.limits.rule')}>
                    <Select
                      options={RULES.map((r) => ({ value: r, label: t(`po_approval_rule.${r}`) }))}
                      data-testid="approval-limit-rule"
                    />
                  </Form.Item>
                  <Form.List name={[stage.name, 'approvers']}>
                    {(approvers, approverOps) => (
                      <Flex vertical gap={8}>
                        {approvers.map((approver) => (
                          <ApproverRow
                            key={approver.key}
                            name={approver.name}
                            stageName={stage.name}
                            form={form}
                            people={people}
                            roles={roles}
                            onRemove={
                              approvers.length > 1
                                ? () => {
                                    approverOps.remove(approver.name);
                                  }
                                : undefined
                            }
                          />
                        ))}
                        <Button
                          size="small"
                          onClick={() => {
                            approverOps.add({ kind: 'person', id: null });
                          }}
                          data-testid="approval-limit-add-approver"
                        >
                          {t('purchase_order.limits.add_approver')}
                        </Button>
                      </Flex>
                    )}
                  </Form.List>
                </Card>
              ))}
              <Button
                onClick={() => {
                  stageOps.add({ rule: 'any', approvers: [{ kind: 'person', id: null }] });
                }}
                data-testid="approval-limit-add-stage"
              >
                {t('purchase_order.limits.add_stage')}
              </Button>
            </Flex>
          )}
        </Form.List>
      </Form>
    </Modal>
  );
}

function ApproverRow({
  name,
  stageName,
  form,
  people,
  roles,
  onRemove,
}: {
  name: number;
  stageName: number;
  form: ReturnType<typeof Form.useForm<Draft>>[0];
  people: Record<string, string>;
  roles: { value: string; label: string }[];
  onRemove: (() => void) | undefined;
}) {
  const t = useLabel();
  const path = ['stages', stageName, 'approvers', name] as const;
  const kind = (Form.useWatch([...path, 'kind'], form) as Kind | undefined) ?? 'person';
  const id = Form.useWatch([...path, 'id'], form) as string | null | undefined;
  const set = (value: string | null) => {
    form.setFieldValue([...path, 'id'], value);
  };
  return (
    <Flex gap={8} wrap align="start" data-testid="approval-limit-approver">
      <Form.Item name={[name, 'kind']} style={{ flex: '0 1 140px', marginBottom: 0 }}>
        <Select
          aria-label={t('purchase_order.limits.approver_kind')}
          options={KINDS.map((k) => ({ value: k, label: t(`po_approver_kind.${k}`) }))}
          onChange={() => {
            set(null);
          }}
        />
      </Form.Item>
      <Form.Item
        name={[name, 'id']}
        rules={[{ required: true, message: t('purchase_order.limits.pick_approver') }]}
        style={{ flex: '1 1 260px', marginBottom: 0 }}
      >
        <div>
          {kind === 'person' && (
            <UserPicker
              value={id ?? null}
              onChange={set}
              current={
                id != null && people[id] !== undefined
                  ? { id, name: people[id] ?? '', email: null }
                  : null
              }
              testId="approval-limit-person"
              ariaLabel={t('po_approver_kind.person')}
            />
          )}
          {kind === 'group' && (
            <GroupPicker
              value={id ?? null}
              onChange={set}
              testId="approval-limit-group"
              ariaLabel={t('po_approver_kind.group')}
            />
          )}
          {kind === 'role' && (
            <Select
              value={id ?? undefined}
              onChange={(next: string) => {
                set(next);
              }}
              options={roles}
              showSearch
              optionFilterProp="label"
              aria-label={t('po_approver_kind.role')}
              style={{ width: '100%' }}
              data-testid="approval-limit-role"
            />
          )}
        </div>
      </Form.Item>
      {onRemove !== undefined && (
        <Button size="small" onClick={onRemove}>
          {t('purchase_order.limits.remove_approver')}
        </Button>
      )}
    </Flex>
  );
}
