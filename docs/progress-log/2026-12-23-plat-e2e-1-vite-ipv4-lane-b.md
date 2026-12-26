### 2026-12-23 — PLAT-e2e-1: CI's dev servers listen on 127.0.0.1, proven before Playwright (lane B)

The coordinator's PLAT-e2e-1. In Stack smoke e2e shard 2/3, `tenant-branding.spec.ts:71` failed in about 100 ms, both tries, with `apiRequestContext.get: connect ECONNREFUSED 127.0.0.1:5173`. This happened on run 51128979138 (job 157894520717, #1050, 12-22) and again on #1070 (12-23: run 51364880310, attempt 1 job 158694723607 refused in 138 and 206 ms, the shard's only failure; attempt 2 job 158723267484 passed it in 31.4 s on another runner).

**Evidence: not a start-up problem and not a crash.**
- The start step already waited for HTTP 200 from `localhost:5173` and `:5174` before Playwright.
- In both failing jobs the `workflows.spec.ts` journeys that ran next passed, and in the 12-22 job `workflows.spec.ts:254` passed against `localhost:5173` 30 seconds after the refusal. The shard ended 52 passed and 2 failed.
- The failure diagnostics found no warnings or errors in `console.log` or `portal.log`.
- On passing runs (51300785996, 51332617319) the same test takes about 30 s on the same runner image (ubuntu-24.04 20261129.29.1).

**Cause.** The console's and portal's Vite configs set no host. Vite then binds to whatever `localhost` resolves to first, and on some machines that is ::1 alone.
- Reproduced on macOS on a throwaway port: Vite listened on `[::1]` only, `127.0.0.1` was refused and `::1` answered 200. With `--host 127.0.0.1` it listened on IPv4.
- `localhost` hid the gap, because curl, Chromium and Node try both families.
- The Playwright container pins `demo.localhost` to 127.0.0.1 (`playwright-in-image/run.sh`, `--add-host`). So only the tenant-address journey hit the refusal.

**Changed (CI only; the apps' Vite configs and developer stacks are untouched).**
- Every CI start of the console and the portal passes `--host 127.0.0.1`. That covers both Stack smoke jobs, Sign-in and the visual matrix.
- `deploy/scripts/ci-vite-ready.sh` replaces the four `localhost` readiness loops.
  - It waits for `/api/v1/ready` on `127.0.0.1:5173`, `127.0.0.1:5174` and `demo.localhost:5173` resolved to 127.0.0.1 (`curl --resolve`), the address the container uses.
  - Otherwise it fails the step with an error, never a warning, after printing what listens on the two ports, Vite's address lines and the servers' warnings. All logs go through `ci-log-lines.sh`; the job logs are public.
- The visual matrix's "API still up" check asks `127.0.0.1:5174`.

**Tests.** `tests/test_ci_vite_host.py`:
- finds every Vite start under `.github/` by pattern, not from a list, and checks the pattern isn't vacuous;
- requires each start to pin `127.0.0.1`;
- requires each file that starts Vite to run the probe before its next Playwright step, with no `localhost` readiness loop left;
- requires the probe to use the container's address and to fail the step.

The two workflow tests fail on the old workflows and pass on the new ones. The nightly k3d Playwright job reaches the cluster's ingress and starts no Vite, so the pattern finds nothing there.
