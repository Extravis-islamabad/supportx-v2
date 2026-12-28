import type { Page, Route } from '@playwright/test';

// D-255 screens of the visual matrix: the demo sign-in page and the "Demo mode" tag. The matrix's
// stack runs no quick sign-in, so the page's persona list is answered in the browser with what
// this branch's server answers on the bank's host (quick_sign_in.personas_for("bank"), pinned by
// the backend tests); nobody signs in through it. Addresses are invented (D-242).

const bank = (code: string, local: string, app: 'console' | 'portal' = 'console') => ({
  code,
  email: `${local}@northwind-bank.test`,
  app,
  enrolled: true,
});

/** The bank's personas as this branch's server lists them (D-255: no admin). */
export const BANK_PERSONAS = [
  bank('bank_technician', 'kamran.aslam'),
  bank('bank_requester', 'saima.qureshi', 'portal'),
  bank('bank_buyer', 'buyer'),
  bank('bank_approver', 'approver'),
  bank('bank_storekeeper', 'storekeeper'),
  bank('bank_asset_manager', 'assets'),
  bank('bank_contract_manager', 'contracts'),
  bank('bank_finance', 'finance'),
];

/** The demo sign-in page's list, answered in the browser. */
export async function mockPersonas(page: Page): Promise<void> {
  await page.route('**/api/v1/auth/dev/personas', (route: Route) =>
    route.fulfill({ json: BANK_PERSONAS }),
  );
}

/** The signed-in person's own session, marked as a demo session (the "Demo mode" tag). */
export async function markDemoSession(page: Page): Promise<void> {
  await page.route('**/api/v1/auth/me', async (route: Route) => {
    const real = await route.fetch();
    const body = (await real.json()) as Record<string, unknown>;
    await route.fulfill({ response: real, json: { ...body, demo_session: true } });
  });
}
