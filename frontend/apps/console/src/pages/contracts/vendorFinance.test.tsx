import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { afterEach, describe, expect, it } from 'vitest';

import { fakeSession } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';

import { App } from '../../App';
import { consoleApi } from '../../test/api';

// Item 34 S3 (D-256): a vendor's tax numbers, payment terms and structured address on its page
// and in its form; its bank details only when the server says the reader holds the bank right,
// the IBAN by its last four, revealed once in a dialog and never read back into the form.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const VENDOR = 'a0000000-0000-7000-8000-0000000000e1';
const IBAN = 'PK36SCBL0000001123456702';
const now = new Date().toISOString();

const right = (key: string) => ({
  key,
  scope: 'all' as const,
  scopes: ['all' as const],
  conditional: false,
});
const manager = (locale: 'en' | 'ar' | 'ur') =>
  fakeSession(
    { roles: ['technician'], locale },
    { permissions: [right('vendors.view'), right('vendors.create'), right('vendors.manage')] },
  );

const base = {
  id: VENDOR,
  name: 'Acme Supplies',
  currency: null,
  description: null,
  contact_person: null,
  address: 'Old free text, Lahore',
  email: null,
  phone: null,
  fax: null,
  website: null,
  is_active: true,
  kind: 'external',
  owner_id: null,
  owner_name: null,
  category_ids: [],
  ntn: '1234567-8',
  sales_tax_number: null,
  payment_terms_days: 30,
  payment_terms_note: '50% advance',
  address_line1: 'Plot 12, Street 4',
  address_line2: null,
  city: 'Islamabad',
  region: null,
  postal_code: '44000',
  country: 'PK',
  updated_at: now,
  version: 4,
};
// What the server sends to a reader with the bank right, and without it (fields absent).
const withBank = {
  ...base,
  bank_details_allowed: true,
  bank_reveal_allowed: true,
  bank_name: 'Example Bank',
  bank_account_title: 'Acme Ltd',
  bank_iban_last4: '6702',
};
const withoutBank = { ...base, bank_details_allowed: false, bank_reveal_allowed: false };
// Sees purchase costs (the mask) without vendors.reveal_bank_details (D-256).
const maskOnly = { ...withBank, bank_reveal_allowed: false };

function api(vendor: object, locale: 'en' | 'ar' | 'ur' = 'en') {
  const fake = consoleApi({
    me: manager(locale),
    routes: {
      [`GET /api/v1/procurement/vendors/${VENDOR}`]: { body: vendor },
      'GET /api/v1/procurement/vendor-categories': { body: [] },
      [`GET /api/v1/procurement/vendors/${VENDOR}/contacts`]: { body: [] },
      [`GET /api/v1/procurement/vendors/${VENDOR}/documents`]: { body: [] },
      'GET /api/v1/procurement/vendors': {
        body: { items: [vendor], next_cursor: null, has_more: false, estimated_total: 1 },
      },
      [`PATCH /api/v1/procurement/vendors/${VENDOR}`]: { body: { ...vendor, version: 5 } },
      [`POST /api/v1/procurement/vendors/${VENDOR}/bank/reveal`]: { body: { iban: IBAN } },
    },
  });
  restore = fake.restore;
  return fake;
}

function Shown() {
  return (
    <ConfigProvider theme={{ token: { motion: false } }}>
      <App />
    </ConfigProvider>
  );
}

describe('Vendor tax, terms, address and bank details (item 34 S3)', () => {
  it('shows tax numbers, terms in words and the structured address, not the old text', async () => {
    api(withoutBank);
    window.history.pushState({}, '', `/assets/vendors/${VENDOR}`);
    render(<Shown />);
    expect((await screen.findByTestId('vendor-ntn-value')).textContent).toBe('1234567-8');
    expect(screen.getByTestId('vendor-terms-value').textContent).toBe('30 days · 50% advance');
    const address = screen.getByTestId('vendor-address-value');
    expect(address.textContent).toContain('Plot 12, Street 4');
    expect(address.textContent).toContain('44000 Islamabad');
    expect(screen.queryByTestId('vendor-address-before')).toBeNull();
    // Without the bank right there is no bank section at all.
    expect(screen.queryByText('Bank details')).toBeNull();
    expect(screen.queryByTestId('vendor-iban-masked')).toBeNull();
  });

  it('keeps IBAN and NTN as acronyms in Urdu, with the full meaning in a tooltip', async () => {
    // Haider 12-14: industry acronyms stay in Latin letters in Urdu, explained in a tooltip.
    api(withBank, 'ur');
    window.history.pushState({}, '', `/assets/vendors/${VENDOR}`);
    render(<Shown />);
    await screen.findByTestId('vendor-iban-masked');
    for (const [term, meaning] of [
      ['NTN', 'قومی ٹیکس نمبر'],
      ['IBAN', 'بین الاقوامی بینک اکاؤنٹ نمبر'],
    ] as const) {
      const abbr = screen.getByText(term, { selector: 'abbr' });
      fireEvent.focus(abbr); // the keyboard opens it, not only the mouse
      expect(await screen.findByText(meaning)).toBeTruthy();
    }
  });

  it('masks the IBAN and reveals it once, in a dialog, through the audited call', async () => {
    const fake = api(withBank);
    window.history.pushState({}, '', `/assets/vendors/${VENDOR}`);
    render(<Shown />);
    expect((await screen.findByTestId('vendor-iban-masked')).textContent).toBe('•••• 6702');
    expect(document.body.textContent).not.toContain(IBAN);
    fireEvent.click(screen.getByTestId('vendor-iban-reveal'));
    expect((await screen.findByTestId('vendor-iban-clear')).textContent).toBe(IBAN);
    expect(fake.find('POST', `/api/v1/procurement/vendors/${VENDOR}/bank/reveal`)).toHaveLength(1);
  });

  it('shows the mask but no reveal without the reveal right', async () => {
    const fake = api(maskOnly);
    window.history.pushState({}, '', `/assets/vendors/${VENDOR}`);
    render(<Shown />);
    expect((await screen.findByTestId('vendor-iban-masked')).textContent).toBe('•••• 6702');
    expect(screen.queryByTestId('vendor-iban-reveal')).toBeNull();
    expect(fake.find('POST', `/api/v1/procurement/vendors/${VENDOR}/bank/reveal`)).toHaveLength(0);
  });

  it('the form sends changed details, and a new IBAN only when one is typed', async () => {
    const fake = api(withBank);
    window.history.pushState({}, '', '/assets/vendors');
    render(<Shown />);
    fireEvent.click(await screen.findByTestId(`vendor-edit-${VENDOR}`));
    const dialog = await screen.findByTestId('vendor-dialog');
    // The stored IBAN is never put back into the form: only its last four, as help.
    const iban = within(dialog).getByTestId<HTMLInputElement>('vendor-bank_iban');
    expect(iban.value).toBe('');
    fireEvent.change(within(dialog).getByTestId('vendor-city'), { target: { value: 'Lahore' } });
    fireEvent.change(iban, { target: { value: 'pk36 scbl 0000 0011 2345 6702' } });
    fireEvent.click(within(dialog.closest('.ant-modal') ?? dialog).getByText('Save'));
    await waitFor(() => {
      expect(fake.find('PATCH', `/api/v1/procurement/vendors/${VENDOR}`)).toHaveLength(1);
    });
    expect(fake.find('PATCH', `/api/v1/procurement/vendors/${VENDOR}`)[0]?.body).toEqual({
      city: 'Lahore',
      bank_iban: 'PK36 SCBL 0000 0011 2345 6702',
    });
  });

  it('the form offers no bank fields without the right', async () => {
    api(withoutBank);
    window.history.pushState({}, '', '/assets/vendors');
    render(<Shown />);
    fireEvent.click(await screen.findByTestId(`vendor-edit-${VENDOR}`));
    const dialog = await screen.findByTestId('vendor-dialog');
    expect(within(dialog).getByTestId('vendor-section-tax')).toBeTruthy();
    expect(within(dialog).queryByTestId('vendor-section-bank')).toBeNull();
    expect(within(dialog).queryByTestId('vendor-bank_iban')).toBeNull();
  });
});
