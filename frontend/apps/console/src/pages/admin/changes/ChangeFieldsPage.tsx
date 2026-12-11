import { Alert, Button, Checkbox, Flex, Select, Skeleton, Table, Typography } from 'antd';
import { useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router';

import {
  useChangeTemplates,
  useCustomFields,
  useStagedSettings,
  useUpdateChangeTemplate,
  type ChangeTemplate,
} from '@supportx/api-client';
import {
  FormProblem,
  SettingsPageHeader,
  Tabs,
  useAppearance,
  useFormProblem,
  useLabel,
} from '@supportx/ui';

import { fieldName } from '../../customFields/values';
import { templateName } from '../../changes/labels';
import { stageName } from '../../staged/labels';
import { CustomFieldsTab } from '../incidents/CustomFieldsTab';
import { SettingsBaseContext } from '../incidents/helpers';
import { PickListEditor } from '../incidents/PickListEditor';

// REQ-CHG-015: a change's own custom fields, and per template which fields each stage shows,
// requires before it is left, or makes read-only (in it, or from it on). The template designer
// stays incidents' for now (post-R1): this screen edits only a change template's stage rules.

// The change stages in order (backend work_items/domain/changes.py STAGES).
const STAGES = [
  'submission',
  'planning',
  'cab_review',
  'implementation',
  'acceptance_testing',
  'deployment',
  'review',
  'closure',
] as const;
// Plan sections a stage may require (REQ-CHG-013), as `plan.<section>`.
const PLAN_SECTIONS = ['impact', 'rollout', 'backout', 'test'] as const;
const FLAGS = ['shown', 'required', 'read_only', 'read_only_from'] as const;
type Flag = (typeof FLAGS)[number];
type Rule = Partial<Record<Flag, boolean>>;
type Rules = Record<string, Record<string, Rule>>;
const DEFAULTS: Record<Flag, boolean> = {
  shown: true,
  required: false,
  read_only: false,
  read_only_from: false,
};

function full(rules: Rules): Record<string, Record<string, Record<Flag, boolean>>> {
  return Object.fromEntries(
    Object.entries(rules).map(([stage, perField]) => [
      stage,
      Object.fromEntries(
        Object.entries(perField).map(([field, rule]) => [field, { ...DEFAULTS, ...rule }]),
      ),
    ]),
  );
}

export function ChangeFieldsPage() {
  const t = useLabel();
  const navigate = useNavigate();
  const { section } = useParams();
  const active = section === 'stages' || section === 'closure-codes' ? section : 'fields';
  return (
    <Flex vertical gap={16} data-testid="change-fields">
      <SettingsPageHeader
        title={t('nav.admin_change_fields')}
        description={t('setup.page.change-fields.description')}
        testId="admin-page-header"
      />
      <Tabs
        activeKey={active}
        onChange={(key) => {
          void navigate(`/admin/change-fields/${key}`);
        }}
        items={[
          {
            key: 'fields',
            label: t('change_fields.tab.fields'),
            children: <CustomFieldsTab entity="change" />,
          },
          {
            key: 'stages',
            label: t('change_fields.tab.stages'),
            children: <StageRulesTab />,
          },
          // A change's own closure codes (QA P5-16: it offered an incident's "Fixed").
          {
            key: 'closure-codes',
            label: t('pick_list.closure_code'),
            children: <ClosureCodesTab />,
          },
        ]}
      />
    </Flex>
  );
}

function StageRulesTab() {
  const t = useLabel();
  const { locale } = useAppearance();
  const templates = useChangeTemplates();
  const [chosen, setChosen] = useState<string>();
  const template = (templates.data ?? []).find((x) => x.id === chosen) ?? templates.data?.[0];
  return (
    <Flex vertical gap={12}>
      <Typography.Text type="secondary">{t('change_fields.stages.help')}</Typography.Text>
      <Select<string>
        style={{ maxWidth: 360 }}
        value={template?.id}
        onChange={setChosen}
        aria-label={t('change_fields.stages.template')}
        options={(templates.data ?? []).map((x) => ({
          value: x.id,
          label: templateName(t, locale, x),
        }))}
        data-testid="change-fields-template"
      />
      {template !== undefined && (
        <RulesGrid key={`${template.id}:${String(template.version)}`} template={template} />
      )}
    </Flex>
  );
}

function RulesGrid({ template }: { template: ChangeTemplate }) {
  const t = useLabel();
  const { locale } = useAppearance();
  const custom = useCustomFields('change');
  const save = useUpdateChangeTemplate();
  const problem = useFormProblem();
  const saved = (template.stage_rules ?? {}) as Rules;
  const [rules, setRules] = useState<Rules>(saved);
  const fields = useMemo(
    () => [
      ...PLAN_SECTIONS.map((s) => ({ key: `plan.${s}`, name: t(`plan_section.${s}`) })),
      ...(custom.data ?? [])
        .filter((f) => !f.retired)
        .map((f) => ({ key: `custom.${f.key}`, name: fieldName(f, locale) })),
    ],
    [custom.data, locale, t],
  );
  const [stage, setStage] = useState<string>('planning');
  const flag = (field: string, which: Flag): boolean =>
    rules[stage]?.[field]?.[which] ?? DEFAULTS[which];
  const set = (field: string, which: Flag, value: boolean) => {
    setRules((current) => {
      const rule: Rule = { ...(current[stage]?.[field] ?? {}), [which]: value };
      if (which === 'shown' && !value) rule.required = false; // a hidden field cannot be required
      if (which === 'required' && value) rule.shown = true;
      // Only what differs from the default is kept (as the server stores it).
      const kept = Object.fromEntries(
        Object.entries(rule).filter(([k, v]) => v !== DEFAULTS[k as Flag]),
      ) as Rule;
      const forStage = Object.fromEntries(
        Object.entries({ ...(current[stage] ?? {}), [field]: kept }).filter(
          ([, r]) => Object.keys(r).length > 0,
        ),
      );
      return Object.fromEntries(
        Object.entries({ ...current, [stage]: forStage }).filter(
          ([, perField]) => Object.keys(perField).length > 0,
        ),
      );
    });
  };
  const changed = JSON.stringify(rules) !== JSON.stringify(saved);
  return (
    <Flex vertical gap={12}>
      <FormProblem problem={problem} />
      <Select<string>
        style={{ maxWidth: 360 }}
        value={stage}
        onChange={setStage}
        aria-label={t('change_fields.stages.stage')}
        options={STAGES.map((s) => ({ value: s, label: stageName(t, s) }))}
        data-testid="change-fields-stage"
      />
      {fields.length === PLAN_SECTIONS.length && (
        <Alert type="info" showIcon message={t('change_fields.stages.no_custom')} />
      )}
      <Table
        rowKey="key"
        size="small"
        pagination={false}
        dataSource={fields}
        data-testid="change-fields-grid"
        columns={[
          {
            key: 'name',
            title: t('change_fields.stages.field'),
            render: (_, f) => <bdi>{f.name}</bdi>,
          },
          ...FLAGS.map((which) => ({
            key: which,
            title: t(`change_fields.flag.${which}`),
            render: (_: unknown, f: { key: string; name: string }) => (
              <Checkbox
                checked={flag(f.key, which)}
                disabled={which === 'required' && !flag(f.key, 'shown')}
                onChange={(event) => {
                  set(f.key, which, event.target.checked);
                }}
                aria-label={`${f.name}: ${t(`change_fields.flag.${which}`)}`}
                data-testid={`change-fields-${which}-${f.key}`}
              />
            ),
          })),
        ]}
      />
      <Flex gap={8}>
        <Button
          type="primary"
          disabled={!changed}
          loading={save.isPending}
          onClick={() => {
            problem.clear();
            save.mutate(
              {
                id: template.id,
                version: template.version,
                // Every flag per rule (the server keeps only what differs from the default).
                body: { stage_rules: full(rules) },
              },
              { onError: problem.show },
            );
          }}
          data-testid="change-fields-save"
        >
          {t('actions.save')}
        </Button>
      </Flex>
    </Flex>
  );
}

/** The change's closure codes, with the incidents' list editor on the change settings. */
function ClosureCodesTab() {
  const t = useLabel();
  const settings = useStagedSettings('changes');
  if (settings.data === undefined) return <Skeleton active />;
  return (
    <SettingsBaseContext.Provider value="changes">
      <PickListEditor
        list="closure_code"
        title={t('pick_list.closure_code')}
        description={t('change_fields.closure_codes_help')}
        values={settings.data.closure_codes}
      />
    </SettingsBaseContext.Provider>
  );
}
