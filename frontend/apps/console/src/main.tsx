// WP-066: the console's first load carries every English label (its own set comes in S2b).
import '@supportx/labels/full';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

import { setClientApp } from '@supportx/api-client';
import { presetDocumentLocale } from '@supportx/ui';

import { App } from './App';

// Every call says which app made it from the very first one (/auth/me included): the server
// refuses the console to requester-only people even on a shared host (D-129).
setClientApp('console');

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
