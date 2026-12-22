// Every package that type-checks this file (forms, portal, console...) needs the `?url` module
// type, so it is referenced here rather than left for each package's own includes.
// eslint-disable-next-line @typescript-eslint/triple-slash-reference -- an ambient `*.wasm?url` type; an import would be a bare side-effect import, which the package forbids (sideEffects: false)
/// <reference path="./wasm-url.d.ts" />
import { BarcodeDetector as Ponyfill, prepareZXingModule } from 'barcode-detector/ponyfill';
// Our own copy of the reader, emitted into the build (never the CDN the library defaults to:
// air-gapped installs, Haider 12-21). Vite gives its URL on this server.
import readerWasm from 'zxing-wasm/reader/zxing_reader.wasm?url';

/** What reads a code from a video frame (the browser's, or ZXing's). */
export interface BarcodeReader {
  detect: (source: HTMLVideoElement) => Promise<{ rawValue: string }[]>;
}
type ReaderClass = new () => BarcodeReader;

let prepared = false;

/** Where ZXing finds its files: the WASM always from this server, never its default CDN. */
export function locateReaderFile(path: string, prefix: string): string {
  return path.endsWith('.wasm') ? readerWasm : prefix + path;
}

/**
 * The browser's own BarcodeDetector where it has one (Chrome on Android), else the ZXing
 * ponyfill (Safari on iPhone) reading the bundled WASM from this server. Loaded only inside the
 * camera's lazy chunk.
 */
export function readerClass(): ReaderClass {
  const native = (window as unknown as { BarcodeDetector?: ReaderClass }).BarcodeDetector;
  if (native !== undefined) return native;
  if (!prepared) {
    prepareZXingModule({ overrides: { locateFile: locateReaderFile } });
    prepared = true;
  }
  return Ponyfill;
}

/** The URL the WASM is served from (tests check it is ours). */
export const READER_WASM_URL = readerWasm;
