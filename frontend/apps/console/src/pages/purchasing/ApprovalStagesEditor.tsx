import { Button, Card, Flex, Form, Select, type FormInstance } from 'antd';

import { useLabel } from '@supportx/ui';

import { GroupPicker, UserPicker } from '../incidents/pickers';
import { NEW_STAGE, type ApproverKind, type StageDraft, type StageRule } from './approvalStages';

// The approval stages editor shared by purchase order approval limits (WP-065 B2) and disposal
// approval (B9): stages of people, groups or roles, each with how it decides. It edits the
// `stages` field of the antd form it sits in, each stage `{ rule, approvers: [{ kind, id }] }`.

const RULES: StageRule[] = ['any', 'all', 'majority'];
const KINDS: ApproverKind[] = ['person', 'group', 'role'];

/**
 * The `stages` list of the surrounding form. `max`: the most stages it may have (no "Add stage"
 * beyond). `people`: display names of people already chosen, so a saved stage never shows an ID.
 * Test IDs start with `testIdPrefix` (`approval-limit` keeps the limits page's IDs).
 */
export function ApprovalStagesEditor<V extends { stages: StageDraft[] }>({
  form,
  people,
  roles,
  max,
  testIdPrefix = 'approval-limit',
}: {
  // The surrounding form's own values (limits, disposal approval); only `stages` is touched.
  form: FormInstance<V>;
  people: Record<string, string>;
  roles: { value: string; label: string }[];
  max?: number;
  testIdPrefix?: string;
}) {
  const t = useLabel();
  const id = (suffix: string) => `${testIdPrefix}-${suffix}`;
  return (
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
                    data-testid={id('remove-stage')}
                  >
                    {t('purchase_order.limits.remove_stage')}
                  </Button>
                ) : null
              }
              data-testid={id('stage')}
            >
              <Form.Item name={[stage.name, 'rule']} label={t('purchase_order.limits.rule')}>
                <Select
                  options={RULES.map((r) => ({ value: r, label: t(`po_approval_rule.${r}`) }))}
                  data-testid={id('rule')}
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
                        testIdPrefix={testIdPrefix}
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
                      data-testid={id('add-approver')}
                    >
                      {t('purchase_order.limits.add_approver')}
                    </Button>
                  </Flex>
                )}
              </Form.List>
            </Card>
          ))}
          {(max === undefined || stages.length < max) && (
            <Button
              onClick={() => {
                stageOps.add(NEW_STAGE);
              }}
              data-testid={id('add-stage')}
            >
              {t('purchase_order.limits.add_stage')}
            </Button>
          )}
        </Flex>
      )}
    </Form.List>
  );
}

function ApproverRow<V extends { stages: StageDraft[] }>({
  name,
  stageName,
  form,
  people,
  roles,
  testIdPrefix,
  onRemove,
}: {
  name: number;
  stageName: number;
  form: FormInstance<V>;
  people: Record<string, string>;
  roles: { value: string; label: string }[];
  testIdPrefix: string;
  onRemove: (() => void) | undefined;
}) {
  const t = useLabel();
  const path = ['stages', stageName, 'approvers', name] as const;
  const kind = (Form.useWatch([...path, 'kind'], form) as ApproverKind | undefined) ?? 'person';
  const id = Form.useWatch([...path, 'id'], form) as string | null | undefined;
  const set = (value: string | null) => {
    // The generic form's name paths can't be checked against V; this one is `stages` (above).
    (form as FormInstance).setFieldValue([...path, 'id'], value);
  };
  return (
    <Flex gap={8} wrap align="start" data-testid={`${testIdPrefix}-approver`}>
      <Form.Item name={[name, 'kind']} style={{ flex: '0 1 140px', marginBottom: 0 }}>
        <Select
          aria-label={t('purchase_order.limits.approver_kind')}
          options={KINDS.map((k) => ({ value: k, label: t(`po_approver_kind.${k}`) }))}
          onChange={() => {
            set(null);
          }}
          data-testid={`${testIdPrefix}-approver-kind`}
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
              testId={`${testIdPrefix}-person`}
              ariaLabel={t('po_approver_kind.person')}
            />
          )}
          {kind === 'group' && (
            <GroupPicker
              value={id ?? null}
              onChange={set}
              testId={`${testIdPrefix}-group`}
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
              data-testid={`${testIdPrefix}-role`}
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
