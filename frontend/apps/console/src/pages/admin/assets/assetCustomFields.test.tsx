import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen } from '@testing-library/react';
import { App as AntApp } from 'antd';
import { afterEach, describe, expect, it } from 'vitest';

import { MemoryRouter } from 'react-router';
import { fakeCustomField, fakeSession } from '@supportx/api-client/testing';
import { AppearanceProvider, createQueryClient, ErrorReporterProvider } from '@supportx/ui';

import { consoleApi } from '../../../test/api';
import { CustomFieldsTab } from '../incidents/CustomFieldsTab';

// BID-001: an admin defines the fields the organisation adds to assets on screen (Admin ›
// Assets › Custom fields), not only through the API. Asset fields are never sensitive (the
// server refuses: NEVER_SENSITIVE), so the editor offers no such switch.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

const RAM = fakeCustomField({
  id: 'cf-ram',
  key: 'ram_gb',
  entity: 'asset',
  labels: { en: 'RAM (GB)', ar: 'الذاكرة (غيغابايت)' },
});

function show() {
  render(
    <QueryClientProvider client={createQueryClient()}>
      <AppearanceProvider initialLocale="en">
        <ErrorReporterProvider>
          <AntApp>
            <MemoryRouter>
              <CustomFieldsTab entity="asset" />
            </MemoryRouter>
          </AntApp>
        </ErrorReporterProvider>
      </AppearanceProvider>
    </QueryClientProvider>,
  );
}

describe('asset custom fields on screen (BID-001)', () => {
  it("lists the asset fields with the assets' own help, and asks the server for entity=asset", async () => {
    const fake = consoleApi({
      me: fakeSession({ roles: ['tenant_admin'] }),
      routes: { 'GET /api/v1/custom-fields': { body: [RAM] } },
    });
    restore = fake.restore;
    show();
    expect(await screen.findByText('RAM (GB)')).toBeTruthy();
    expect(screen.getByText(/Fields your organisation adds to assets/)).toBeTruthy();
    const asked = fake.find('GET', '/api/v1/custom-fields');
    expect(asked.length).toBeGreaterThan(0);
    expect(asked.every((c) => c.url.searchParams.get('entity') === 'asset')).toBe(true);
  });

  it('offers no sensitive switch for an asset field (never sealed)', async () => {
    const fake = consoleApi({
      me: fakeSession({ roles: ['tenant_admin'] }),
      routes: { 'GET /api/v1/custom-fields': { body: [RAM] } },
    });
    restore = fake.restore;
    show();
    fireEvent.click(await screen.findByTestId('cf-edit-ram_gb'));
    fireEvent.click(await screen.findByText('For integrations and performance'));
    expect(await screen.findByTestId('cf-api-name')).toBeTruthy();
    expect(screen.queryByTestId('cf-sensitive')).toBeNull();
  });
});
