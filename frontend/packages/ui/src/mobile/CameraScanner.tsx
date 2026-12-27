import { Alert, Button, Flex } from 'antd';
import { useEffect, useRef, useState } from 'react';

import type { LabelKey } from '@supportx/labels';

import { useLabel } from '../appearance';
import { readerClass } from './barcodeReader';
import { cameraBlocked, problemOf } from './cameraProblems';

const EVERY_MS = 250; // a few reads a second: quick enough, light on a phone's battery
const SAME_CODE_MS = 1500; // the same code again this soon is the same item still in view

/**
 * The back camera, reading codes until closed (a run of serials scans one after another). Asked
 * for only when opened; stopped when closed or left. Lazy-loaded by ScanField.
 */
export default function CameraScanner({
  onCode,
  onClose,
}: {
  onCode: (code: string) => void;
  onClose: () => void;
}) {
  const t = useLabel();
  const video = useRef<HTMLVideoElement>(null);
  // No camera API at all is known at once (an http page, or a certificate the phone does not
  // trust); a refusal or a missing camera only once asked.
  const [problem, setProblem] = useState<LabelKey | null>(() =>
    cameraBlocked() ? 'scan.camera_insecure' : null,
  );
  const last = useRef<{ code: string; at: number } | null>(null);
  const report = useRef(onCode);
  useEffect(() => {
    report.current = onCode;
  }, [onCode]);

  useEffect(() => {
    if (cameraBlocked()) return undefined;
    const reader = new (readerClass())();
    let stream: MediaStream | null = null;
    let timer: number | undefined;
    let stopped = false;
    const read = async () => {
      const element = video.current;
      if (stopped || element === null || element.readyState < 2) return;
      const found = await reader.detect(element).catch(() => []);
      const code = found[0]?.rawValue.trim();
      if (code === undefined || code === '') return;
      const now = Date.now();
      if (last.current?.code === code && now - last.current.at < SAME_CODE_MS) return;
      last.current = { code, at: now };
      report.current(code);
    };
    navigator.mediaDevices
      .getUserMedia({ video: { facingMode: 'environment' }, audio: false })
      .then((media) => {
        if (stopped) {
          media.getTracks().forEach((track) => {
            track.stop();
          });
          return;
        }
        stream = media;
        if (video.current !== null) {
          video.current.srcObject = media;
          void video.current.play();
        }
        timer = window.setInterval(() => void read(), EVERY_MS);
      })
      .catch((error: unknown) => {
        setProblem(problemOf(error));
      });
    return () => {
      stopped = true;
      window.clearInterval(timer);
      stream?.getTracks().forEach((track) => {
        track.stop();
      });
    };
  }, []);

  return (
    <Flex vertical gap={8} data-testid="camera-scanner">
      {problem === null ? (
        <video
          ref={video}
          muted
          playsInline
          aria-label={t('scan.camera_view')}
          style={{ width: '100%', maxHeight: 320, objectFit: 'cover', borderRadius: 8 }}
        />
      ) : (
        <Alert
          type="warning"
          showIcon
          message={t(problem)}
          data-testid="camera-scanner-problem"
          data-problem={problem}
        />
      )}
      <Button size="large" onClick={onClose} data-testid="camera-scanner-close">
        {t('scan.camera_close')}
      </Button>
    </Flex>
  );
}
