import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import { Button, Flex, Modal, Select, Typography } from 'antd';
import { useState } from 'react';

import {
  useRoles,
  useUnits,
  useSetDashboardShares,
  type Dashboard,
  type DashboardShare,
} from '@supportx/api-client';
import { useLabels } from '@supportx/labels';
import { useAccess } from '@supportx/ui';

import { GroupPicker, UserPicker } from '../incidents/pickers';

type Kind = DashboardShare['kind'];
interface Row {
  kind: Kind;
  principal_id: string | null;
  access: 'view' | 'edit';
}

const KINDS: Kind[] = ['everyone', 'role', 'group', 'user'];

/**
 * Who a dashboard is shared with (REQ-DSH-027): everyone (view only), roles, groups and people,
 * each with View or Edit, a labelled choice per row (never colour alone). Saved as one list with
 * If-Match; the server decides who may share what, and a share gives the layout only: every
 * widget still shows each viewer only what they may see.
 */
export function ShareDialog({
  dashboard,
  open,
  onClose,
  onProblem,
}: {
  dashboard: Dashboard;
  open: boolean;
  onClose: () => void;
  onProblem: (error: unknown) => void;
}) {
  const t = useLabels();
  const { can } = useAccess();
  const roles = useRoles(open && can('roles.view'));
  const groups = useUnits('groups', open);
  const save = useSetDashboardShares(dashboard.ref);
  const [rows, setRows] = useState<Row[]>(() =>
    dashboard.shares.map((s) => ({ ...s, access: s.access })),
  );
  const change = (index: number, next: Partial<Row>) => {
    setRows((all) => all.map((row, i) => (i === index ? { ...row, ...next } : row)));
  };
  // Roles and everyone are for those holding dashboards.share; people and groups for the owner.
  const kinds = KINDS.filter((k) => can('dashboards.share') || k === 'group' || k === 'user');
  const complete = rows.every((r) => r.kind === 'everyone' || r.principal_id !== null);
  // A kept share whose role or group was deleted since matches nobody (lane C's note): said so,
  // never shown as an ID, so the owner can remove it.
  const gone = (row: Row) =>
    row.principal_id !== null &&
    ((row.kind === 'role' &&
      roles.data !== undefined &&
      !roles.data.some((r) => r.id === row.principal_id)) ||
      (row.kind === 'group' &&
        groups.data !== undefined &&
        !groups.data.some((g) => g.id === row.principal_id)));

  return (
    <Modal
      open={open}
      title={t('dashboards.share_title')}
      okText={t('dashboards.share_save')}
      cancelText={t('reports.cancel')}
      okButtonProps={{ disabled: !complete, loading: save.isPending }}
      onCancel={onClose}
      onOk={() => {
        save.mutate(
          {
            shares: rows.map((r) => ({
              kind: r.kind,
              principal_id: r.kind === 'everyone' ? null : r.principal_id,
              access: r.kind === 'everyone' ? 'view' : r.access,
            })),
            version: dashboard.version,
          },
          { onSuccess: onClose, onError: onProblem },
        );
      }}
      width="min(720px, 96vw)"
      data-testid="dashboard-share-dialog"
    >
      <Typography.Paragraph type="secondary">{t('dashboards.share_hint')}</Typography.Paragraph>
      <Flex vertical gap={8}>
        {rows.length === 0 && (
          <Typography.Text type="secondary">{t('dashboards.share_none')}</Typography.Text>
        )}
        {rows.map((row, index) => (
          <Flex key={index} gap={8} align="center" wrap data-testid={`share-row-${String(index)}`}>
            <Select<Kind>
              value={row.kind}
              aria-label={t('dashboards.share_with')}
              style={{ minWidth: 130 }}
              options={kinds.map((k) => ({ value: k, label: t(`dashboard_share_kind.${k}`) }))}
              onChange={(kind) => {
                change(index, { kind, principal_id: null, access: 'view' });
              }}
              data-testid={`share-kind-${String(index)}`}
            />
            <div style={{ flex: 1, minWidth: 200 }}>
              {gone(row) && (
                <Typography.Text type="secondary" data-testid={`share-gone-${String(index)}`}>
                  {t('dashboards.share_gone')}
                </Typography.Text>
              )}
              {row.kind === 'role' && !gone(row) && (
                <Select
                  showSearch
                  optionFilterProp="label"
                  value={row.principal_id}
                  aria-label={t('dashboards.share_role')}
                  placeholder={t('dashboards.share_role')}
                  options={(roles.data ?? []).map((r) => ({ value: r.id, label: r.name }))}
                  onChange={(id: string) => {
                    change(index, { principal_id: id });
                  }}
                  style={{ width: '100%' }}
                  data-testid={`share-role-${String(index)}`}
                />
              )}
              {row.kind === 'group' && !gone(row) && (
                <GroupPicker
                  value={row.principal_id}
                  onChange={(id) => {
                    change(index, { principal_id: id });
                  }}
                  testId={`share-group-${String(index)}`}
                  ariaLabel={t('dashboards.share_group')}
                />
              )}
              {row.kind === 'user' && (
                <UserPicker
                  value={row.principal_id}
                  onChange={(id) => {
                    change(index, { principal_id: id });
                  }}
                  testId={`share-user-${String(index)}`}
                  ariaLabel={t('dashboards.share_user')}
                />
              )}
              {row.kind === 'everyone' && (
                <Typography.Text>{t('dashboard_share_kind.everyone')}</Typography.Text>
              )}
            </div>
            {row.kind === 'everyone' ? (
              // Everyone may only view: said as text, not a greyed-out choice (a disabled
              // Select's text fails contrast, Stack smoke on #733).
              <Typography.Text
                style={{ minWidth: 110 }}
                data-testid={`share-access-${String(index)}`}
              >
                {t('dashboard_share_access.view')}
              </Typography.Text>
            ) : (
              <Select<'view' | 'edit'>
                value={row.access}
                aria-label={t('dashboards.share_access')}
                style={{ minWidth: 110 }}
                options={(['view', 'edit'] as const).map((a) => ({
                  value: a,
                  label: t(`dashboard_share_access.${a}`),
                }))}
                onChange={(access) => {
                  change(index, { access });
                }}
                data-testid={`share-access-${String(index)}`}
              />
            )}
            <Button
              type="text"
              icon={<DeleteOutlined />}
              aria-label={t('dashboards.share_remove')}
              onClick={() => {
                setRows((all) => all.filter((_, i) => i !== index));
              }}
              data-testid={`share-remove-${String(index)}`}
            />
          </Flex>
        ))}
        <Button
          icon={<PlusOutlined />}
          onClick={() => {
            setRows((all) => [
              ...all,
              { kind: kinds[kinds.length - 1] ?? 'user', principal_id: null, access: 'view' },
            ]);
          }}
          style={{ alignSelf: 'flex-start' }}
          data-testid="share-add"
        >
          {t('dashboards.share_add')}
        </Button>
      </Flex>
    </Modal>
  );
}
