### 2026-12-21 — Web headers for the mobile scanner: console camera, WASM only (lane C)

Mobile receiving's scanner (Annexure B item 22) could not work on any deployed stack: the web
image's nginx turned the camera off for every page (`Permissions-Policy: camera=()`) and its CSP
(`script-src 'self'`) stopped WebAssembly, which the bundled barcode reader needs on phones
without a built-in one (iPhone). Dev (Vite) sends neither header, so it never showed there.

- **Camera, the console's only.** A `$uri` map (nginx's decoded path, so `/%70ortal/` is the
  portal too; lane B's review): the console's pages send
  `camera=(self)`, the portal's (`/portal`, `/portal/…`) keep `camera=()`. Microphone and
  location stay off everywhere. `self` allows no frame and no other origin.
- **WASM, never eval.** `script-src 'self' 'wasm-unsafe-eval'` exactly; never `'unsafe-eval'`
  (Haider 12-21). `connect-src 'self'` is unchanged, so no CDN's WASM can load either.
- **Tests** (backend/tests/test_web_headers.py): script-src pinned exactly in every policy,
  `'unsafe-eval'` absent, connect-src same-origin; the map's portal pattern matched against
  portal and console paths; the portal keeps `camera=()`; a location with headers of its own
  must send the same mapped policy (nginx drops the server's headers there).
- Checked on the pinned nginx image (throwaway container): `/` and `/purchasing/receive` send
  `camera=(self)`; `/portal`, `/portal/`, `/portal/requests/1` and `/portal?x=1` send
  `camera=()`; the CSP carries `'wasm-unsafe-eval'`.
- Lane B (deploy security headers) asked for this PR and reviews it (blocking). Needed before
  mobile receiving's QA on 7 Jan.
