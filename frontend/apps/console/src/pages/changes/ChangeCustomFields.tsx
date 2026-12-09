import { Button, Descriptions, Flex, Modal, Tag } from 'antd';
import { useState } from 'react';

import {
  useChangeTemplates,
  useCustomFields,
  useEditChange,
  type Change,
  type CustomField,
} from '@supportx/api-client';
import { FormProblem, useAppearance, useFormProblem, useLabel } from '@supportx/ui';

import { CustomFieldControl, CustomFieldValue } from '../customFields/fields';
import { fieldName } from '../customFields/values';
import { stageName } from '../staged/labels';

// REQ-CHG-015: a change's custom fields in their stage's section. A field belongs to the first
// stage (in order) its template names it in, else to "More details". A field the current stage
// hides is left out unless it holds a value; one read-only here (the record's
// `read_only_fields`, from its template's stage rules) cannot be edited, and the server
// refuses it anyway.

// The change stages in order: work_items/domain/changes.py STAGES (the console has no shared
// copy; the admin grid keeps the same list).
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
type Rules = Record<string, Record<string, { shown?: boolean }>>;

export function ChangeCustomFields({ change, canEdit }: { change: Change; canEdit: boolean }) {
  const t = useLabel();
  const { locale } = useAppearance();
  const fields = useCustomFields('change');
  const templates = useChangeTemplates();
  const [editing, setEditing] = useState<CustomField | null>(null);
  const rules = ((templates.data ?? []).find((x) => x.id === change.template_id)?.stage_rules ??
    {}) as Rules;
  const readOnly = new Set(change.read_only_fields ?? []);
  const here = rules[change.stage ?? ''] ?? {};
  const shown = (fields.data ?? []).filter((f) => {
    const held = change.custom[f.key] != null && change.custom[f.key] !== '';
    return held || (!f.retired && here[`custom.${f.key}`]?.shown !== false);
  });
  if (shown.length === 0) return null;
  const sectionOf = (f: CustomField) =>
    STAGES.find((s) => rules[s]?.[`custom.${f.key}`] !== undefined) ?? null;
  const sections = [...STAGES, null].filter((s) => shown.some((f) => sectionOf(f) === s));
  return (
    <Flex vertical gap={12} data-testid="change-custom">
      {sections.map((section) => (
        <Descriptions
          key={section ?? 'other'}
          size="small"
          column={1}
          title={section === null ? t('changes.custom.title') : stageName(t, section)}
          data-testid={`change-custom-${section ?? 'other'}`}
        >
          {shown
            .filter((f) => sectionOf(f) === section)
            .map((f) => {
              // A retired field still shows the value it holds, but is never edited (lane C).
              const locked = readOnly.has(`custom.${f.key}`) || f.retired;
              return (
                <Descriptions.Item
                  key={f.key}
                  label={
                    f.retired
                      ? t('custom_fields.retired_value', { name: fieldName(f, locale) })
                      : fieldName(f, locale)
                  }
                >
                  <Flex gap={8} align="center" wrap>
                    <CustomFieldValue
                      field={f}
                      value={change.custom[f.key] ?? null}
                      people={change.people}
                    />
                    {locked
                      ? !f.retired && (
                          <Tag data-testid={`change-custom-locked-${f.key}`}>
                            {t('changes.custom.read_only')}
                          </Tag>
                        )
                      : canEdit && (
                          <Button
                            size="small"
                            type="link"
                            onClick={() => {
                              setEditing(f);
                            }}
                            data-testid={`change-custom-edit-${f.key}`}
                          >
                            {t('changes.custom.edit')}
                          </Button>
                        )}
                  </Flex>
                </Descriptions.Item>
              );
            })}
        </Descriptions>
      ))}
      {editing !== null && (
        <EditField
          change={change}
          field={editing}
          onClose={() => {
            setEditing(null);
          }}
        />
      )}
    </Flex>
  );
}

function EditField({
  change,
  field,
  onClose,
}: {
  change: Change;
  field: CustomField;
  onClose: () => void;
}) {
  const t = useLabel();
  const { locale } = useAppearance();
  const save = useEditChange();
  const problem = useFormProblem();
  const [value, setValue] = useState<unknown>(change.custom[field.key] ?? null);
  return (
    <Modal
      open
      title={fieldName(field, locale)}
      onCancel={onClose}
      okText={t('actions.save')}
      okButtonProps={{ loading: save.isPending, 'data-testid': 'change-custom-save' }}
      onOk={() => {
        problem.clear();
        save.mutate(
          {
            id: change.id,
            version: change.version,
            body: { custom: { [field.key]: value }, confirm_lose_access: false },
          },
          { onSuccess: onClose, onError: problem.show },
        );
      }}
    >
      <Flex vertical gap={8}>
        <FormProblem problem={problem} />
        <CustomFieldControl
          field={field}
          value={value}
          onChange={setValue}
          testId={`change-custom-input-${field.key}`}
          ariaLabel={fieldName(field, locale)}
          saved={change.custom[field.key]}
        />
      </Flex>
    </Modal>
  );
}
