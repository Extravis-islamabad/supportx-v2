import { useReportUnsaved, type LeaveWording } from '@supportx/ui';

const LEAVE: LeaveWording = {
  title: 'settings.leave_title',
  body: 'settings.leave_body',
  ok: 'settings.leave_ok',
  cancel: 'settings.leave_stay',
};

/**
 * Leaving a settings page with unsaved changes asks first (QA6S-SHELL-05): a link, the menu or
 * the back button inside the app. Closing or reloading the tab is asked too.
 * `allow`, read when a move starts: true lets the page's own moves through (after saving a copy).
 *
 * The page reports in to the console's one guard (unsaved.tsx) with its own question, never a
 * blocker of its own: React Router asks only the last blocker registered, so two could not both
 * work, and a changed page was sometimes left without a word (QA-BID-010).
 */
export function useLeaveGuard(dirty: boolean, allow?: () => boolean): void {
  useReportUnsaved(dirty, false, { allow, wording: LEAVE });
}

/**
 * The same guard as an element, for a page that only knows it has changes after its early
 * returns (hooks cannot follow those): render it beside the page's `StickySaveBar`.
 */
export function LeaveGuard({ dirty }: { dirty: boolean }): null {
  useLeaveGuard(dirty);
  return null;
}
