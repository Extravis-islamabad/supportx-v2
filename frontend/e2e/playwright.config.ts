import { defineConfig, devices } from '@playwright/test';

/**
 * Runs against an already running dev stack: `make dev-up`, `make backend-dev`, the event workers
 * (`make worker-relay worker-consumers`, needed for plan changes to reach the API's cache) and the
 * console dev server. CI starts them in .github/workflows/stack-smoke.yml.
 * global-setup creates the suite's own Keycloak users and fixture rows; global-teardown removes
 * the fixture rows and restores the dev plan the read-only test changes.
 */
export default defineConfig({
  testDir: './tests',
  globalSetup: './global-setup.ts',
  globalTeardown: './global-teardown.ts',
  timeout: 90_000,
  // A whole-run limit set by the CI job (minutes), below its own step limit, so Playwright still
  // prints every failure and writes its HTML report: a step killed mid-run leaves neither.
  globalTimeout: Number(process.env.E2E_GLOBAL_TIMEOUT_MINUTES ?? 0) * 60_000,
  // One worker: tests share the dev stack's Keycloak, users and plans.
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: process.env.SUPPORTX_CONSOLE_URL ?? 'http://localhost:5173',
    // The repo is public and CI's reports are artifacts anyone signed in can download: a trace
    // or video holds what was typed (test passwords) and the session cookies. Locally a failure
    // keeps its trace; CI keeps only the HTML report and screenshots (Haider, 12-25).
    trace: process.env.CI ? 'off' : 'retain-on-failure',
    video: 'off',
    screenshot: 'only-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
});
