/** Whether this path is the dev-only quick sign-in page (D-151), in the console or the portal. */
export function isDevSignIn(pathname: string): boolean {
  // D-255: also /demo-signin, the demo's own address (never linked from the sign-in page).
  const path = pathname.replace(/\/$/, '');
  return path.endsWith('/dev/sign-in') || path.endsWith('/demo-signin');
}
