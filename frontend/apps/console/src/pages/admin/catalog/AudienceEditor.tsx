import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import { Alert, App, Button, Flex, Select, Typography } from 'antd';
import { useState } from 'react';

import {
  useCatalogAudience,
  useRoles,
  useSetCatalogAudience,
  type CatalogAudienceRule,
} from '@supportx/api-client';
import { useLabels } from '@supportx/labels';
import { FormProblem, useAccess, useFormProblem } from '@supportx/ui';

import { DepartmentPicker, GroupPicker, SitePicker, UserPicker } from '../../incidents/pickers';

type Effect = CatalogAudienceRule['effect'];
type Kind = CatalogAudienceRule['principal_kind'];

interface Row {
  effect: Effect;
  principal_kind: Kind;
  principal_id: string | null;
  available: boolean;
}

const KINDS: Kind[] = ['site', 'department', 'group', 'role', 'user'];

/**
 * Who may see and request an item, or every item under a category (REQ-CAT-015): include and
 * exclude rules naming sites, departments, groups, roles and people. No include rule means
 * everyone; any exclude wins. Staff always see every item. Saved as one list with If-Match.
 */
export function AudienceEditor({
  kind,
  id,
  onSaved,
}: {
  kind: 'item' | 'category';
  id: string;
  /** The target's new version: a saved audience moves it, as any edit does (QA P4-03). */
  onSaved?: (version: number) => void;
}) {
  const t = useLabels();
  const { can } = useAccess();
  const audience = useCatalogAudience(kind, id);
  const save = useSetCatalogAudience(kind, id);
  const { message } = App.useApp();
  const roles = useRoles(can('roles.view'));
  const problem = useFormProblem();
  // Its own edits once made; until then the rules as loaded (no state set from an effect).
  const [edited, setRows] = useState<Row[] | null>(null);
  const rows = edited ?? audience.data?.rules ?? null;
  if (audience.data === undefined || rows === null) return null;
  const change = (index: number, next: Partial<Row>) => {
    setRows(rows.map((row, i) => (i === index ? { ...row, ...next } : row)));
  };
  const complete = rows.every((r) => r.principal_id !== null);
  const picker = (row: Row, index: number) => {
    const common = {
      value: row.principal_id,
      onChange: (value: string | null) => {
        change(index, { principal_id: value, available: true });
      },
      testId: `audience-principal-${String(index)}`,
      ariaLabel: t(`catalog_audience_kind.${row.principal_kind}`),
    };
    if (!row.available) {
      // A rule whose principal is gone since: inert, matching nobody (lane C's note).
      return (
        <Typography.Text type="secondary" data-testid={`audience-gone-${String(index)}`}>
          {t('catalog_admin.audience_gone')}
        </Typography.Text>
      );
    }
    switch (row.principal_kind) {
      case 'site':
        return <SitePicker {...common} />;
      case 'department':
        return <DepartmentPicker {...common} />;
      case 'group':
        return <GroupPicker {...common} />;
      case 'user':
        return <UserPicker {...common} />;
      case 'role':
        return (
          <Select
            showSearch
            optionFilterProp="label"
            value={row.principal_id}
            aria-label={common.ariaLabel}
            options={(roles.data ?? []).map((r) => ({ value: r.id, label: r.name }))}
            onChange={(value: string) => {
              common.onChange(value);
            }}
            style={{ width: '100%' }}
            data-testid={common.testId}
          />
        );
    }
  };

  return (
    <Flex vertical gap={8} data-testid={`audience-${kind}`}>
      <Typography.Paragraph type="secondary">
        {t('catalog_admin.audience_help')}
      </Typography.Paragraph>
      <FormProblem problem={problem} />
      {rows.length === 0 && (
        <Alert type="info" showIcon message={t('catalog_admin.audience_everyone')} />
      )}
      {rows.map((row, index) => (
        <Flex key={index} gap={8} align="center" wrap data-testid={`audience-row-${String(index)}`}>
          <Select<Effect>
            value={row.effect}
            aria-label={t('catalog_admin.audience_effect')}
            style={{ minWidth: 120 }}
            options={(['include', 'exclude'] as const).map((e) => ({
              value: e,
              label: t(`catalog_audience_effect.${e}`),
            }))}
            onChange={(effect) => {
              change(index, { effect });
            }}
            data-testid={`audience-effect-${String(index)}`}
          />
          <Select<Kind>
            value={row.principal_kind}
            aria-label={t('catalog_admin.audience_kind')}
            style={{ minWidth: 140 }}
            options={KINDS.map((k) => ({ value: k, label: t(`catalog_audience_kind.${k}`) }))}
            onChange={(principal_kind) => {
              change(index, { principal_kind, principal_id: null, available: true });
            }}
            data-testid={`audience-kind-${String(index)}`}
          />
          <div style={{ flex: 1, minWidth: 220 }}>{picker(row, index)}</div>
          <Button
            type="text"
            icon={<DeleteOutlined />}
            aria-label={t('catalog_admin.audience_remove')}
            onClick={() => {
              setRows(rows.filter((_, i) => i !== index));
            }}
            data-testid={`audience-remove-${String(index)}`}
          />
        </Flex>
      ))}
      <Flex gap={8}>
        <Button
          icon={<PlusOutlined />}
          onClick={() => {
            setRows([
              ...rows,
              {
                effect: 'include',
                principal_kind: 'department',
                principal_id: null,
                available: true,
              },
            ]);
          }}
          data-testid="audience-add"
        >
          {t('catalog_admin.audience_add')}
        </Button>
        <Button
          type="primary"
          disabled={!complete}
          loading={save.isPending}
          onClick={() => {
            save.mutate(
              {
                rules: rows.flatMap((r) =>
                  r.principal_id === null
                    ? []
                    : [
                        {
                          effect: r.effect,
                          principal_kind: r.principal_kind,
                          principal_id: r.principal_id,
                        },
                      ],
                ),
                version: audience.data.version,
              },
              {
                onSuccess: (saved) => {
                  setRows(saved.rules);
                  onSaved?.(saved.version);
                  void message.success(t('catalog_admin.saved')); // QA P4-03: it said nothing
                },
                onError: (error) => {
                  problem.show(error);
                },
              },
            );
          }}
          data-testid="audience-save"
        >
          {t('catalog_admin.audience_save')}
        </Button>
      </Flex>
    </Flex>
  );
}
