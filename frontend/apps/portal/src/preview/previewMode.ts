import { createContext, useContext } from 'react';

import type { PreviewState } from './state';

export const PreviewContext = createContext<PreviewState | null>(null);

/**
 * Whether this tab is a read-only preview (lane C): primary submit actions and attachment
 * downloads are disabled with "Not available while previewing"; fields stay editable, so the
 * admin sees the form as the person does. The server refuses every write anyway.
 */
export function usePreviewMode(): PreviewState | null {
  return useContext(PreviewContext);
}
