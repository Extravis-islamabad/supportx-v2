/**
 * Whether `url` may be opened: an absolute http(s) address. The server already holds every
 * template to the connection's own MonetX and encodes each value (REQ-INT-047); this is a
 * second guard, so a `javascript:` or relative link can never render.
 */
export function isSafeExternalUrl(url: string | null | undefined): url is string {
  if (typeof url !== 'string' || url === '') return false;
  try {
    const parsed = new URL(url);
    return (
      (parsed.protocol === 'https:' || parsed.protocol === 'http:') &&
      parsed.username === '' &&
      parsed.password === ''
    );
  } catch {
    return false;
  }
}
