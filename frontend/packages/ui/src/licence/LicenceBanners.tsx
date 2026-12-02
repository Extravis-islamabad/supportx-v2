import { Alert } from 'antd';
import { useState } from 'react';

import { useReadOnlyPaused, type PausedCategory } from '@supportx/api-client';

import { useLabel } from '../appearance';
import { useLicence } from './context';

const DISMISS_KEY = 'supportx.grace_banner_dismissed';

function dismissedFor(): string | null {
  try {
    return window.sessionStorage.getItem(DISMISS_KEY);
  } catch {
    return null;
  }
}

/**
 * Licence notices (architecture.md §13.6):
 * - read-only: for everyone, cannot be dismissed, explains that viewing and export still work;
 *   licence admins also see what background work is paused (ADR-055, D-201);
 * - grace: for tenant admins only, dismissible for this browser session, with the days left.
 */
export function LicenceBanners() {
  const t = useLabel();
  const { entitlements, isAdmin } = useLicence();
  const [dismissed, setDismissed] = useState(dismissedFor);
  const readOnly = entitlements !== null && !entitlements.writable;
  const { data: paused } = useReadOnlyPaused(readOnly && isAdmin);

  if (entitlements === null) return null;
  if (readOnly) {
    const reason = entitlements.state_reason ?? 'no_entitlement';
    const categories = isAdmin ? (paused?.paused ?? []) : [];
    return (
      <Alert
        data-testid="read-only-banner"
        type="error"
        banner
        showIcon
        message={t('licence.read_only_banner')}
        description={
          <>
            <div>{t(`entitlement_reason.${reason}`)}</div>
            {categories.length > 0 && <PausedList categories={categories} />}
          </>
        }
      />
    );
  }
  // Keyed by days left: dismissing today's warning does not hide tomorrow's.
  const days = entitlements.days_left;
  const key = `${entitlements.state}:${String(days)}`;
  if (
    entitlements.state === 'grace' &&
    entitlements.admin_warning &&
    isAdmin &&
    dismissed !== key
  ) {
    return (
      <Alert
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
      />
    );
  }
  return null;
}

/** What pauses while read-only, for licence admins (the server lists it; labels name it). */
function PausedList({ categories }: { categories: PausedCategory[] }) {
  const t = useLabel();
  return (
    <div data-testid="read-only-paused">
      <div>{t('licence.read_only_paused')}</div>
      <ul style={{ margin: 0, paddingInlineStart: 20 }}>
        {categories.map((category) => (
          <li key={category}>{t(`read_only_paused.${category}`)}</li>
        ))}
      </ul>
      <div>{t('licence.read_only_paused_note')}</div>
    </div>
  );
}
