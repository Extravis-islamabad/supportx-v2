import type { ReactNode } from 'react';

import { PreviewContext } from './previewMode';
import type { PreviewState } from './state';

/** Provides this tab's preview (or null) to the portal (PRT-032). */
export function PreviewModeProvider({
  preview,
  children,
}: {
  preview: PreviewState | null;
  children: ReactNode;
}) {
  return <PreviewContext.Provider value={preview}>{children}</PreviewContext.Provider>;
}
