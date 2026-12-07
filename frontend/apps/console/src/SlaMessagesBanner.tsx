import { Alert } from 'antd';
import { useState } from 'react';
import { Link } from 'react-router';

import { useSlaTenantSettings } from '@supportx/api-client';
import { useAccess, useDateTime, useLabel } from '@supportx/ui';

/**
 * REQ-SLA-026: while an admin has paused escalation messages, admins are told on every page,
 * with until when and why, and a way to the switch. The server ends the pause at its time.
 */
export function SlaMessagesBanner() {
  const t = useLabel();
  const dates = useDateTime(); // D-035: the person's own date and time format
  const { can } = useAccess();
  const allowed = can('sla.manage');
  // Silent: a banner on every page; if its read fails it shows nothing, never an error toast.
  const settings = useSlaTenantSettings(allowed, true);
  const [openedAt] = useState(Date.now);
  const until = settings.data?.escalations_paused_until;
  if (!allowed || until == null || Date.parse(until) <= openedAt) return null;
  const why = settings.data?.escalations_pause_reason ?? '';
  return (
    <Alert
      type="warning"
      showIcon
      data-testid="sla-messages-banner"
      message={t('sla.messages.paused_until', { until: dates.format(until) })}
      description={
        <>
          <bdi>{why}</bdi>{' '}
          <Link to="/admin/sla/breaches" style={{ textDecoration: 'underline' }}>
            {t('sla.messages.open')}
          </Link>
        </>
      }
    />
  );
}
