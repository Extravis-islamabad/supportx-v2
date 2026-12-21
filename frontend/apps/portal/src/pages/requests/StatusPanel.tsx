import { Card, Typography } from 'antd';
import type { ReactNode } from 'react';

import type { PortalPanel, PortalStatus } from '@supportx/api-client';
import type { LabelKey } from '@supportx/labels';
import { PropertyList, useDateTime, useLabel, type PropertyItem } from '@supportx/ui';

import { PortalStatusTag } from './PortalStatusTag';

/**
 * Where a request stands, beside it (R-08, Haider 12-17; D-241): the console's record page,
 * for the requester. Every row shows (a requester edits none, so nothing waits behind "Add
 * details"); a person is a name only, never a contact. Past its due time while still open it
 * says it is taking longer than expected, beside the original due time, never by how much.
 */
export function StatusPanel({ status, panel }: { status: PortalStatus; panel: PortalPanel }) {
  const t = useLabel();
  const { format } = useDateTime();
  const row = (key: string, label: LabelKey, content: ReactNode): PropertyItem => ({
    key,
    label: t(label),
    content,
    filled: true,
    always: true,
    testId: `portal-panel-${key}`,
  });
  const due =
    panel.due_at === null ? (
      t('portal.panel.no_due')
    ) : panel.late ? (
      <span>
        <Typography.Text type="warning" strong>
          {t('portal.panel.late')}
        </Typography.Text>
        <br />
        <Typography.Text type="secondary">
          {t('portal.panel.was_due', { when: format(panel.due_at) })}
        </Typography.Text>
      </span>
    ) : (
      format(panel.due_at)
    );
  const items: PropertyItem[] = [
    row('status', 'portal.panel.status', <PortalStatusTag status={status} />),
    row('priority', 'portal.panel.priority', t(`priority.${panel.priority}` as LabelKey)),
    row('due', 'portal.panel.due', due),
    row('technician', 'portal.panel.technician', panel.technician ?? t('portal.panel.unassigned')),
    ...(panel.group === null ? [] : [row('group', 'portal.panel.group', panel.group)]),
    ...(panel.site === null ? [] : [row('site', 'portal.panel.site', panel.site)]),
    row('raised', 'portal.panel.raised', format(panel.raised_at)),
    ...(panel.raised_for === null
      ? []
      : [row('raised_for', 'portal.panel.raised_for', panel.raised_for)]),
  ];
  return (
    <Card size="small" title={t('portal.panel.title')} data-testid="portal-status-panel">
      <PropertyList items={items} />
    </Card>
  );
}
