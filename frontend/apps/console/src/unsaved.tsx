import { App } from 'antd';
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useBlocker } from 'react-router';

import {
  NavigationGuardContext,
  useLabel,
  type LeaveRule,
  type LeaveWording,
  type UnsavedRegistry,
} from '@supportx/ui';

// The question when no surface brings its own (drawers, dialogs).
const DISCARD: LeaveWording = {
  title: 'settings.discard_title',
  body: 'settings.discard_body',
  ok: 'settings.discard',
  cancel: 'settings.keep_editing',
};

/**
 * The console's ONE guard against leaving with unsaved input (QA P1-03; lane C's #868 review):
 * every open drawer or dialog reports in and out (`useReportUnsaved`), and this provider alone
 * holds the router blocker (react-router supports one at a time) and the browser's own warning.
 * A blocked move asks once, however often the router re-renders: "Discard your changes?", or the
 * question of the page that reported in with its own rule (a changed report, settings page or
 * article: QA-BID-010; a second blocker beside this one was silently not asked).
 */
export function UnsavedGuardProvider({ children }: { children: ReactNode }) {
  const t = useLabel();
  const { modal } = App.useApp();
  // Kept in refs, read by the blocker as a move starts: a surface's report takes effect at once,
  // never one render late (a create that opens what it made was asked "Discard your changes?"
  // after its own save, lane C's trace of workflows.spec:135). `any` drives the browser warning.
  const dirty = useRef(new Set<string>());
  const submitting = useRef(new Set<string>());
  const rules = useRef(new Map<string, LeaveRule>());
  const [any, setAny] = useState(false);
  const report = useCallback((id: string, unsaved: boolean, rule?: LeaveRule) => {
    if (unsaved) {
      dirty.current.add(id);
      if (rule) rules.current.set(id, rule);
    } else {
      dirty.current.delete(id);
      submitting.current.delete(id);
      rules.current.delete(id);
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
  // Asked only for input no save is taking care of: a surface submitting its input moves on, and
  // so does a page's own move (its rule's `allow`, read now).
  const holding = () =>
    [...dirty.current].filter(
      (id) => !submitting.current.has(id) && !(rules.current.get(id)?.allow?.() ?? false),
    );
  // The question of the move being asked about: set as it is blocked.
  const wording = useRef<LeaveWording>(DISCARD);
  const blocker = useBlocker(({ currentLocation, nextLocation }) => {
    if (currentLocation.pathname === nextLocation.pathname) return false;
    const held = holding();
    if (held.length === 0) return false;
    // A page's own question first: with a drawer open over a changed page, the page's question.
    wording.current =
      held.map((id) => rules.current.get(id)?.wording).find((w) => w !== undefined) ?? DISCARD;
    return true;
  });
  const asking = useRef(false);
  useEffect(() => {
    if (blocker.state !== 'blocked' || asking.current) return;
    asking.current = true;
    const asked = wording.current;
    modal.confirm({
      title: t(asked.title),
      content: t(asked.body),
      okText: t(asked.ok),
      okButtonProps: { danger: true },
      cancelText: t(asked.cancel),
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
