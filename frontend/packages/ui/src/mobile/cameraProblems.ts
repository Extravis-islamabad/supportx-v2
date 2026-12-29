import type { LabelKey } from '@supportx/labels';

/**
 * No camera API at all: an http page, or an https one whose certificate the phone does not trust
 * (the browser then withholds the camera). Typing the tag always works.
 */
export function cameraBlocked(): boolean {
  return (
    !window.isSecureContext || (navigator.mediaDevices as MediaDevices | undefined) === undefined
  );
}

/** Why the camera could not start, as the person can act on it; each ends in "type the code" (BID-022: the same field reads tags, serials and order numbers). */
export function problemOf(error: unknown): LabelKey {
  const name = error instanceof DOMException ? error.name : '';
  if (name === 'NotAllowedError' || name === 'SecurityError') return 'scan.camera_refused';
  if (name === 'NotFoundError' || name === 'OverconstrainedError') return 'scan.camera_missing';
  return 'scan.camera_unavailable';
}
