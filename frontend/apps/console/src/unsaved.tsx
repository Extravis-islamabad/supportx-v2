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
  // Kept in refs, read by the blocker as a move starts: a surface's report takes effect at once,
  // never one render late (a create that opens what it made was asked "Discard your changes?"
  // after its own save, lane C's trace of workflows.spec:135). `any` drives the browser warning.
  const dirty = useRef(new Set<string>());
  const submitting = useRef(new Set<string>());
  const [any, setAny] = useState(false);
  const report = useCallback((id: string, unsaved: boolean) => {
    if (unsaved) dirty.current.add(id);
    else {
      dirty.current.delete(id);
      submitting.current.delete(id);
    }
    setAny(dirty.current.size > 0);
  }, []);
  const submit = useCallback((id: string, on: boolean) => {
    if (on) submitting.current.add(id);
    else submitting.current.delete(id);
  }, []);
  const registry = useMemo<UnsavedRegistry>(
    () => ({ report, submitting: submit }),
    [report, submit],
  );
  // Asked only for input no save is taking care of: a surface submitting its input moves on.
  const unsaved = () => [...dirty.current].some((id) => !submitting.current.has(id));
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      unsaved() && currentLocation.pathname !== nextLocation.pathname,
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
