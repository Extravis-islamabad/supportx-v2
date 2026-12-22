import { Result } from 'antd';

import type { LabelKey } from '@supportx/labels';

import { useAccess } from '../access';
import { useLabel } from '../appearance';

/** Placeholder for a section whose module has not been built yet. */
export function ComingSoon({ titleKey }: { titleKey: LabelKey }) {
  const t = useLabel();
  return (
    <Result
      status="info"
      title={<h1 style={{ fontSize: 'inherit', margin: 0 }}>{t(titleKey)}</h1>}
      subTitle={t('shell.coming_soon')}
    />
  );
}

/** A section the tenant's plan does not include (the server would answer 403 too). */
export function NotInPlan({ titleKey, isAdmin }: { titleKey: LabelKey; isAdmin: boolean }) {
  const t = useLabel();
  return (
    <Result
      status="403"
      title={<h1 style={{ fontSize: 'inherit', margin: 0 }}>{t(titleKey)}</h1>}
      subTitle={`${t('errors.entitlement_required')} ${isAdmin ? t('licence.upgrade_hint') : t('licence.ask_admin')}`}
    />
  );
}

/**
 * The user's roles do not include this section (the server would answer 403 too). Someone who
 * manages roles (an admin) is told where access is managed, not to ask an administrator
 * (the coordinator's #968 QA: an admin met "ask your administrator" on Purchasing).
 */
export function NoAccess({ titleKey }: { titleKey: LabelKey }) {
  const t = useLabel();
  const { can } = useAccess();
  const hint = can('roles.manage') ? t('access.grant_in_roles') : t('access.ask_admin');
  return (
    <Result
      status="403"
      title={<h1 style={{ fontSize: 'inherit', margin: 0 }}>{t(titleKey)}</h1>}
      subTitle={`${t('errors.permission_denied')} ${hint}`}
    />
  );
}
