import { Flex, Tag, Typography } from 'antd';

import {
  useCustomFields,
  type AccessOrigin,
  type CustomFieldEntity,
  type RecordAccessOrigin,
} from '@supportx/api-client';
import { useAppearance, useLabel } from '@supportx/ui';

import { fieldName } from '../customFields/values';

// ADM-024 (C): the pieces both explanations share, a person's access and one record's. They name
// roles, groups, permissions and field labels only, never a record's values (the server sends
// nothing more, ADM-024 (A)/(B)).

/** Where a grant comes from: a role (named), through a group or a sign-in, as chips. */
/** Where a grant comes from, as both explanations send it (names only, no IDs needed). */
// The fields both explanations send (ADM-024 (A) and (B)), from the generated types.
type Shown =
  'kind' | 'role_key' | 'role_name' | 'group_name' | 'idp_alias' | 'idp_name' | 'only_via_sign_in';
export type OriginShown = Pick<AccessOrigin, Shown> | Pick<RecordAccessOrigin, Shown>;

export function OriginChips({ origins }: { origins: readonly OriginShown[] }) {
  const t = useLabel();
  return (
    <Flex gap={4} wrap data-testid="access-origins">
      {origins.map((origin, index) => {
        // A built-in role's name is its key ("technician"): its label, never the code (QA P1-18).
        // A custom role keeps the name the tenant gave it.
        const key = origin.role_key;
        const role =
          key !== null && (origin.role_name === null || origin.role_name === key)
            ? t(`role.${key}`)
            : origin.role_name;
        const where = [
          role,
          origin.group_name,
          // The provider by the name its admin gave it; its alias is an internal code (rule 5d),
          // so without a display name it is "Single sign-on".
          origin.idp_alias === null
            ? null
            : origin.idp_name
              ? t('access_explain.via_sign_in_named', { name: `\u2068${origin.idp_name}\u2069` })
              : t('access_explain.via_sign_in'),
        ].filter((part): part is string => part !== null && part !== '');
        return (
          <Tag key={index} title={t(`access_origin.${origin.kind}`)}>
            {where.length === 0 ? t(`access_origin.${origin.kind}`) : where.join(' · ')}
            {origin.only_via_sign_in && (
              <Typography.Text type="secondary">
                {' '}
                {t('access_explain.only_via_sign_in')}
              </Typography.Text>
            )}
          </Tag>
        );
      })}
    </Flex>
  );
}

/** A grant's reach and condition, in words: "Their group's records", "… when a condition holds". */
export function GrantReach({
  scope,
  condition,
}: {
  scope: string;
  condition: Record<string, unknown> | null;
}) {
  const t = useLabel();
  return (
    <Typography.Text type="secondary">
      {t(`scope.${scope}`)}
      {condition !== null && ` · ${t('access_explain.with_condition')}`}
    </Typography.Text>
  );
}

/**
 * Fields withheld from the person on a record type (ADR-047), by label only: the server names a
 * field only when the person asking may see it, and counts the rest (sealed fields included).
 * Custom fields read by the label their admin gave them, never their key.
 */
export function FieldList({
  fields,
  unnamed,
  entity,
}: {
  fields: readonly { field: string; mode: string; record_type?: string }[];
  unnamed: number;
  /** The record type the fields belong to when each field does not say (one record). */
  entity?: string;
}) {
  const t = useLabel();
  if (fields.length === 0 && unnamed === 0) {
    return <Typography.Text type="secondary">{t('access_explain.fields_none')}</Typography.Text>;
  }
  return (
    <Flex vertical gap={4} data-testid="access-fields">
      {fields.map((f) => (
        <Typography.Text key={`${f.record_type ?? ''}.${f.field}`}>
          <FieldName field={f.field} entity={f.record_type ?? entity ?? ''} /> ·{' '}
          {t(`field_mode.${f.mode}`)}
        </Typography.Text>
      ))}
      {unnamed > 0 && (
        <Typography.Text type="secondary" data-testid="access-fields-unnamed">
          {t('access_explain.fields_unnamed', { count: unnamed })}
        </Typography.Text>
      )}
    </Flex>
  );
}

const CUSTOM = 'custom.';

/** A field's label: the record's own through labels, a custom field by its admin-given label. */
function FieldName({ field, entity }: { field: string; entity: string }) {
  const t = useLabel();
  const { locale } = useAppearance();
  const custom = field.startsWith(CUSTOM);
  const defined = useCustomFields(entity as CustomFieldEntity, true, custom && entity !== '');
  if (!custom) return <>{t(`work_item.field.${field}`)}</>;
  const found = defined.data?.find((d) => d.key === field.slice(CUSTOM.length));
  return <>{found === undefined ? t('access_explain.custom_field') : fieldName(found, locale)}</>;
}
