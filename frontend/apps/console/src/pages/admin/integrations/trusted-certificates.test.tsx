import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { fakePermissions, fakeSession, problem } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';

import { App } from '../../../App';
import { consoleApi } from '../../../test/api';

// D-250: the installation's trusted CA certificates on Admin › Integrations.
let restore: () => void = () => undefined;
function api(...args: Parameters<typeof consoleApi>) {
  const fake = consoleApi(...args);
  restore = fake.restore;
  return fake;
}

const LIST = '/api/v1/integrations/trusted-certificates';
const CATALOGUE = '/api/v1/integrations/catalogue';
const RIGHT = {
  key: 'integrations.manage_trusted_certificates',
  scope: 'all' as const,
  scopes: ['all' as const],
  conditional: false,
};
const ADMIN = {
  ...fakeSession({ roles: ['tenant_admin', 'technician'] }),
  permissions: [...fakePermissions('tenant_admin'), RIGHT],
};
const CERT = {
  id: '0190a000-0000-7000-8000-000000000001',
  subject: 'Bank Root CA',
  issuer: 'Bank Root CA',
  fingerprint: Array.from({ length: 32 }, () => 'AB').join(':'),
  not_before: '2026-01-01T00:00:00Z',
  not_after: '2027-01-10T00:00:00Z',
  expiring: true,
  expired: false,
  added_at: '2026-12-25T10:00:00Z',
};

describe('Admin › Integrations › trusted certificates', () => {
  afterEach(() => {
    restore();
    setDefaultClientFactory(inertClientFactory);
  });

  it('lists them with the 30-day warning and the sign-in restart note', async () => {
    window.history.pushState({}, '', '/admin/integrations');
    api({
      me: ADMIN,
      routes: {
        [`GET ${CATALOGUE}`]: { body: [] },
        [`GET ${LIST}`]: { body: { certificates: [CERT], limit: 20 } },
      },
    });
    render(<App />);
    expect(await screen.findByText('Bank Root CA')).toBeTruthy();
    expect(screen.getByTestId(`trusted-certificate-expiring-${CERT.id}`)).toBeTruthy();
    expect(screen.getByTestId('trusted-certificates-sign-in-note').textContent).toContain(
      'no new sign-ins',
    );
  });

  it('an expired certificate says Expired, never "ends within 30 days"', async () => {
    window.history.pushState({}, '', '/admin/integrations');
    const old = { ...CERT, not_after: '2026-01-01T00:00:00Z', expiring: false, expired: true };
    api({
      me: ADMIN,
      routes: {
        [`GET ${CATALOGUE}`]: { body: [] },
        [`GET ${LIST}`]: { body: { certificates: [old], limit: 20 } },
      },
    });
    render(<App />);
    expect((await screen.findByTestId(`trusted-certificate-expired-${CERT.id}`)).textContent).toBe(
      'Expired',
    );
    expect(screen.queryByTestId(`trusted-certificate-expiring-${CERT.id}`)).toBeNull();
  });

  it('a failed load says so with a retry, never "only the public CAs"', async () => {
    window.history.pushState({}, '', '/admin/integrations');
    api({
      me: ADMIN,
      routes: {
        [`GET ${CATALOGUE}`]: { body: [] },
        [`GET ${LIST}`]: { status: 500, body: problem(500, 'internal_error') },
      },
    });
    render(<App />);
    expect(await screen.findByTestId('trusted-certificates-load-failed')).toBeTruthy();
    expect(screen.getByTestId('trusted-certificates-retry')).toBeTruthy();
    expect(screen.queryByText(/Only the public certificate authorities/)).toBeNull();
  });

  it('uploads the file as base64 with an Idempotency-Key, and explains a refusal', async () => {
    window.history.pushState({}, '', '/admin/integrations');
    const fake = api({
      me: ADMIN,
      routes: {
        [`GET ${CATALOGUE}`]: { body: [] },
        [`GET ${LIST}`]: { body: { certificates: [], limit: 20 } },
        [`POST ${LIST}`]: {
          status: 422,
          body: problem(422, 'validation_failed', {
            errors: [
              {
                field: 'body.certificate',
                code: 'trusted_certificate_not_ca',
                message_key: 'errors.field.trusted_certificate_not_ca',
                params: { position: 1 },
              },
            ],
          }),
        },
      },
    });
    render(<App />);
    await screen.findByTestId('trusted-certificates-upload');
    const input = screen
      .getByTestId('trusted-certificates-card')
      .querySelector('input[type="file"]');
    if (!(input instanceof HTMLInputElement)) throw new Error('no file input');
    const file = new File(['-----BEGIN CERTIFICATE-----\n'], 'leaf.pem', {
      type: 'application/x-pem-file',
    });
    fireEvent.change(input, { target: { files: [file] } });
    await waitFor(() => {
      expect(fake.find('POST', LIST)).toHaveLength(1);
    });
    const post = fake.find('POST', LIST)[0];
    expect(post?.body).toEqual({ certificate: btoa('-----BEGIN CERTIFICATE-----\n') });
    expect(post?.headers.get('idempotency-key')).toBeTruthy();
    expect((await screen.findByTestId('trusted-certificates-error')).textContent).toContain(
      "Certificate 1 isn't a certificate authority",
    );
  });

  it("says why when this admin isn't the installation's", async () => {
    window.history.pushState({}, '', '/admin/integrations');
    api({
      me: ADMIN,
      routes: {
        [`GET ${CATALOGUE}`]: { body: [] },
        [`GET ${LIST}`]: {
          status: 403,
          body: problem(403, 'trusted_certificates_operator_only'),
        },
      },
    });
    render(<App />);
    expect((await screen.findByTestId('trusted-certificates-refused')).textContent).toContain(
      'managed by its operator',
    );
    expect(screen.queryByTestId('trusted-certificates-upload')).toBeNull();
  });

  it('is not shown without the right', async () => {
    window.history.pushState({}, '', '/admin/integrations');
    api({
      me: {
        ...fakeSession({ roles: ['technician'] }),
        permissions: [...fakePermissions('technician'), { ...RIGHT, key: 'integrations.view' }],
      },
      routes: { [`GET ${CATALOGUE}`]: { body: [] } },
    });
    render(<App />);
    await screen.findByTestId('admin-integrations');
    expect(screen.queryByTestId('trusted-certificates-card')).toBeNull();
  });
});
