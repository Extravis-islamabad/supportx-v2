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
 * it says why and to type the code (a lazy chunk; asked for only on tap).
 *
 * `keepAfterScan` makes it a page's one find field (VMQA-67, the receive list): the text stays
 * after Enter and every keystroke reaches `onType`, so the same field filters as you type and
 * opens on a scan; it then has a clear button.
 */
export function ScanField({
  onScan,
  label,
  autoFocus = false,
  testId = 'scan-field',
  placeholder,
  keepAfterScan = false,
  onType,
}: {
  onScan: (code: string) => void;
  /** What is scanned ("Serial number", "Purchase order number"): the field's name. */
  label: string;
  autoFocus?: boolean;
  testId?: string;
  /** What to type here, when it is more than "scan or type, then press Enter". */
  placeholder?: string;
  /** Keep the text after a scan (a find field), instead of clearing it for the next one. */
  keepAfterScan?: boolean;
  /** Every change of the text, typed or cleared (a find field's filter). */
  onType?: (text: string) => void;
}) {
  const t = useLabel();
  const [text, setText] = useState('');
  const [camera, setCamera] = useState(false);
  const field = useRef<InputRef>(null);
  const take = (raw: string) => {
    const code = raw.trim();
    if (code === '') return;
    onScan(code);
    setText(keepAfterScan ? code : ''); // a find field shows what it found (a camera scan too)
    field.current?.focus(); // ready for the next scan
  };
  return (
    <Flex vertical gap={8}>
      <Flex gap={8}>
        <Input
          ref={field}
          size="large"
          prefix={<ScanOutlined aria-hidden />}
          placeholder={placeholder ?? t('scan.placeholder')}
          aria-label={label}
          value={text}
          autoFocus={autoFocus}
          autoComplete="off"
          enterKeyHint="done"
          allowClear={keepAfterScan}
          onChange={(event) => {
            setText(event.target.value);
            onType?.(event.target.value);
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
