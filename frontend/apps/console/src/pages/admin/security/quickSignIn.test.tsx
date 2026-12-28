import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { fakeSession } from '@supportx/api-client/testing';

import { App } from '../../../App';
import { consoleApi } from '../../../test/api';

// D-245 (Haider 12-25): a QA tenant's dev-only quick sign-in switch, and the Demo session tag.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

const ADMIN = fakeSession({ roles: ['tenant_admin'] });
const PATH = '/api/v1/identity/quick-sign-in';

describe('Sign-in and security › Quick sign-in (D-245)', () => {
  it('shows nothing where the API says there is no such switch (any installation but dev)', async () => {
    const fake = consoleApi({ me: ADMIN, routes: { [`GET ${PATH}`]: { status: 404, body: {} } } });
    restore = fake.restore;
    window.history.pushState({}, '', '/admin/security');
    render(<App />);
    await screen.findByTestId('admin-security');
    await waitFor(() => {
      expect(fake.find('GET', PATH)).toHaveLength(1);
    });
    expect(screen.queryByTestId('quick-sign-in-card')).toBeNull();
  });

  it('a tenant not on the QA list cannot turn it on, and is told why', async () => {
    restore = consoleApi({
      me: ADMIN,
      routes: { [`GET ${PATH}`]: { body: { enabled: false, qa_tenant: false, version: 0 } } },
    }).restore;
    window.history.pushState({}, '', '/admin/security');
    render(<App />);
    const toggle = await screen.findByTestId('quick-sign-in-switch');
    expect((toggle as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByTestId('quick-sign-in-explain').textContent).toContain(
      'Only a QA tenant may turn it on',
    );
  });

  it('a QA tenant turns it on with If-Match', async () => {
    const fake = consoleApi({
      me: ADMIN,
      routes: {
        [`GET ${PATH}`]: { body: { enabled: false, qa_tenant: true, version: 3 } },
        [`PUT ${PATH}`]: { body: { enabled: true, qa_tenant: true, version: 4 } },
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', '/admin/security');
    render(<App />);
    fireEvent.click(await screen.findByTestId('quick-sign-in-switch'));
    await waitFor(() => {
      expect(fake.find('PUT', PATH)).toHaveLength(1);
    });
    const [sent] = fake.find('PUT', PATH);
    expect(sent?.body).toEqual({ enabled: true });
    expect(sent?.headers.get('if-match')).toBe('"3"');
  });
});

describe('the Demo session tag (D-245)', () => {
  it('shows on every page of a quick sign-in session, and never otherwise', async () => {
    restore = consoleApi({ me: { ...ADMIN, demo_session: true } }).restore;
    window.history.pushState({}, '', '/');
    const { unmount } = render(<App />);
    expect((await screen.findByTestId('demo-session-tag')).textContent).toBe('Demo mode'); // D-255
    unmount();
    restore();
    restore = consoleApi({ me: ADMIN }).restore;
    render(<App />);
    await screen.findByTestId('user-menu');
    expect(screen.queryByTestId('demo-session-tag')).toBeNull();
  });
});
