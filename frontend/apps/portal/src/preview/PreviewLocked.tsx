import { Tooltip } from 'antd';
import { cloneElement, type ReactElement } from 'react';

import { useLabel } from '@supportx/ui';

import { usePreviewMode } from './previewMode';

/**
 * A primary action, disabled while previewing with "Not available while previewing" (PRT-032,
 * lane C): raising, replying, approving, cancelling, rating and downloading attachments. Outside
 * a preview it renders the action unchanged. The server refuses every write anyway.
 */
export function PreviewLocked({ children }: { children: ReactElement<{ disabled?: boolean }> }) {
  const preview = usePreviewMode();
  const t = useLabel();
  if (preview === null) return children;
  return (
    <Tooltip title={t('portal.preview.not_available')}>
      <span style={{ display: 'inline-block' }} data-testid="preview-locked">
        {cloneElement(children, { disabled: true })}
      </span>
    </Tooltip>
  );
}
