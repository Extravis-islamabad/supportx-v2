// Haider's portal pass G2, path 4: someone who arrives from an approval mail (the request opened
// as an approval, or the no-sign-in approval link) sees Approvals in the menu for the rest of the
// browser session, even before any server rule shows it. Session storage only: a convenience,
// so a private window or blocked storage just falls back to the server's rules.
const KEY = 'supportx.portal.approval_visit';

/** Whether this browser session arrived from an approval mail. */
export function cameForApproval(): boolean {
  try {
    return window.sessionStorage.getItem(KEY) === '1';
  } catch {
    return false;
  }
}

/** Remember for this browser session that it arrived from an approval mail. */
export function rememberApprovalVisit(): void {
  try {
    window.sessionStorage.setItem(KEY, '1');
  } catch {
    // storage blocked: the server's rules still apply
  }
}
