// WP-066 S2a: only the portal shell's labels in the first load; screens bring their own.
import '@supportx/labels/first/portal';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

import { setClientApp } from '@supportx/api-client';
import { presetDocumentLocale } from '@supportx/ui';

import { App } from './App';
import { restorePreview, takeHandoff } from './preview/state';

// Every call says which app made it from the very first one (/auth/me included): the server
// refuses the console to requester-only people even on a shared host (D-129).
setClientApp('portal');
// PRT-032: first of all, the console's one-time handoff leaves the address (kept in memory), and
// this tab's preview, if any, is restored so every call from the first carries it.
takeHandoff();
restorePreview();

// <html lang dir> before anything renders, and the person's labels on their way (REQ-PRT-023).
presetDocumentLocale();

const container = document.getElementById('root');
if (container === null) {
  throw new Error('Root element #root not found');
}

createRoot(container).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
