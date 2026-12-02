import { Alert, Space } from 'antd';
import type { ReactNode } from 'react';
import { useState } from 'react';

import { useLabel } from '../appearance';
import { useLicence } from './context';
import { expiryWarning, limitWarnings } from './warnings';

const DISMISS_KEY = 'supportx.grace_banner_dismissed';
const WARNINGS_KEY = 'supportx.licence_warnings_dismissed';
function dismissedFor(): string | null {
  try {
    return window.sessionStorage.getItem(DISMISS_KEY);
  } catch {
    return null;
  }
}

function dismissedWarnings(): string[] {
  try {
    const kept: unknown = JSON.parse(window.sessionStorage.getItem(WARNINGS_KEY) ?? '[]');
    return Array.isArray(kept) ? kept.filter((k): k is string => typeof k === 'string') : [];
  } catch {
    return [];
  }
}

/**
 * Licence notices (architecture.md §13.6, REQ-ADM-110):
 * - read-only: for everyone, cannot be dismissed, explains that viewing and export still work;
 * - grace: for tenant admins only, dismissible for this browser session, with the days left;
 * - a counted limit at 90 % use, and expiry 30, 7 and 1 days ahead: tenant admins only, each
 *   dismissible for this browser session until it changes (one more used, the next step).
 *   Counts and dates only, from the entitlements the server already sends.
 */
export function LicenceBanners() {
  const t = useLabel();
  const { entitlements, isAdmin } = useLicence();
  const [dismissed, setDismissed] = useState(dismissedFor);
  const [hidden, setHidden] = useState(dismissedWarnings);
  const hide = (key: string) => {
    const next = [...hidden, key];
    setHidden(next);
    try {
      window.sessionStorage.setItem(WARNINGS_KEY, JSON.stringify(next));
    } catch {
      // dismissed for this page view only
    }
  };

  if (entitlements === null) return null;
  if (!entitlements.writable) {
    const reason = entitlements.state_reason ?? 'no_entitlement';
    return (
      <Alert
        data-testid="read-only-banner"
        type="error"
        banner
        showIcon
        message={t('licence.read_only_banner')}
        description={t(`entitlement_reason.${reason}`)}
      />
    );
  }
  // Keyed by days left: dismissing today's warning does not hide tomorrow's.
  const days = entitlements.days_left;
  const key = `${entitlements.state}:${String(days)}`;
  const shown: ReactNode[] = [];
  if (
    entitlements.state === 'grace' &&
    entitlements.admin_warning &&
    isAdmin &&
    dismissed !== key
  ) {
    shown.push(
      <Alert
        key="grace"
        data-testid="grace-banner"
        type="warning"
        banner
        showIcon
        closable
        message={t('licence.grace_banner', { count: days ?? 0 })}
        description={t('licence.grace_warning')}
        onClose={() => {
          setDismissed(key);
          try {
            window.sessionStorage.setItem(DISMISS_KEY, key);
          } catch {
            // dismissed for this page view only
          }
        }}
      />,
    );
  }
  if (isAdmin) {
    for (const w of limitWarnings(entitlements)) {
      const key = `limit:${w.key}:${String(w.used)}:${String(w.limit)}`;
      if (hidden.includes(key)) continue;
      shown.push(
        <Alert
          key={key}
          data-testid={`limit-warning-${w.key}`}
          type="warning"
          banner
          showIcon
          closable
          message={t('licence.limit_warning', {
            limit: t(`limit.${w.key}`),
            used: w.used,
            total: w.limit,
          })}
          description={t('licence.limit_warning_next')}
          onClose={() => {
            hide(key);
          }}
        />,
      );
    }
    const expiry = expiryWarning(entitlements);
    const expiryKey = expiry ? `expiry:${String(expiry.step)}` : '';
    if (expiry && !hidden.includes(expiryKey)) {
      shown.push(
        <Alert
          key={expiryKey}
          data-testid="expiry-warning"
          type="warning"
          banner
          showIcon
          closable
          message={t('licence.expiry_warning', { count: expiry.days })}
          description={t('licence.expiry_warning_next')}
          onClose={() => {
            hide(expiryKey);
          }}
        />,
      );
    }
  }
  if (shown.length === 0) return null;
  return (
    <Space direction="vertical" size={0} style={{ width: '100%' }}>
      {shown}
    </Space>
  );
}
