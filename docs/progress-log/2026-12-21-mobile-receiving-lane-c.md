### 2026-12-21 — Mobile receiving, a phone page in the console (Annexure B item 22, lane C)

A storekeeper receives a delivery on a phone: the console's `/purchasing/receive`, phone-first,
in the shared design system. A web page, not a native app, so it works air-gapped (Haider 12-21).

- **To receive:** the orders waiting for goods, a search by number or title, and one field to
  scan or type a PO number. It takes a handheld scanner's keystrokes ending in Enter, or the
  camera.
- **Receive one order:** one card per open line, with:
  - a count stepper and an "In this delivery" switch;
  - serials filled in the order they're scanned;
  - the receiving site (the delivery site by default) and a note.
  One Idempotency-Key per delivery: a retry, after a network error or a fixed line, reuses it,
  so goods are never taken in twice. A 4xx rolls the key back on the server, so a corrected
  resend runs.
- **Result:** the receipt (RCV-n) and what was made: assets with tags and serials, licences,
  stock.
- **Errors:** shown beside their line; "you approved it" as a notice; a lost race refetches.
- **Live:** the existing purchase-order channels.
- **Data:** `receiving.ts` reads today's endpoints. It switches to lane B's receive-only
  endpoints (B3-3) when they land; until then a storekeeper also needs `purchase_orders.view`.
- **Lane B's receive dialog** now shares `receiveDraft.ts` with the page (its test IDs and
  tests unchanged).
- **The camera scanner** (Haider's conditions, each proven):
  - `barcode-detector` 3.2.5 and `zxing-wasm` 3.1.8, exact pins, both published 2026-11-24
    (over two weeks old);
  - the browser's own reader where there is one, else ZXing's WebAssembly, always from our own
    origin, never a CDN. The web image's build fails unless the console emits exactly one
    reader file, byte for byte the package's;
  - e2e: on a 390 px phone with every other origin blocked, a fake camera's Code 128 of the PO
    number opens the order and it is received;
  - the CSP adds only `'wasm-unsafe-eval'`, and the camera is the console's only (#1020);
  - no camera, refused, or an untrusted certificate: "type the tag", and typing still works
    (unit and e2e);
  - the SBOM: `deploy/sbom/web-bundled.cdx.json` names both packages and the zxing-cpp engine
    inside the WebAssembly (Apache-2.0). cluster.yml merges it into the web image's SBOM and
    fails if any is missing, and a unit test keeps it equal to what is installed.
- Follow-ups: PLAT-SBOM-WEB (lane B, after the demo: the web image's SBOM lists none of the
  bundled JS libraries). The real iPhone (Safari) and Android (Chrome) screenshots are with
  Haider; they gate ready.
