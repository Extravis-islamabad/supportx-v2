/**
 * A Code 128 (code set B) barcode as a fake camera's video, for the phone receiving journey
 * (purchasing-receive-phone.spec.ts): Chromium's `--use-file-for-fake-video-capture` plays a Y4M
 * file as the camera, so the app's own reader sees a real barcode, with no image library.
 *
 * Plain TypeScript the Node test runner can load as is (barcode.test.ts): no enums, no imports
 * without an extension.
 */
import { writeFileSync } from 'node:fs';

/**
 * The 107 Code 128 symbols as bar/space widths in modules (bar first), by value: 0..102 data,
 * 103..105 start A/B/C, 106 the stop (with its final two-module bar). Every symbol is 11 modules
 * wide, the stop 13; the bars of a symbol always add up to an even number (barcode.test.ts).
 */
// One row of nine symbols per line, to read against the published table.
// prettier-ignore
export const CODE128_PATTERNS: readonly string[] = [
  '212222', '222122', '222221', '121223', '121322', '131222', '122213', '122312', '132212',
  '221213', '221312', '231212', '112232', '122132', '122231', '113222', '123122', '123221',
  '223211', '221132', '221231', '213212', '223112', '312131', '311222', '321122', '321221',
  '312212', '322112', '322211', '212123', '212321', '232121', '111323', '131123', '131321',
  '112313', '132113', '132311', '211313', '231113', '231311', '112133', '112331', '132131',
  '113123', '113321', '133121', '313121', '211331', '231131', '213113', '213311', '213131',
  '311123', '311321', '331121', '312113', '312311', '332111', '314111', '221411', '431111',
  '111224', '111422', '121124', '121421', '141122', '141221', '112214', '112412', '122114',
  '122411', '142112', '142211', '241211', '221114', '413111', '241112', '134111', '111242',
  '121142', '121241', '114212', '124112', '124211', '411212', '421112', '421211', '212141',
  '214121', '412121', '111143', '111341', '131141', '114113', '114311', '411113', '411311',
  '113141', '114131', '311141', '411131', '211412', '211214', '211232', '2331112',
];

const START_B = 104;
const STOP = 106;

/** The symbol values of `text` in code set B: start, data, checksum, stop. */
export function code128BValues(text: string): number[] {
  const data = Array.from(text, (char) => {
    const code = char.charCodeAt(0);
    if (char.length !== 1 || code < 32 || code > 127) {
      throw new Error(`Code 128-B cannot encode ${JSON.stringify(char)}`);
    }
    return code - 32;
  });
  const sum = data.reduce((total, value, i) => total + (i + 1) * value, START_B);
  return [START_B, ...data, sum % 103, STOP];
}

/** The barcode as modules, left to right: true = bar. No quiet zone. */
export function code128BModules(text: string): boolean[] {
  const modules: boolean[] = [];
  for (const value of code128BValues(text)) {
    const pattern = CODE128_PATTERNS[value];
    if (pattern === undefined) throw new Error(`no Code 128 symbol ${String(value)}`);
    Array.from(pattern).forEach((width, i) => {
      for (let n = 0; n < Number(width); n += 1) modules.push(i % 2 === 0);
    });
  }
  return modules;
}

const WIDTH = 640;
const HEIGHT = 480;
const QUIET_MODULES = 12; // the standard asks for at least 10 on each side
const BLACK = 16; // studio-range luma, as a camera gives it
const WHITE = 235;

/** One 4:2:0 frame (Y, then U and V at grey) with the barcode across the middle. */
export function barcodeFrame(text: string): Buffer {
  const modules = code128BModules(text);
  const px = Math.min(4, Math.floor(WIDTH / (modules.length + 2 * QUIET_MODULES)));
  if (px < 2) throw new Error(`${text} is too long for a ${String(WIDTH)} px frame`);
  const left = Math.floor((WIDTH - modules.length * px) / 2);
  const top = Math.floor(HEIGHT / 6);
  const bottom = HEIGHT - top;
  const luma = Buffer.alloc(WIDTH * HEIGHT, WHITE);
  for (let y = top; y < bottom; y += 1) {
    modules.forEach((bar, m) => {
      if (bar) luma.fill(BLACK, y * WIDTH + left + m * px, y * WIDTH + left + (m + 1) * px);
    });
  }
  const chroma = Buffer.alloc((WIDTH / 2) * (HEIGHT / 2), 128);
  return Buffer.concat([luma, chroma, chroma]);
}

/** Write `frames` frames of the barcode of `text` as a Y4M video at `path`. */
export function writeBarcodeY4m(path: string, text: string, frames = 15): void {
  const header = Buffer.from(
    `YUV4MPEG2 W${String(WIDTH)} H${String(HEIGHT)} F30:1 Ip A1:1 C420jpeg\n`,
  );
  const frame = Buffer.concat([Buffer.from('FRAME\n'), barcodeFrame(text)]);
  writeFileSync(path, Buffer.concat([header, ...Array.from({ length: frames }, () => frame)]));
}

/**
 * Write `frames` frames of an image as a Y4M video at `path`: `luma` is WIDTH x HEIGHT bytes of
 * grey (0 black .. 255 white), e.g. the receiving sheet's own QR code drawn in a browser canvas
 * (item 22, 4a). Mapped to the studio range a camera gives.
 */
export function writeLumaY4m(path: string, luma: Uint8Array, frames = 15): void {
  if (luma.length !== WIDTH * HEIGHT) {
    throw new Error(`a frame is ${String(WIDTH)}x${String(HEIGHT)} bytes of luma`);
  }
  const studio = Buffer.from(luma.map((v) => Math.round(BLACK + (v / 255) * (WHITE - BLACK))));
  const chroma = Buffer.alloc((WIDTH / 2) * (HEIGHT / 2), 128);
  const header = Buffer.from(
    `YUV4MPEG2 W${String(WIDTH)} H${String(HEIGHT)} F30:1 Ip A1:1 C420jpeg\n`,
  );
  const frame = Buffer.concat([Buffer.from('FRAME\n'), studio, chroma, chroma]);
  writeFileSync(path, Buffer.concat([header, ...Array.from({ length: frames }, () => frame)]));
}

/** The video frame size, for code that draws a frame elsewhere. */
export const FRAME = { width: WIDTH, height: HEIGHT } as const;
