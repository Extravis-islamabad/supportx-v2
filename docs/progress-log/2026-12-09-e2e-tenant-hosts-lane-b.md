### 2026-12-09 — e2e: the dev tenants' addresses always resolve in the Playwright container (lane B)

- **Why:** the coordinator's 12-06 watch rule triggered. `tests/tenant-branding.spec.ts:71` failed
  twice with `apiRequestContext.get: getaddrinfo ENOTFOUND demo.localhost`: run 47636626202 (#744,
  12-06) and run 48342218081, job 148441211747 (#861's ready run, 12-09).
- **Cause:**
  - Playwright runs in its image with `--network host`, but the image has its own /etc/hosts.
  - Node's getaddrinfo there has no `*.localhost` rule, so it asked the runner's upstream DNS,
    which now and then answered NXDOMAIN.
  - Chromium resolves `*.localhost` itself, so only the spec's Node API requests failed (about
    190 ms, both tries).
  - The same runner image passed and failed, so it is intermittent, not the image.
  - The `ECONNREFUSED 127.0.0.1:8000` lines in that log are Vite's start-up proxy errors (16:05,
    before the API was up), not part of the failure.
- **Fix:** in `.github/actions/playwright-in-image/run.sh`, used by every e2e job (stack smoke,
  sign-in, visual matrix, cluster):
  - `demo.localhost`, `other.localhost` and `showcase.localhost` are always `--add-host`
    `127.0.0.1`, besides any `add-hosts` input;
  - inside the same container, before Playwright starts, `getent hosts` checks each one and fails
    with `::error::<name> does not resolve in the Playwright container` if one doesn't resolve.
- **Checked locally:** the same `docker run` shape with ubuntu:24.04. The defaults resolve and the
  arguments pass unchanged (spaces, `|`); a host left out fails with the error and exit 1.
  ShellCheck found nothing.
