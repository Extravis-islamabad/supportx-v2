import { lazy, Suspense } from 'react';

// Its own chunk, as ScanField's: never in a first load, only once someone opens the camera.
const CameraScanner = lazy(() => import('./CameraScanner'));

/**
 * The camera reader alone, for a screen that keeps its own code field (the audit's scan box,
 * BID-033): each code read goes to `onCode`, one after another, until closed. It says why when
 * the camera can't start (an http page, a refusal, no camera), so typing stays the way in.
 */
export function ScanCamera({
  open,
  onCode,
  onClose,
}: {
  open: boolean;
  onCode: (code: string) => void;
  onClose: () => void;
}) {
  if (!open) return null;
  return (
    <Suspense fallback={null}>
      <CameraScanner onCode={onCode} onClose={onClose} />
    </Suspense>
  );
}
