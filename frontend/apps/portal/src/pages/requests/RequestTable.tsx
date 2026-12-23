import { Table, Typography } from 'antd';
import type { ReactNode } from 'react';
import { Link } from 'react-router';

import type { PortalStatus } from '@supportx/api-client';
import { useDateTime, useLabel } from '@supportx/ui';

import { PortalStatusTag } from './PortalStatusTag';

/** What a row of either "My requests" tab carries for the table (both list outputs have it). */
export interface RequestRow {
  id: string;
  display_id: string;
  subject: string;
  portal_status: PortalStatus;
  resolution_due_at?: string | null;
  late?: boolean;
  technician?: string | null;
  updated_at: string;
}

/**
 * R-07 (Haider 12-17): "My requests" in the console's list style on a wide screen: the record,
 * its status, when it is expected (D-241: always; "Taking longer than expected" once late, never
 * an overdue duration), who has it (a name only, D-180/181) and when it last changed. A phone
 * keeps the cards. Priority waits for Haider's answer (24 Dec report), so it is not a column.
 */
export function RequestTable<T extends RequestRow>({
  rows,
  loading,
  linkTo,
  lead,
  below,
  empty,
  testId,
  rowTestId,
}: {
  rows: T[];
  loading: boolean;
  linkTo: (row: T) => string;
  /** Before the ID (a service request's item icon). */
  lead?: (row: T) => ReactNode;
  /** Under the subject (what it waits on, a wider reach). */
  below?: (row: T) => ReactNode;
  empty: ReactNode;
  testId: string;
  rowTestId: (row: T) => string;
}) {
  const t = useLabel();
  const { format, relative } = useDateTime();
  // "" is a name the session may not see (D-180's masking), read as withheld, never blank.
  const person = (name: string) => (name === '' ? t('portal.panel.name_withheld') : name);
  return (
    <Table<T>
      rowKey="id"
      size="middle"
      loading={loading}
      dataSource={rows}
      pagination={false}
      locale={{ emptyText: empty }}
      data-testid={testId}
      onRow={(row) => ({ 'data-testid': rowTestId(row) }) as React.HTMLAttributes<HTMLElement>}
      columns={[
        {
          key: 'request',
          title: t('portal.list.request'),
          render: (_, row) => (
            <>
              <Link to={linkTo(row)} style={{ fontWeight: 600 }}>
                {lead?.(row)}
                <span dir="ltr">{row.display_id}</span> · <bdi dir="auto">{row.subject}</bdi>
              </Link>
              {below?.(row)}
            </>
          ),
        },
        {
          key: 'status',
          title: t('portal.panel.status'),
          width: 180,
          render: (_, row) => <PortalStatusTag status={row.portal_status} />,
        },
        {
          key: 'due',
          title: t('portal.panel.due'),
          width: 200,
          render: (_, row) =>
            row.resolution_due_at == null ? (
              <Typography.Text type="secondary">{t('portal.panel.no_due')}</Typography.Text>
            ) : row.late === true ? (
              <span data-testid={`${rowTestId(row)}-late`}>
                <Typography.Text type="warning" strong>
                  {t('portal.panel.late')}
                </Typography.Text>
                <br />
                <Typography.Text type="secondary">
                  {t('portal.panel.was_due', { when: format(row.resolution_due_at) })}
                </Typography.Text>
              </span>
            ) : (
              format(row.resolution_due_at)
            ),
        },
        {
          key: 'technician',
          title: t('portal.panel.technician'),
          width: 180,
          render: (_, row) =>
            row.technician == null ? (
              <Typography.Text type="secondary">{t('portal.panel.unassigned')}</Typography.Text>
            ) : (
              <bdi dir="auto">{person(row.technician)}</bdi>
            ),
        },
        {
          key: 'updated',
          title: t('portal.list.updated'),
          width: 150,
          render: (_, row) => (
            <time dateTime={row.updated_at} title={format(row.updated_at)}>
              {relative(row.updated_at)}
            </time>
          ),
        },
      ]}
    />
  );
}
