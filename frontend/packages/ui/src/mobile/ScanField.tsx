import { CameraOutlined, ScanOutlined } from '@ant-design/icons';
import { Button, Flex, Input, type InputRef } from 'antd';
import { lazy, Suspense, useRef, useState } from 'react';

import { useLabel } from '../appearance';

// The camera reader is its own chunk: never in any first load, only once someone taps it.
const CameraScanner = lazy(() => import('./CameraScanner'));

/**
 * One field for a scanned code (mobile receiving and lookup, Annexure B items 22 and 33).
 * A handheld barcode scanner types like a keyboard and presses Enter: that ends one scan
 * (`onScan`), and the field clears for the next, so a run of serials needs no tapping. Typing a
 * code and pressing Enter does the same. The camera button is always there: the browser's own
 * reader where it has one, else the bundled ZXing reader (iPhone); when the camera can't start,
 * it says why and to type the tag (a lazy chunk; asked for only on tap).
 */
export function ScanField({
  onScan,
  label,
  autoFocus = false,
  testId = 'scan-field',
}: {
  onScan: (code: string) => void;
  /** What is scanned ("Serial number", "Purchase order number"): the field's name. */
  label: string;
  autoFocus?: boolean;
  testId?: string;
}) {
  const t = useLabel();
  const [text, setText] = useState('');
  const [camera, setCamera] = useState(false);
  const field = useRef<InputRef>(null);
  const take = (raw: string) => {
    const code = raw.trim();
    if (code === '') return;
    onScan(code);
    setText('');
    field.current?.focus(); // ready for the next scan
  };
  return (
    <Flex vertical gap={8}>
      <Flex gap={8}>
        <Input
          ref={field}
          size="large"
          prefix={<ScanOutlined aria-hidden />}
          placeholder={t('scan.placeholder')}
          aria-label={label}
          value={text}
          autoFocus={autoFocus}
          autoComplete="off"
          enterKeyHint="done"
          onChange={(event) => {
            setText(event.target.value);
          }}
          onPressEnter={() => {
            take(text);
          }}
          data-testid={testId}
        />
        <Button
          size="large"
          icon={<CameraOutlined />}
          aria-label={t('scan.camera')}
          aria-expanded={camera}
          onClick={() => {
            setCamera((open) => !open);
          }}
          data-testid={`${testId}-camera`}
        />
      </Flex>
      {camera && (
        <Suspense fallback={null}>
          <CameraScanner
            onCode={(code) => {
              take(code);
            }}
            onClose={() => {
              setCamera(false);
            }}
          />
        </Suspense>
      )}
    </Flex>
  );
}
