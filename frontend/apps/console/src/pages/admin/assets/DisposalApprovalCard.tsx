import { Alert, App, Card, Flex, Form, Select, Switch, TreeSelect, Typography } from 'antd';
import { useEffect, useMemo, useState } from 'react';

import {
  ApiError,
  useAssetDisposalApproval,
  useAssetDisposalApprovalChange,
  useAssetProductTypes,
  useRoles,
  type AssetDisposalApproval,
  type AssetDisposalApprovalInput,
  type AssetDisposalApprovalMode,
} from '@supportx/api-client';
import { reportError, useAppearance, useLabel, WriteButton } from '@supportx/ui';

import { ApprovalStagesEditor } from '../../purchasing/ApprovalStagesEditor';
import { NEW_STAGE, type StageDraft } from '../../purchasing/approvalStages';
import { roleName } from '../roleName';
import { nameOf } from './shared';
import { typeTree, type TypeNode } from './tree';

// Disposal approval (WP-065 B9; D-232), in the asset settings (config.assets): off by default;
// on for all assets or for chosen product types (each with every type under it), the approvers
// in up to five stages, and the asset's cost-centre financial owner as an optional first stage.
// Saved with If-Match on the asset settings' version; requests already waiting keep their
// stages. Live: another admin's save (`assets.catalogue_changed`) refetches it, and an untouched
// form shows it at once.

const MODES: AssetDisposalApprovalMode[] = ['off', 'all', 'product_types'];
const STAGES_MAX = 5;

interface Draft {
  mode: AssetDisposalApprovalMode;
  product_type_ids: string[];
  owner_first: boolean;
  stages: StageDraft[];
}

function draftOf(saved: AssetDisposalApproval): Draft {
  const stages = saved.stages.map((s) => ({
    rule: s.rule as StageDraft['rule'],
    approvers: [
      ...s.people.map((id) => ({ kind: 'person' as const, id })),
      ...s.groups.map((id) => ({ kind: 'group' as const, id })),
      ...s.roles.map((id) => ({ kind: 'role' as const, id })),
    ],
  }));
  return {
    mode: saved.mode,
    product_type_ids: saved.product_type_ids,
    owner_first: saved.owner_first,
    stages: stages.length > 0 ? stages : [NEW_STAGE],
  };
}

/** Only what the mode uses is sent: turning it off keeps the stages for next time. */
function bodyOf(draft: Draft): AssetDisposalApprovalInput {
  if (draft.mode === 'off') return { mode: 'off' };
  const ids = (stage: StageDraft, kind: 'person' | 'group' | 'role') =>
    stage.approvers.flatMap((a) => (a.kind === kind && a.id !== null ? [a.id] : []));
  return {
    mode: draft.mode,
    owner_first: draft.owner_first,
    stages: draft.stages.map((s) => ({
      rule: s.rule,
      people: ids(s, 'person'),
      groups: ids(s, 'group'),
      roles: ids(s, 'role'),
    })),
    ...(draft.mode === 'product_types' ? { product_type_ids: draft.product_type_ids } : {}),
  };
}

export function DisposalApprovalCard() {
  const t = useLabel();
  const { locale } = useAppearance();
  const { message } = App.useApp();
  const saved = useAssetDisposalApproval();
  const types = useAssetProductTypes();
  const roles = useRoles();
  const change = useAssetDisposalApprovalChange();
  const [form] = Form.useForm<Draft>();
  // The version the admin started editing from; undefined while the form is untouched.
  const [base, setBase] = useState<number>();
  const [problems, setProblems] = useState<string[]>([]);
  const mode = (Form.useWatch('mode', form) as AssetDisposalApprovalMode | undefined) ?? 'off';
  const tree = useMemo(() => typeTree(types.data ?? []), [types.data]);
  // An untouched form follows every save, this admin's or another's (live, §8). A refetch with
  // nothing new keeps the same object (TanStack's structural sharing), so it resets nothing.
  useEffect(() => {
    if (saved.data !== undefined && base === undefined) form.setFieldsValue(draftOf(saved.data));
  }, [saved.data, base, form]);
  if (saved.data === undefined) return null;
  const current = saved.data;
  const choices = (nodes: TypeNode[]): object[] =>
    nodes.map((node) => ({
      value: node.id,
      title: nameOf(node.names, locale),
      children: choices(node.children ?? []),
    }));
  const roleOptions = (roles.data ?? []).map((r) => ({ value: r.id, label: roleName(r, t) }));

  const save = (draft: Draft) => {
    setProblems([]);
    change.mutate(
      { version: base ?? current.version, body: bodyOf(draft) },
      {
        onSuccess: () => {
          setBase(undefined);
          void message.success(t('settings.saved'));
        },
        onError: (error) => {
          if (error instanceof ApiError && error.isConflict) {
            // Another admin saved first: the form shows their values, never writes over them.
            setBase(undefined);
            reportError(error);
            return;
          }
          if (error instanceof ApiError && error.fieldErrors.length > 0) {
            const shown: string[] = [];
            for (const f of error.fieldErrors) {
              const field = f.field.replace(/^body\./, '');
              const text = t(f.message_key, f.params ?? {});
              const stage = /^stages\.(\d+)/.exec(field);
              if (field === 'product_type_ids') {
                form.setFields([{ name: 'product_type_ids', errors: [text] }]);
              } else if (stage !== null) {
                shown.push(
                  t('assets.disposal_approval.stage_problem', {
                    number: Number(stage[1]) + 1,
                    problem: text,
                  }),
                );
              } else {
                shown.push(text);
              }
            }
            setProblems(shown);
            return;
          }
          if (error instanceof ApiError && error.isRefusal) {
            setProblems([t(error.messageKey, error.params)]);
            return;
          }
          reportError(error);
        },
      },
    );
  };

  return (
    <Card title={t('assets.disposal_approval.title')} data-testid="asset-disposal-approval">
      <Flex vertical gap={16} style={{ maxWidth: 720 }}>
        <Typography.Paragraph type="secondary" style={{ margin: 0 }}>
          {t('assets.disposal_approval.help')}
        </Typography.Paragraph>
        {base !== undefined && base !== current.version && (
          <Alert
            type="warning"
            showIcon
            message={t('assets.disposal_approval.changed_elsewhere')}
            data-testid="asset-disposal-approval-changed"
          />
        )}
        {problems.length > 0 && (
          <Alert
            type="warning"
            showIcon
            role="alert"
            message={
              <Flex vertical gap={2}>
                {problems.map((p) => (
                  <span key={p}>{p}</span>
                ))}
              </Flex>
            }
            data-testid="asset-disposal-approval-problems"
          />
        )}
        <Form<Draft>
          form={form}
          layout="vertical"
          initialValues={draftOf(current)}
          onValuesChange={() => {
            if (base === undefined) setBase(current.version);
          }}
          onFinish={save}
        >
          <Form.Item name="mode" label={t('assets.disposal_approval.mode')}>
            <Select
              options={MODES.map((m) => ({
                value: m,
                label: t(`asset_disposal_approval_mode.${m}`),
              }))}
              data-testid="asset-disposal-approval-mode"
            />
          </Form.Item>
          {mode === 'product_types' && (
            <Form.Item
              name="product_type_ids"
              label={t('assets.disposal_approval.types')}
              extra={t('assets.disposal_approval.types_help')}
            >
              <TreeSelect
                multiple
                treeData={choices(tree)}
                treeDefaultExpandAll
                showSearch
                treeNodeFilterProp="title"
                data-testid="asset-disposal-approval-types"
              />
            </Form.Item>
          )}
          {mode !== 'off' && (
            <>
              <Form.Item
                name="owner_first"
                label={t('assets.disposal_approval.owner_first')}
                extra={t('assets.disposal_approval.owner_first_help')}
                valuePropName="checked"
              >
                <Switch data-testid="asset-disposal-approval-owner-first" />
              </Form.Item>
              <Typography.Text strong>{t('assets.disposal_approval.stages')}</Typography.Text>
              <Typography.Paragraph type="secondary">
                {t('assets.disposal_approval.stages_help', { max: STAGES_MAX })}
              </Typography.Paragraph>
              <ApprovalStagesEditor
                form={form}
                people={{}}
                roles={roleOptions}
                max={STAGES_MAX}
                testIdPrefix="asset-disposal-approval"
              />
            </>
          )}
        </Form>
        <Flex gap={8}>
          <WriteButton
            type="primary"
            onClick={() => {
              form.submit();
            }}
            loading={change.isPending}
            disabled={base === undefined}
            data-testid="asset-disposal-approval-save"
          >
            {t('actions.save')}
          </WriteButton>
        </Flex>
      </Flex>
    </Card>
  );
}
