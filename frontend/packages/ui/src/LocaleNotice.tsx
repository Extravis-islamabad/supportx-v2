import { Alert } from 'antd';
import { useEffect } from 'react';

import { useLocaleStatus } from '@supportx/labels';

import { useLabel } from './appearance';

/**
 * Says the person's language could not be loaded and the page is in English (REQ-PRT-023: Arabic
 * and Urdu load on demand; offline or a deploy mid-session can stop that), and tries again on the
 * next navigation (`navigationKey`, the route's path). Never raw keys: English is the fallback.
 */
export function LocaleNotice({ navigationKey }: { navigationKey: string }) {
  const t = useLabel();
  const { unavailable, retry } = useLocaleStatus();
  useEffect(() => {
    if (unavailable !== null) retry();
    // Only a navigation retries: not every render, not the failure itself.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `unavailable` is read, never a trigger
  }, [navigationKey]);
  if (unavailable === null) return null;
  return (
    <Alert
      type="warning"
      showIcon
      banner
      role="status"
      message={t('shell.locale_unavailable', { language: t(`locale.${unavailable}`) })}
      data-testid="locale-unavailable"
    />
  );
}
