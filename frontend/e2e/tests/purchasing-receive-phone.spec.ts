import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

import { chromium, expect, test, type Page } from '@playwright/test';

import { CONSOLE_URL, keycloakUrl } from '../stack';
import { FRAME, writeBarcodeY4m, writeLumaY4m } from './barcode';
import { expectAccessible, signInAs } from './helpers';

/**
 * Receiving on a phone (Annexure B item 22, /purchasing/receive), the product owner's camera
 * conditions (12-21):
 * (a) the barcode reader's WASM comes from our own server, and a scan works with every request
 *     to anywhere else blocked (air-gapped installs);
 * (c) when the camera is refused, the page says to type the code, and typing still works.
 *
 * The camera is Chromium's fake one playing a Y4M video of a Code 128 barcode of the order's
 * number, made at test time (barcode.ts). Suite data only: a fresh vendor, software title and
 * ordered purchase order through the public API, as in purchasing-receive.spec.ts.
 */

const LIVE = { timeout: 5_000 };
// The first scan loads the reader's chunk and its WASM (a few MB through the dev server) and then
// reads a few frames a second: well above the 5 s default on a busy CI runner.
const SCAN = { timeout: 30_000 };
const PHONE = { width: 390, height: 844 };

interface Me {
  csrf_token: string;
}

async function post(page: Page, path: string, data: object, ifMatch?: string) {
  const me = (await (await page.request.get('/api/v1/auth/me')).json()) as Me;
  const made = await page.request.post(`/api/v1${path}`, {
    data,
    headers: {
      'X-CSRF-Token': me.csrf_token,
      'Idempotency-Key': crypto.randomUUID(),
      ...(ifMatch === undefined ? {} : { 'If-Match': ifMatch }),
    },
  });
  expect(made.status(), await made.text()).toBeLessThan(300);
  return { body: (await made.json()) as Record<string, unknown>, etag: made.headers().etag };
}

/** An ordered purchase order for 5 seats of a fresh software title: its ID and number. */
async function orderedSoftware(page: Page, stamp: string) {
  const vendor = await post(page, '/procurement/vendors', { name: `E2E Scan vendor ${stamp}` });
  const title = await post(page, '/software/titles', { name: `E2E Scan title ${stamp}` });
  const order = await post(page, '/procurement/purchase-orders', {
    title: `E2E scanned delivery ${stamp}`,
    vendor_id: vendor.body.id,
    lines: [
      {
        kind: 'software',
        item_text: `E2E scanned seats ${stamp}`,
        product_id: title.body.id,
        quantity: 5,
        unit_cost: '100',
      },
    ],
  });
  const id = String(order.body.id);
  const submitted = await post(page, `/procurement/purchase-orders/${id}/submit`, {}, order.etag);
  await post(page, `/procurement/purchase-orders/${id}/mark_ordered`, {}, submitted.etag);
  // The number as it stands once ordered (it may be given at submit, PO numbering settings).
  const read = await page.request.get(`/api/v1/procurement/purchase-orders/${id}`);
  expect(read.status(), await read.text()).toBe(200);
  const displayId = String(((await read.json()) as { display_id: unknown }).display_id);
  expect(displayId).not.toBe('');
  return { id, displayId };
}

test('on a phone, with the network to anywhere else blocked, a scanned PO number opens the order and it is received', async ({
  browser,
}) => {
  test.setTimeout(180_000);
  const stamp = String(Date.now());
  // Our own origins only: the console (UI, BFF API and the realtime gateway share it, D-009) and
  // the identity provider the sign-in goes through (its own port on Compose, /auth on a cluster).
  const allowed = new Set([new URL(CONSOLE_URL).origin, new URL(keycloakUrl()).origin]);
  const blocked: string[] = [];
  const wasm: string[] = [];

  // The PO number is known only once the order exists, and Chromium takes the camera's video at
  // launch: the order first (in the suite's own browser), then the video, then the phone browser.
  const setup = await browser.newContext();
  let order: { id: string; displayId: string };
  try {
    const page = await setup.newPage();
    await signInAs(page, 'admin', '/purchasing/receive');
    order = await orderedSoftware(page, stamp);
  } finally {
    await setup.close();
  }
  const dir = mkdtempSync(join(tmpdir(), 'supportx-scan-'));
  const video = join(dir, 'barcode.y4m');
  writeBarcodeY4m(video, order.displayId);
  const phone = await chromium
    .launch({
      args: [
        '--use-fake-device-for-media-stream',
        '--use-fake-ui-for-media-stream',
        `--use-file-for-fake-video-capture=${video}`,
      ],
    })
    .catch((error: unknown) => {
      rmSync(dir, { recursive: true, force: true }); // no browser, so no finally below to clean up
      throw error;
    });
  try {
    const context = await phone.newContext({
      baseURL: CONSOLE_URL,
      viewport: PHONE,
      permissions: ['camera'],
    });
    try {
      // The bundled ZXing reader even where this Chromium has its own BarcodeDetector: the WASM
      // path is what an iPhone uses and what condition (a) is about.
      await context.addInitScript(() => {
        Reflect.deleteProperty(window, 'BarcodeDetector');
      });
      await context.route('**/*', async (route) => {
        const url = route.request().url();
        if (allowed.has(new URL(url).origin)) {
          await route.continue();
        } else {
          blocked.push(url);
          await route.abort('blockedbyclient');
        }
      });
      context.on('request', (request) => {
        if (/zxing_reader[^/]*\.wasm/.test(request.url())) wasm.push(request.url());
      });

      const page = await context.newPage();
      await signInAs(page, 'admin', '/purchasing/receive');
      await expect(page.locator('html')).toHaveAttribute('data-realtime-status', 'connected', LIVE);

      await page.getByTestId('receive-scan-order-camera').click();
      await expect(page.getByTestId('camera-scanner')).toBeVisible();
      await expect(page.getByTestId('camera-scanner-problem')).toHaveCount(0);

      // The reader finds the number in the video and the order opens on its own.
      await expect(page).toHaveURL(new RegExp(`/purchasing/receive/${order.id}$`), SCAN);
      const form = page.getByTestId('receive-order');
      await expect(form.getByRole('heading', { level: 3 })).toHaveText(order.displayId);

      await page.getByTestId('receive-submit').click();
      await expect(page.getByTestId('receive-result')).toBeVisible();
      await expect(page.getByTestId('receive-result-title')).toContainText(/RCV-\S+/);

      // Condition (a): the WASM came from our server, and nothing it needed was blocked.
      expect(wasm.length, 'the ZXing WASM was fetched').toBeGreaterThan(0);
      for (const url of wasm) expect(new URL(url).origin).toBe(new URL(CONSOLE_URL).origin);
      expect(blocked.filter((url) => /\.wasm(\?|$)/.test(url))).toEqual([]);
      if (blocked.length > 0) {
        test.info().annotations.push({ type: 'blocked', description: blocked.join('\n') });
      }
    } finally {
      await context.close();
    }
  } finally {
    await phone.close();
    rmSync(dir, { recursive: true, force: true });
  }
});

/** The receiving sheet's own QR code (item 22, 4b) drawn as a camera frame: grey bytes. */
async function sheetQrFrame(page: Page, orderId: string): Promise<Uint8Array> {
  const codes = await page.request.get(`/api/v1/procurement/receivable-orders/${orderId}/codes`);
  expect(codes.status(), await codes.text()).toBe(200);
  const { qr } = (await codes.json()) as { qr: string };
  const pixels = await page.evaluate(
    async ({ src, width, height }) => {
      const image = new Image();
      image.src = src;
      await image.decode();
      const canvas = document.createElement('canvas');
      canvas.width = width;
      canvas.height = height;
      const g = canvas.getContext('2d');
      if (g === null) throw new Error('no canvas');
      g.fillStyle = '#fff';
      g.fillRect(0, 0, width, height);
      const side = Math.floor(height * 0.8);
      g.imageSmoothingEnabled = false;
      g.drawImage(image, (width - side) / 2, (height - side) / 2, side, side);
      const rgba = g.getImageData(0, 0, width, height).data;
      const grey: number[] = [];
      for (let i = 0; i < rgba.length; i += 4) {
        grey.push(
          Math.round(
            0.299 * (rgba[i] ?? 255) + 0.587 * (rgba[i + 1] ?? 255) + 0.114 * (rgba[i + 2] ?? 255),
          ),
        );
      }
      return grey;
    },
    { src: qr, width: FRAME.width, height: FRAME.height },
  );
  return Uint8Array.from(pixels);
}

test("item 22 (4a): the receiving sheet's own QR code opens the order on the phone", async ({
  browser,
}) => {
  test.setTimeout(180_000);
  const stamp = String(Date.now());
  // The order and its sheet's QR code first (in the suite's browser), then the phone's camera.
  const setup = await browser.newContext({ baseURL: CONSOLE_URL });
  let order: { id: string; displayId: string };
  let frame: Uint8Array;
  try {
    const page = await setup.newPage();
    await signInAs(page, 'admin', '/purchasing/receive');
    order = await orderedSoftware(page, stamp);
    frame = await sheetQrFrame(page, order.id);
  } finally {
    await setup.close();
  }
  const dir = mkdtempSync(join(tmpdir(), 'supportx-qr-'));
  const video = join(dir, 'qr.y4m');
  writeLumaY4m(video, frame);
  const phone = await chromium
    .launch({
      args: [
        '--use-fake-device-for-media-stream',
        '--use-fake-ui-for-media-stream',
        `--use-file-for-fake-video-capture=${video}`,
      ],
    })
    .catch((error: unknown) => {
      rmSync(dir, { recursive: true, force: true });
      throw error;
    });
  try {
    const context = await phone.newContext({
      baseURL: CONSOLE_URL,
      viewport: { width: 412, height: 915 }, // an Android-sized phone; the Code 128 test is 390
      permissions: ['camera'],
    });
    try {
      // The bundled ZXing reader, as on an iPhone: the QR path through the WASM.
      await context.addInitScript(() => {
        Reflect.deleteProperty(window, 'BarcodeDetector');
      });
      const page = await context.newPage();
      await signInAs(page, 'admin', '/purchasing/receive');
      await page.getByTestId('receive-scan-order-camera').click();
      await expect(page.getByTestId('camera-scanner')).toBeVisible();
      await expect(page).toHaveURL(new RegExp(`/purchasing/receive/${order.id}$`), SCAN);
      await expect(page.getByTestId('receive-order').getByRole('heading', { level: 3 })).toHaveText(
        order.displayId,
      );
    } finally {
      await context.close();
    }
  } finally {
    await phone.close();
    rmSync(dir, { recursive: true, force: true });
  }
});

test('a refused camera says to type the code, and typing still works', async ({ browser }) => {
  test.setTimeout(120_000);
  const stamp = String(Date.now());
  // No camera permission: headless Chromium refuses the camera (or finds none) without asking.
  const context = await browser.newContext({ viewport: PHONE, permissions: [] });
  try {
    const page = await context.newPage();
    await signInAs(page, 'admin', '/purchasing/receive');
    const order = await orderedSoftware(page, stamp);
    await page.goto('/purchasing/receive');

    await page.getByTestId('receive-scan-order-camera').click();
    const problem = page.getByTestId('camera-scanner-problem');
    await expect(problem).toBeVisible(SCAN);
    await expect(problem).toContainText(/type the code/i);
    expect(['scan.camera_refused', 'scan.camera_unavailable', 'scan.camera_missing']).toContain(
      await problem.getAttribute('data-problem'),
    );

    // Typing the number (as a handheld scanner would) still opens the order.
    const field = page.getByTestId('receive-scan-order');
    await field.fill(order.displayId);
    await field.press('Enter');
    await expect(page).toHaveURL(new RegExp(`/purchasing/receive/${order.id}$`));
    await expect(page.getByTestId('receive-order').getByRole('heading', { level: 3 })).toHaveText(
      order.displayId,
    );
  } finally {
    await context.close();
  }
});

test('item 22: in Arabic on a phone, the receive list, the order and its sheet are mirrored and accessible', async ({
  browser,
}) => {
  test.setTimeout(120_000);
  const stamp = String(Date.now());
  const context = await browser.newContext({ baseURL: CONSOLE_URL, viewport: PHONE });
  const page = await context.newPage();
  await signInAs(page, 'admin', '/purchasing/receive');
  const order = await orderedSoftware(page, stamp);
  const me = (await (await page.request.get('/api/v1/auth/me')).json()) as Me & {
    user: { id: string };
  };
  const path = `/api/v1/users/${me.user.id}`;
  const language = async (ui_locale: string | null) => {
    const current = (await (await page.request.get(path)).json()) as { version: number };
    const saved = await page.request.patch(path, {
      data: { ui_locale },
      headers: { 'If-Match': `"${String(current.version)}"`, 'X-CSRF-Token': me.csrf_token },
    });
    expect(saved.status(), await saved.text()).toBe(200);
  };
  await language('ar');
  try {
    await page.goto('/purchasing/receive');
    await expect(page.locator('html')).toHaveAttribute('dir', 'rtl');
    await expect(page.getByTestId('receive-order-card').first()).toBeVisible();
    await expectAccessible(page, 'receive list (ar, 390 px)');

    await page.goto(`/purchasing/receive/${order.id}`);
    await expect(page.getByTestId('receive-order')).toBeVisible();
    await expectAccessible(page, 'receive order (ar, 390 px)');

    await page.goto(`/purchasing/receive/${order.id}/sheet`);
    const sheet = page.getByTestId('receiving-sheet');
    await expect(sheet).toBeVisible();
    await expect(sheet.getByTestId('receiving-sheet-number')).toHaveText(order.displayId);
    // The codes are images (never markup), loaded from data: URIs, and the page never scrolls
    // sideways at phone width.
    await expect(sheet.getByTestId('receiving-sheet-qr')).toHaveAttribute(
      'src',
      /^data:image\/svg/,
    );
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1),
    ).toBe(true);
    await expectAccessible(page, 'receiving sheet (ar, 390 px)');
  } finally {
    await language(null);
    await context.close();
  }
});
