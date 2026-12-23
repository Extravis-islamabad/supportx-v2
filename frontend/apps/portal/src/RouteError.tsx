import { useState } from 'react';
import { useRouteError } from 'react-router';

import { CrashPage } from '@supportx/ui';

/**
 * A route failed to render, or its code or labels failed to load (WP-066: a label chunk that
 * cannot be fetched): the friendly crash page with Reload, never a trace or a raw key. Its words
 * are in the first-load set (`crash.*`, shared). The reference printed with the error in the
 * console is the one the user can copy.
 */
export function RouteError() {
  const error = useRouteError();
  const [reference] = useState(() => {
    const id = crypto.randomUUID();
    console.error('[portal] route error', id, error);
    return id;
  });
  return <CrashPage reference={reference} />;
}
