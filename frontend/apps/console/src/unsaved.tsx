import { App } from 'antd';
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useBlocker } from 'react-router';

import { NavigationGuardContext, useLabel, type UnsavedRegistry } from '@supportx/ui';

/**
 * The console's ONE guard against leaving with unsaved input (QA P1-03; lane C's #868 review):
 * every open drawer or dialog reports in and out (`useReportUnsaved`), and this provider alone
 * holds the router blocker (react-router supports one at a time) and the browser's own warning.
 * A blocked move asks "Discard your changes?" once, however often the router re-renders.
 */
export function UnsavedGuardProvider({ children }: { children: ReactNode }) {
  const t = useLabel();
  const { modal } = App.useApp();
  const [dirty, setDirty] = useState<ReadonlySet<string>>(() => new Set());
  const report = useCallback((id: string, unsaved: boolean) => {
    setDirty((current) => {
      if (current.has(id) === unsaved) return current;
      const next = new Set(current);
      if (unsaved) next.add(id);
      else next.delete(id);
      return next;
    });
  }, []);
  const registry = useMemo<UnsavedRegistry>(() => ({ report }), [report]);
  const any = dirty.size > 0;
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      any && currentLocation.pathname !== nextLocation.pathname,
  );
  const asking = useRef(false);
  useEffect(() => {
    if (blocker.state !== 'blocked' || asking.current) return;
    asking.current = true;
    modal.confirm({
      title: t('settings.discard_title'),
      content: t('settings.discard_body'),
      okText: t('settings.discard'),
      okButtonProps: { danger: true },
      cancelText: t('settings.keep_editing'),
      onOk: () => {
        asking.current = false;
        blocker.proceed();
      },
      onCancel: () => {
        asking.current = false;
        blocker.reset();
      },
    });
  }, [blocker, modal, t]);
  useEffect(() => {
    if (!any) return undefined;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
    };
    window.addEventListener('beforeunload', warn);
    return () => {
      window.removeEventListener('beforeunload', warn);
    };
  }, [any]);
  return (
    <NavigationGuardContext.Provider value={registry}>{children}</NavigationGuardContext.Provider>
  );
}
