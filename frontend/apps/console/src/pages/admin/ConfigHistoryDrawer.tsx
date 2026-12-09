import { Alert, App, Button, Empty, Flex, List, Modal, Table, Tag, Typography } from 'antd';
import { useMemo, useState, type ReactNode } from 'react';

import {
  useConfigHistory,
  useConfigVersion,
  useRestoreConfigVersion,
  useRuleFields,
  useUser,
  type ConfigKind,
  type ConfigVersion,
  type RuleFieldOut,
} from '@supportx/api-client';
import { useListFormat } from '@supportx/labels';
import { Drawer, FormProblem, useDateTime, useFormProblem, useLabel } from '@supportx/ui';

import { ValueText } from './automation/fields';
import { NO_VALUE, fromTree, useFieldName } from './automation/rules';

// REQ-RUL-026: a configuration object's versions (who, when, how, what changed), one version
// against today's in words, and a restore that first lists exactly what will change and then
// sends the version read (If-Match). Live: the history sits under its kind's realtime refresh.

type Kinds = ReadonlyMap<string, RuleFieldOut['kind']>;

function PersonName({ id }: { id: string }) {
  const t = useLabel();
  const person = useUser(id, { silent: true });
  const name = person.data?.display_name;
  return name === undefined ? (
    <Typography.Text type="secondary">{t('config_history.someone')}</Typography.Text>
  ) : (
    <bdi dir="auto">{name}</bdi>
  );
}

function isRedacted(value: unknown): boolean {
  return (
    typeof value === 'object' &&
    value !== null &&
    (value as { redacted?: unknown }).redacted === true
  );
}

/** A condition tree as the editor reads it: one row per condition, values in words. */
function ConditionText({ value, kinds }: { value: unknown; kinds: Kinds }): ReactNode {
  const t = useLabel();
  const fieldName = useFieldName();
  if (value === null || value === undefined) return t('config_history.every_record');
  const { join, rows } = fromTree(value as Record<string, unknown>);
  return (
    <Flex vertical gap={2}>
      {rows.length > 1 && (
        <Typography.Text type="secondary">{t(`config_history.match.${join}`)}</Typography.Text>
      )}
      {rows.map((row, index) => (
        <span key={`${row.field}-${String(index)}`}>
          {fieldName(row.field)} {t(`rule_op.${row.op}`)}
          {!NO_VALUE.has(row.op) && (
            <>
              {' '}
              <ValueText name={row.field} value={row.value} kind={kinds.get(row.field)} />
            </>
          )}
        </span>
      ))}
    </Flex>
  );
}

const REFERENCES = new Set(['group_id', 'site_id', 'site_ids', 'group_ids', 'user_ids']);

/** One part's value in words: never a raw code, an internal ID or JSON (P9). */
function PartValue({
  kind,
  field,
  value,
  kinds,
}: {
  kind: ConfigKind;
  field: string;
  value: unknown;
  kinds: Kinds;
}): ReactNode {
  const t = useLabel();
  const list = useListFormat();
  if (isRedacted(value)) return t('config_history.redacted');
  if (field === 'conditions' && kind !== 'notification_rule' && kind !== 'sla_policy') {
    return <ConditionText value={value} kinds={kinds} />;
  }
  if (REFERENCES.has(field)) return <ValueText name={field} value={value} />;
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'boolean') return t(value ? 'history.yes' : 'history.no');
  if (field === 'state' && typeof value === 'string') return t(`rule_state.${value}`);
  if (field === 'events' && Array.isArray(value)) {
    const family = kind === 'trigger' ? 'trigger_event' : 'rule_event';
    return list(value.map((e) => t(`${family}.${String(e)}`)));
  }
  if (field === 'channels' && Array.isArray(value)) {
    return list(value.map((c) => t(`notification_channel.${String(c)}`)));
  }
  if (field === 'recipients' && Array.isArray(value)) {
    return list(value.map((r) => t(`notification_recipient.${String(r)}`)));
  }
  if (typeof value === 'number') return String(value);
  // Free text people typed (a name, a description); codes never reach here.
  if (typeof value === 'string' && (field === 'name' || field === 'description')) {
    return <bdi dir="auto">{value}</bdi>;
  }
  if (Array.isArray(value)) return t('config_history.items', { count: value.length });
  return t('config_history.set');
}

export function ConfigHistoryDrawer({
  kind,
  id,
  title,
  currentVersion,
  recordType,
  onClose,
}: {
  kind: ConfigKind;
  /** A rule's record type: its fields' kinds, so condition values read in words. */
  recordType?: string;
  /** The object's ID (an event code for a notification rule); null: closed. */
  id: string | null;
  title: string;
  /** The version the screen shows now (If-Match for a restore; 0 for a shipped default). */
  currentVersion: number;
  onClose: () => void;
}) {
  const t = useLabel();
  const { message } = App.useApp();
  const { format } = useDateTime();
  const fields = useRuleFields(recordType ?? '', recordType !== undefined && id !== null);
  const kinds: Kinds = useMemo(
    () => new Map((fields.data ?? []).map((f) => [f.name, f.kind])),
    [fields.data],
  );
  const list = useListFormat();
  const history = useConfigHistory(kind, id);
  const [chosen, setChosen] = useState<number | null>(null);
  const [confirming, setConfirming] = useState(false);
  const shown = useConfigVersion(kind, id, chosen);
  const restore = useRestoreConfigVersion(kind);
  const problem = useFormProblem();
  const label = (field: string) => t(`config_field.${field}`);
  const part = (field: string, value: unknown) => (
    <PartValue kind={kind} field={field} value={value} kinds={kinds} />
  );
  const close = () => {
    setChosen(null);
    setConfirming(false);
    problem.clear();
    onClose();
  };
  const differences = shown.data?.differences ?? [];
  const restorable =
    chosen !== null &&
    differences.length > 0 &&
    !differences.some((d) => isRedacted(d.version_value));
  const how = (v: ConfigVersion) =>
    v.kind === 'restored' && v.restored_from !== null && v.restored_from !== undefined
      ? t('config_history.kind.restored_from', { version: v.restored_from })
      : t(`config_history.kind.${v.kind}`);
  const send = () => {
    if (chosen === null || id === null) return;
    problem.clear();
    restore.mutate(
      { id, version: chosen, current: currentVersion },
      {
        onSuccess: () => {
          void message.success(t('config_history.restored', { version: chosen }));
          setConfirming(false);
          setChosen(null);
        },
        onError: (error) => {
          setConfirming(false);
          problem.show(error);
        },
      },
    );
  };
  return (
    <Drawer
      open={id !== null}
      onClose={close}
      title={t('config_history.title', { name: title })}
      width={720}
      destroyOnHidden
      data-testid="config-history"
    >
      <Flex vertical gap={16}>
        <FormProblem problem={problem} />
        {history.data?.gap === true && (
          <Alert type="info" showIcon message={t('config_history.gap')} data-testid="config-gap" />
        )}
        {history.data?.truncated === true && (
          <Alert type="info" showIcon message={t('config_history.truncated')} />
        )}
        <List
          loading={history.isPending}
          locale={{ emptyText: <Empty description={t('config_history.none')} /> }}
          dataSource={history.data?.versions ?? []}
          renderItem={(v) => (
            <List.Item
              data-testid={`config-version-${String(v.version)}`}
              actions={
                v.version === currentVersion
                  ? [<Tag key="now">{t('config_history.current')}</Tag>]
                  : [
                      <Button
                        key="show"
                        type={chosen === v.version ? 'primary' : 'default'}
                        onClick={() => {
                          problem.clear();
                          setChosen(v.version);
                        }}
                        data-testid={`config-show-${String(v.version)}`}
                      >
                        {t('config_history.compare')}
                      </Button>,
                    ]
              }
            >
              <List.Item.Meta
                title={
                  <Flex gap={8} wrap>
                    <span>{t('config_history.version', { version: v.version })}</span>
                    <Typography.Text type="secondary">{how(v)}</Typography.Text>
                  </Flex>
                }
                description={
                  <Flex gap={8} wrap>
                    {v.at !== null && v.at !== undefined && <span>{format(v.at)}</span>}
                    {v.actor_id !== null && v.actor_id !== undefined ? (
                      <PersonName id={v.actor_id} />
                    ) : (
                      v.kind !== 'baseline' && <span>{t('config_history.system')}</span>
                    )}
                    {v.changed.length > 0 && (
                      <span>
                        {t('config_history.changed', {
                          fields: list(v.changed.map(label)),
                        })}
                      </span>
                    )}
                  </Flex>
                }
              />
            </List.Item>
          )}
        />
        {chosen !== null && (
          <Flex vertical gap={8} data-testid="config-differences">
            <Typography.Title level={5}>
              {t('config_history.against_today', { version: chosen })}
            </Typography.Title>
            <Table
              size="small"
              rowKey="field"
              loading={shown.isPending}
              pagination={false}
              dataSource={differences}
              locale={{ emptyText: t('config_history.same') }}
              columns={[
                {
                  title: t('config_history.column.part'),
                  dataIndex: 'field',
                  render: (field: string) => label(field),
                },
                {
                  title: t('config_history.column.then', { version: chosen }),
                  dataIndex: 'version_value',
                  render: (value: unknown, row) => part(row.field, value),
                },
                {
                  title: t('config_history.column.now'),
                  dataIndex: 'current_value',
                  render: (value: unknown, row) => part(row.field, value),
                },
              ]}
            />
            <Flex justify="end">
              <Button
                type="primary"
                disabled={!restorable}
                onClick={() => {
                  setConfirming(true);
                }}
                data-testid="config-restore"
              >
                {t('config_history.restore', { version: chosen })}
              </Button>
            </Flex>
          </Flex>
        )}
      </Flex>
      <Modal
        open={confirming}
        title={t('config_history.confirm_title', { version: chosen ?? 0 })}
        okText={t('config_history.confirm_ok')}
        okButtonProps={{ loading: restore.isPending, 'data-testid': 'config-restore-ok' }}
        onOk={send}
        onCancel={() => {
          setConfirming(false);
        }}
      >
        <Typography.Paragraph>{t('config_history.confirm_intro')}</Typography.Paragraph>
        <ul data-testid="config-restore-list">
          {differences.map((d) => (
            <li key={d.field} data-testid={`config-restore-line-${d.field}`}>
              <Typography.Text strong>{label(d.field)}</Typography.Text>
              <Flex gap={8} wrap align="baseline">
                <span>{t('config_history.from')}</span>
                {part(d.field, d.current_value)}
                <span>{t('config_history.to')}</span>
                {part(d.field, d.version_value)}
              </Flex>
            </li>
          ))}
        </ul>
      </Modal>
    </Drawer>
  );
}
