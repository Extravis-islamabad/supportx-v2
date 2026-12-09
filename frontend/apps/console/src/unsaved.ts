import { App } from 'antd';
import { useEffect } from 'react';
import { useBlocker } from 'react-router';

import { useLabel } from '@supportx/ui';

/**
 * Unsaved input is never lost by leaving (QA P1-03): moving to another page in the console asks
 * "Discard your changes?" first, and closing or reloading the tab gets the browser's own
 * warning. Closing the drawer or dialog itself is guarded by `useDiscardGuard` (or the shared
 * EditDrawer's `dirty`).
 */
export function useUnsavedGuard(dirty: boolean): void {
  const t = useLabel();
  const { modal } = App.useApp();
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      dirty && currentLocation.pathname !== nextLocation.pathname,
  );
  useEffect(() => {
    if (blocker.state !== 'blocked') return;
    modal.confirm({
      title: t('settings.discard_title'),
      content: t('settings.discard_body'),
      okText: t('settings.discard'),
      okButtonProps: { danger: true },
      cancelText: t('settings.keep_editing'),
      onOk: () => {
        blocker.proceed();
      },
      onCancel: () => {
        blocker.reset();
      },
    });
  }, [blocker, modal, t]);
  useEffect(() => {
    if (!dirty) return undefined;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
    };
    window.addEventListener('beforeunload', warn);
    return () => {
      window.removeEventListener('beforeunload', warn);
    };
  }, [dirty]);
}

/** Close straight away, or after "Discard your changes?" when there is unsaved input. */
export function useDiscardGuard(dirty: boolean, close: () => void): () => void {
  const t = useLabel();
  const { modal } = App.useApp();
  return () => {
    if (!dirty) {
      close();
      return;
    }
    modal.confirm({
      title: t('settings.discard_title'),
      content: t('settings.discard_body'),
      okText: t('settings.discard'),
      okButtonProps: { danger: true },
      cancelText: t('settings.keep_editing'),
      onOk: close,
    });
  };
}
