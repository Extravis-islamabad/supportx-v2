import { defineConfig, devices } from '@playwright/test';

/**
 * The POC install rehearsal's browser smoke only (deploy/rehearsal/ci-rehearsal.sh, `journeys`),
 * against the customer host the installer just set up. Not the dev-stack config: no global
 * setup or teardown (those seed and remove the dev suite's own users and fixture rows, which an
 * installed customer system doesn't have; rehearsal trial 15), one spec, one try. The repository
 * is public: no trace, video or screenshot (the first admin's passwords are typed here).
 */
export default defineConfig({
  testDir: './tests',
  testMatch: 'poc-rehearsal.spec.ts',
  timeout: 300_000,
  workers: 1,
  retries: 0,
  reporter: 'list',
  use: {
    baseURL: process.env.SUPPORTX_CONSOLE_URL,
    ignoreHTTPSErrors: true,
    trace: 'off',
    video: 'off',
    screenshot: 'off',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
});
