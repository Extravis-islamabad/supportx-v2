import { ExportOutlined } from '@ant-design/icons';
import { Button } from 'antd';

import { useLabel } from './appearance';
import { isSafeExternalUrl } from './safeUrl';

/**
 * "Open in MonetX" (REQ-INT-047): the same device or problem in MonetX, in a new tab, with no
 * opener and no referrer. Renders nothing without a safe URL (AC2: never a dead link), so a page
 * passes the API's answer as it is (`useMonetxLinks`).
 */
export function MonetxLink({
  url,
  testId = 'monetx-link',
}: {
  url: string | null | undefined;
  testId?: string;
}) {
  const t = useLabel();
  if (!isSafeExternalUrl(url)) return null;
  return (
    <Button
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      icon={<ExportOutlined />}
      aria-label={t('monitoring.open_in_monetx_new_tab')}
      data-testid={testId}
    >
      {t('monitoring.open_in_monetx')}
    </Button>
  );
}
