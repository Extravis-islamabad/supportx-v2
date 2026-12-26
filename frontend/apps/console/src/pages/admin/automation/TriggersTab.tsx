import { ArrowDownOutlined, ArrowUpOutlined, PlusOutlined } from '@ant-design/icons';
import {
  Alert,
  App,
  Button,
  Checkbox,
  Flex,
  Form,
  Input,
  Popconfirm,
  Select,
  Space,
  Switch,
  Table,
  Typography,
} from 'antd';
import { useState } from 'react';

import {
  ApiError,
  useAutomationChange,
  useRuleFields,
  useTriggerEvents,
  useTriggers,
  type TriggerActionIO,
  type TriggerOut,
} from '@supportx/api-client';
import { useListFormat } from '@supportx/labels';
import {
  ConflictDialog,
  Drawer,
  FormProblem,
  lengthLimit,
  markHandled,
  reportError,
  type Tone,
  ToneTag,
  useFormProblem,
  useLabel,
} from '@supportx/ui';

import { AfterActions } from './AfterActions';
import { ConditionBuilder } from './fields';
import { emptyAction, fromTree, toTree, triggerOp, type Conditions } from './rules';
import { conditionAt, isAt, missingProblems, useEditorProblems, whereOf } from './problems';
import { ProblemList } from './ProblemList';
import { useAutomationAccess } from './automationTypes';
import { ConfigHistoryDrawer } from '../ConfigHistoryDrawer';
import { TableRegion } from '../../../TableRegion';
import { stateHelp } from './stateHelp';

type TriggerEvent = TriggerOut['events'][number];
// The order the editor lists events in (lane A's nit): the life of a record, not the alphabet.
const EVENT_ORDER: readonly TriggerEvent[] = [
  'created',
  'updated',
  'status_changed',
  'stage_entered',
  'assigned',
  'note_added',
  'requester_replied',
  'relationship_added',
  'relationship_removed',
  'downtime_started',
];
const inOrder = (events: readonly TriggerEvent[]) =>
  [...events].sort((a, b) => EVENT_ORDER.indexOf(a) - EVENT_ORDER.indexOf(b));
// The actions this editor can edit; which of them a type offers comes from the server
// (`offered_actions`, WP-047a S4; lane C's #627 review), which refuses any other on save.
const EDITABLE: readonly TriggerActionIO['kind'][] = ['set', 'note', 'start_approval'];
const DEFAULT_KINDS = ['set', 'note'] as const;

const STATE_TONE: Record<TriggerOut['state'], Tone> = {
  enabled: 'success',
  draft: 'default',
  disabled: 'warning',
};

/**
 * Admin › Incidents › Triggers (WP-029 part 2; REQ-RUL-009, 010, 028): they run after a change
 * is saved, from its event, in this order. Each action's outcome shows on the record; a loop
 * stops at a clear limit and says which triggers took part.
 */
export function TriggersTab({
  recordType = 'incident',
  actionKinds,
}: {
  /** The record type whose triggers these are (WP-053 S5d: also `cmdb_ci`). */
  recordType?: string;
  /** The action kinds it offers (a CI has no notes); every kind by default. */
  actionKinds?: readonly ('set' | 'note')[];
} = {}) {
  const t = useLabel();
  const listFormat = useListFormat();
  const editable = useAutomationAccess().canEdit(recordType);
  const triggers = useTriggers(recordType);
  // Undefined while it loads: nothing is tagged until the offer is known (lane A).
  const offer = useTriggerEvents(recordType).data?.offered;
  const { orderTriggers, deleteTrigger } = useAutomationChange();
  const [editing, setEditing] = useState<TriggerOut | 'new'>();
  const list = triggers.data ?? [];
  const move = (index: number, by: number) => {
    const ids = list.map((r) => r.id);
    const [moved] = ids.splice(index, 1);
    if (moved === undefined) return;
    ids.splice(index + by, 0, moved);
    orderTriggers.mutate({ record_type: recordType, ids }, { onError: reportError });
  };
  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <Flex justify="space-between" align="baseline" wrap gap={8}>
        <Typography.Paragraph type="secondary" style={{ margin: 0, maxWidth: 720 }}>
          {t('automation.triggers.explain')}
        </Typography.Paragraph>
        {editable && (
          <Button
            type="primary"
            icon={<PlusOutlined />}
            onClick={() => {
              setEditing('new');
            }}
            data-testid="trigger-add"
          >
            {t('automation.triggers.add')}
          </Button>
        )}
      </Flex>
      <TableRegion label={t('settings.section.triggers')}>
        <Table<TriggerOut>
          // Its own width, scrolled sideways on a phone, never names squeezed to a word a line (QA P4-10).
          scroll={{ x: 'max-content' }}
          rowKey="id"
          loading={triggers.isPending}
          dataSource={list}
          pagination={false}
          data-testid="triggers-table"
          locale={{
            emptyText: (
              <Typography.Text type="secondary">{t('automation.triggers.none')}</Typography.Text>
            ),
          }}
          onRow={(trigger) => ({
            onClick: () => {
              if (editable) setEditing(trigger);
            },
            style: editable ? { cursor: 'pointer' } : undefined,
            'data-testid': `trigger-row-${trigger.name}`,
          })}
          columns={[
            {
              key: 'order',
              title: t('automation.col.order'),
              width: 120,
              render: (_, trigger, index) => (
                <Flex gap={4} align="center">
                  <span>{index + 1}</span>
                  {editable && (
                    <>
                      <Button
                        size="small"
                        icon={<ArrowUpOutlined />}
                        aria-label={t('automation.move_up', { name: trigger.name })}
                        disabled={index === 0 || orderTriggers.isPending}
                        onClick={(event) => {
                          event.stopPropagation();
                          move(index, -1);
                        }}
                      />
                      <Button
                        size="small"
                        icon={<ArrowDownOutlined />}
                        aria-label={t('automation.move_down', { name: trigger.name })}
                        disabled={index === list.length - 1 || orderTriggers.isPending}
                        onClick={(event) => {
                          event.stopPropagation();
                          move(index, 1);
                        }}
                      />
                    </>
                  )}
                </Flex>
              ),
            },
            {
              key: 'name',
              title: t('automation.col.name'),
              render: (_, trigger) => <bdi>{trigger.name}</bdi>,
            },
            {
              key: 'events',
              title: t('automation.col.events'),
              render: (_, trigger) => (
                <Space size={4} wrap>
                  {listFormat(trigger.events.map((e) => t(`trigger_event.${e}`)))}
                  {offer !== undefined && trigger.events.some((e) => !offer.includes(e)) && (
                    // A stored trigger on an event its type no longer offers never runs (L3).
                    <ToneTag tone="warning" testId={`trigger-unoffered-${trigger.name}`}>
                      {t('automation.triggers.event_not_offered')}
                    </ToneTag>
                  )}
                </Space>
              ),
            },
            {
              key: 'state',
              title: t('automation.col.state'),
              render: (_, trigger) => (
                <ToneTag tone={STATE_TONE[trigger.state]}>
                  {t(`rule_state.${trigger.state}`)}
                </ToneTag>
              ),
            },
            ...(editable
              ? [
                  {
                    key: 'actions',
                    title: <span className="sr-only">{t('automation.col.actions')}</span>,
                    render: (_: unknown, trigger: TriggerOut) => (
                      <Popconfirm
                        title={t('automation.remove.confirm', { name: trigger.name })}
                        okText={t('automation.remove')}
                        cancelText={t('actions.cancel')}
                        onConfirm={() => {
                          deleteTrigger.mutate(
                            { id: trigger.id, version: trigger.version },
                            { onError: reportError },
                          );
                        }}
                        onPopupClick={(event) => {
                          event.stopPropagation();
                        }}
                      >
                        <Button
                          danger
                          size="small"
                          onClick={(event) => {
                            event.stopPropagation();
                          }}
                          data-testid={`trigger-remove-${trigger.name}`}
                        >
                          {t('automation.remove')}
                        </Button>
                      </Popconfirm>
                    ),
                  },
                ]
              : []),
          ]}
        />
      </TableRegion>
      <TriggerEditor
        recordType={recordType}
        actionKinds={actionKinds}
        trigger={editing === 'new' ? undefined : editing}
        open={editing !== undefined}
        latest={
          editing === 'new' || editing === undefined
            ? undefined
            : list.find((r) => r.id === editing.id)
        }
        onClose={() => {
          setEditing(undefined);
        }}
      />
    </Space>
  );
}

interface Draft {
  name: string;
  description: string;
  events: TriggerOut['events'];
  conditions: Conditions;
  actions: TriggerActionIO[];
  fire_on_own_change: boolean;
  state: TriggerOut['state'];
}

function draftOf(trigger: TriggerOut | undefined): Draft {
  if (trigger === undefined) {
    return {
      name: '',
      description: '',
      events: ['updated'],
      conditions: { join: 'and', rows: [] },
      actions: [emptyAction()],
      fire_on_own_change: false,
      state: 'draft',
    };
  }
  return {
    name: trigger.name,
    description: trigger.description ?? '',
    events: trigger.events,
    conditions: fromTree(trigger.conditions),
    actions: trigger.actions,
    fire_on_own_change: trigger.fire_on_own_change,
    state: trigger.state,
  };
}

/** Add or change a trigger. Keeps the version it opened: a save elsewhere shows the conflict. */
function TriggerEditor({
  recordType,
  actionKinds,
  trigger,
  latest,
  open,
  onClose,
}: {
  recordType: string;
  actionKinds: readonly ('set' | 'note')[] | undefined;
  trigger: TriggerOut | undefined;
  latest: TriggerOut | undefined;
  open: boolean;
  onClose: () => void;
}) {
  const t = useLabel();
  const [historyOf, setHistoryOf] = useState<string | null>(null);
  const { message } = App.useApp();
  const fields = useRuleFields(recordType, open);
  const events = useTriggerEvents(recordType, open).data;
  const offer = events?.offered;
  const offered = inOrder(offer ?? []);
  const { createTrigger, updateTrigger } = useAutomationChange();
  const [draft, setDraft] = useState<Draft>(() => draftOf(trigger));
  const [opened, setOpened] = useState<string | undefined>(trigger?.id);
  const [version, setVersion] = useState(trigger?.version);
  const issues = useEditorProblems();
  const { problems } = issues;
  // A refusal with no problem list (a rule, a limit) is shown here (QA WP-029 BUG-02).
  const problem = useFormProblem();
  const [conflict, setConflict] = useState<unknown>();
  if (open && opened !== (trigger?.id ?? 'new')) {
    setOpened(trigger?.id ?? 'new');
    setDraft(draftOf(trigger));
    setVersion(trigger?.version);
    issues.clear();
    problem.clear();
  }
  const stale = latest !== undefined && version !== undefined && latest.version !== version;
  const edit = (next: Partial<Draft>) => {
    setDraft({ ...draft, ...next });
    issues.clear();
  };
  const failed = (error: unknown) => {
    if (error instanceof ApiError && error.isConflict) {
      setConflict(error);
      return;
    }
    // Each problem at its field, named and marked (QA WP-029 BUG-03).
    if (issues.take(error)) markHandled(error);
    else problem.show(error);
  };
  const save = (at = version) => {
    problem.clear();
    if (issues.check(missingProblems(t, { name: draft.name, actions: draft.actions }))) return;
    const done = () => {
      void message.success(t('common.saved'));
      onClose();
    };
    const body = {
      name: draft.name,
      description: draft.description.trim() === '' ? null : draft.description,
      events: draft.events,
      conditions: toTree(draft.conditions),
      actions: draft.actions,
      fire_on_own_change: draft.fire_on_own_change,
      state: draft.state,
    };
    if (trigger === undefined) {
      createTrigger.mutate(
        { ...body, record_type: recordType },
        { onSuccess: done, onError: failed },
      );
    } else {
      updateTrigger.mutate(
        { id: trigger.id, version: at ?? trigger.version, body },
        { onSuccess: done, onError: failed },
      );
    }
  };
  const all = fields.data ?? [];
  // The server's offer for this type (asking for an approval only where its approvals can be
  // decided); until it loads, the caller's kinds or the defaults.
  const kinds: readonly TriggerActionIO['kind'][] =
    events === undefined
      ? (actionKinds ?? DEFAULT_KINDS)
      : EDITABLE.filter((k) => events.offered_actions.includes(k));
  return (
    <Drawer
      open={open}
      onClose={onClose}
      width={720}
      destroyOnHidden
      title={trigger === undefined ? t('automation.triggers.add') : t('automation.triggers.edit')}
      data-testid="trigger-editor"
      extra={
        trigger !== undefined && (
          <Button
            onClick={() => {
              setHistoryOf(trigger.id);
            }}
            data-testid="trigger-editor-history"
          >
            {t('config_history.open')}
          </Button>
        )
      }
    >
      <Space direction="vertical" size="large" style={{ width: '100%' }}>
        {stale && <Alert type="warning" showIcon message={t('organization.changed_elsewhere')} />}
        <FormProblem problem={problem} />
        <ProblemList problems={problems} testId="trigger-problems" />
        <Form layout="vertical">
          <Form.Item
            label={t('automation.field_name')}
            validateStatus={issues.status('name')}
            htmlFor="trigger-name"
            required
          >
            <Input
              id="trigger-name"
              value={draft.name}
              onChange={(event) => {
                edit({ name: event.target.value });
              }}
              count={lengthLimit(200)}
              data-testid="trigger-name"
            />
          </Form.Item>
          <Form.Item
            label={t('automation.field_description')}
            validateStatus={issues.status('description')}
            htmlFor="trigger-description"
          >
            <Input.TextArea
              id="trigger-description"
              rows={2}
              value={draft.description}
              onChange={(event) => {
                edit({ description: event.target.value });
              }}
              count={lengthLimit(2000)}
            />
          </Form.Item>
          <Form.Item
            label={t('automation.field_events')}
            validateStatus={issues.status('events')}
            required
          >
            <Checkbox.Group
              value={draft.events}
              onChange={(next) => {
                edit({ events: next });
              }}
              options={[
                ...offered.map((e) => ({ value: e, label: t(`trigger_event.${e}`) })),
                // A saved event the type no longer offers stays visible, marked, so a save never
                // drops it without the admin seeing it (lane C's L5).
                ...(offer === undefined ? [] : draft.events)
                  .filter((e: TriggerEvent) => !offered.includes(e))
                  .map((e) => ({
                    value: e,
                    label: `${t(`trigger_event.${e}`)} (${t('automation.triggers.event_not_offered')})`,
                  })),
              ]}
              data-testid="trigger-events"
            />
          </Form.Item>
          <Form.Item
            label={t('automation.field_conditions')}
            validateStatus={issues.status('conditions')}
            extra={t('automation.triggers.conditions_help')}
          >
            <ConditionBuilder
              invalid={(index) => conditionAt(problems, index)}
              fields={all}
              value={draft.conditions}
              onChange={(conditions) => {
                edit({ conditions });
              }}
              allowOp={triggerOp}
              recordType={recordType}
            />
          </Form.Item>
          <Form.Item
            label={t('automation.field_actions')}
            validateStatus={issues.status('actions')}
            required
          >
            <AfterActions
              invalid={(index) => isAt(problems, `actions.${String(index)}`)}
              fields={all}
              actions={draft.actions}
              onChange={(actions) => {
                edit({ actions });
              }}
              testId="trigger-action"
              kinds={kinds}
              recordType={recordType}
            />
          </Form.Item>
          <Flex gap={32} wrap>
            <Form.Item
              label={t('automation.triggers.own_change')}
              extra={t('automation.triggers.own_change.help')}
            >
              <Switch
                checked={draft.fire_on_own_change}
                onChange={(fire_on_own_change) => {
                  edit({ fire_on_own_change });
                }}
                aria-label={t('automation.triggers.own_change')}
                data-testid="trigger-own-change"
              />
            </Form.Item>
            <Form.Item
              label={t('automation.field_state')}
              validateStatus={issues.status('state')}
              extra={t(stateHelp(draft.state))}
            >
              <Select
                value={draft.state}
                onChange={(state: TriggerOut['state']) => {
                  edit({ state });
                }}
                options={(['draft', 'enabled', 'disabled'] as const).map((s) => ({
                  value: s,
                  label: t(`rule_state.${s}`),
                }))}
                style={{ minWidth: 160 }}
                aria-label={t('automation.field_state')}
                data-testid="trigger-state"
              />
            </Form.Item>
          </Flex>
        </Form>
        <Button
          type="primary"
          onClick={() => {
            save();
          }}
          loading={createTrigger.isPending || updateTrigger.isPending}
          data-testid="trigger-save"
        >
          {t('actions.save')}
        </Button>
      </Space>
      <ConflictDialog
        open={conflict !== undefined}
        error={conflict}
        fieldLabel={(field) => whereOf(t, field)}
        opened={trigger}
        latest={latest}
        onReload={() => {
          setConflict(undefined);
          onClose();
        }}
        onKeepMine={() => {
          setConflict(undefined);
          if (latest === undefined) return;
          setVersion(latest.version);
          save(latest.version);
        }}
      />
      <ConfigHistoryDrawer
        kind="trigger"
        recordType={recordType}
        id={historyOf}
        title={trigger?.name ?? ''}
        currentVersion={latest?.version ?? trigger?.version ?? 0}
        onClose={() => {
          setHistoryOf(null);
        }}
      />
    </Drawer>
  );
}
