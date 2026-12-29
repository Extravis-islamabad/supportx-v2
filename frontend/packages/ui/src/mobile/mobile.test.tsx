import { fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { AppearanceProvider } from '../AppearanceProvider';
import { locateReaderFile, READER_WASM_URL, readerClass } from './barcodeReader';
import { problemOf } from './cameraProblems';
import { QuantityStepper } from './QuantityStepper';
import { ScanField } from './ScanField';

// Mobile receiving's shared pieces (Annexure B item 22): a thumb-sized count, and one field for
// a scanned code that a handheld scanner fills like a keyboard (Enter ends the scan).

afterEach(() => {
  vi.unstubAllGlobals();
});

function Stepper({ max }: { max: number }) {
  const [value, setValue] = useState(1);
  return <QuantityStepper value={value} onChange={setValue} min={1} max={max} name="Laptops" />;
}

describe('QuantityStepper', () => {
  it('counts within its bounds; the buttons stop at the ends', () => {
    render(
      <AppearanceProvider>
        <Stepper max={2} />
      </AppearanceProvider>,
    );
    const value = () => screen.getByRole<HTMLInputElement>('spinbutton', { name: 'Laptops' }).value;
    expect(screen.getByTestId('quantity-stepper-minus')).toHaveProperty('disabled', true);
    fireEvent.click(screen.getByTestId('quantity-stepper-plus'));
    expect(value()).toBe('2');
    expect(screen.getByTestId('quantity-stepper-plus')).toHaveProperty('disabled', true);
    expect(screen.getByRole('button', { name: 'Fewer: Laptops' })).toBeDefined();
  });
});

describe('ScanField', () => {
  it('a handheld scanner: a burst of keys and Enter is one scan; the field clears for the next', () => {
    const scans: string[] = [];
    render(
      <AppearanceProvider>
        <ScanField label="Serial number" onScan={(code) => scans.push(code)} />
      </AppearanceProvider>,
    );
    const field = screen.getByRole<HTMLInputElement>('textbox', { name: 'Serial number' });
    for (const code of ['SN-0001 ', 'SN-0002']) {
      fireEvent.change(field, { target: { value: code } });
      // A scanner's Enter is a key press and release, as a keyboard's (antd holds a second
      // Enter until the first is released).
      fireEvent.keyDown(field, { key: 'Enter', code: 'Enter', keyCode: 13 });
      fireEvent.keyUp(field, { key: 'Enter', code: 'Enter', keyCode: 13 });
      expect(field.value).toBe(''); // ready for the next scan
    }
    fireEvent.keyDown(field, { key: 'Enter', code: 'Enter', keyCode: 13 }); // nothing typed
    fireEvent.keyUp(field, { key: 'Enter', code: 'Enter', keyCode: 13 });
    expect(scans).toEqual(['SN-0001', 'SN-0002']); // trimmed; an empty Enter is no scan
  });

  it('as a find field (VMQA-67): typing filters, a scan keeps its text, the clear button empties', () => {
    const scans: string[] = [];
    const typed: string[] = [];
    render(
      <AppearanceProvider>
        <ScanField
          label="Order"
          placeholder="Scan or type an order number or title"
          keepAfterScan
          onScan={(code) => scans.push(code)}
          onType={(text) => typed.push(text)}
        />
      </AppearanceProvider>,
    );
    const field = screen.getByRole<HTMLInputElement>('textbox', { name: 'Order' });
    expect(field.placeholder).toBe('Scan or type an order number or title');
    fireEvent.change(field, { target: { value: 'po-142 ' } });
    fireEvent.keyDown(field, { key: 'Enter', code: 'Enter', keyCode: 13 });
    fireEvent.keyUp(field, { key: 'Enter', code: 'Enter', keyCode: 13 });
    expect(scans).toEqual(['po-142']);
    expect(field.value).toBe('po-142'); // what it found stays shown
    const clear = field.parentElement?.querySelector('.ant-input-clear-icon');
    if (!(clear instanceof HTMLElement)) throw new Error('no clear button');
    fireEvent.click(clear);
    expect(field.value).toBe('');
    expect(typed).toEqual(['po-142 ', '']);
  });

  it('always offers the camera; it explains, and keeps typing, when the camera cannot start', async () => {
    // jsdom is not a secure context with a camera: the plain-http / untrusted-certificate case.
    render(
      <AppearanceProvider>
        <ScanField label="Serial number" onScan={() => undefined} />
      </AppearanceProvider>,
    );
    fireEvent.click(screen.getByTestId('scan-field-camera'));
    const problem = await screen.findByTestId('camera-scanner-problem');
    expect(problem.getAttribute('data-problem')).toBe('scan.camera_insecure');
    expect(problem.textContent).toMatch(/type the code/i);
    expect(screen.getByRole('textbox', { name: 'Serial number' })).toBeDefined();
  });
});

describe('the camera reader', () => {
  it('names each reason the camera could not start, each ending in typing the tag', () => {
    expect(problemOf(new DOMException('no', 'NotAllowedError'))).toBe('scan.camera_refused');
    expect(problemOf(new DOMException('no', 'NotFoundError'))).toBe('scan.camera_missing');
    expect(problemOf(new DOMException('no', 'OverconstrainedError'))).toBe('scan.camera_missing');
    expect(problemOf(new Error('anything else'))).toBe('scan.camera_unavailable');
  });

  it('loads the ZXing WASM from this server, never a CDN (air-gapped installs)', () => {
    const url = locateReaderFile('zxing_reader.wasm', 'https://fastly.jsdelivr.net/npm/x/');
    expect(url).toBe(READER_WASM_URL);
    expect(url).not.toMatch(/^[a-z]+:\/\//i); // a path on our own origin
    expect(url).toMatch(/zxing_reader.*\.wasm/);
    // Anything else keeps the prefix Emscripten gave (none is fetched for the reader today).
    expect(locateReaderFile('other.data', '/assets/')).toBe('/assets/other.data');
  });

  it("uses the browser's own reader where there is one, else the bundled one", () => {
    class Native {
      detect() {
        return Promise.resolve([]);
      }
    }
    vi.stubGlobal('BarcodeDetector', Native);
    expect(readerClass()).toBe(Native);
    vi.unstubAllGlobals();
    expect(readerClass()).not.toBe(Native);
  });
});
