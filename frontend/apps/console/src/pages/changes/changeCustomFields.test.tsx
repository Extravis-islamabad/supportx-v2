import { QueryClientProvider } from '@tanstack/react-query';
import { render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { fakeApi, fakeIncident } from '@supportx/api-client/testing';
import type { Change } from '@supportx/api-client';
import { AppearanceProvider, createQueryClient, ErrorReporterProvider } from '@supportx/ui';

import { ChangeCustomFields } from './ChangeCustomFields';

// REQ-CHG-015: a change's custom fields in their stage's section; a field read-only in this
// stage (the record's read_only_fields) offers no edit.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

const field = (key: string, name: string) => ({
  key,
  entity: 'change',
  field_type: 'text',
  labels: { en: name },
  retired: false,
});

function show(change: Change) {
  const client = createQueryClient();
  render(
    <QueryClientProvider client={client}>
      <AppearanceProvider initialLocale="en">
        <ErrorReporterProvider>
          <ChangeCustomFields change={change} canEdit />
        </ErrorReporterProvider>
      </AppearanceProvider>
    </QueryClientProvider>,
  );
}

describe('a change’s custom fields by stage (REQ-CHG-015)', () => {
  it('groups by the template’s stage, hides what the stage hides, and locks read-only ones', async () => {
    const fake = fakeApi({
      'GET /api/v1/custom-fields': {
        body: [
          field('vendor', 'Vendor ticket'),
          field('window', 'Rollback window'),
          field('secret', 'Hidden here'),
          field('notes', 'Notes'),
        ],
      },
      'GET /api/v1/changes/templates': {
        body: [
          {
            id: 'tpl-1',
            stage_rules: {
              planning: { 'custom.window': { required: true } },
              implementation: {
                'custom.vendor': { read_only_from: true },
                'custom.secret': { shown: false },
              },
            },
          },
        ],
      },
    });
    restore = fake.restore;
    show({
      ...fakeIncident(),
      type: 'change',
      stage: 'implementation',
      template_id: 'tpl-1',
      custom: { vendor: 'VEN-1', window: 'Sat 22:00' },
      read_only_fields: ['custom.vendor'],
    });
    const planning = await screen.findByTestId('change-custom-planning');
    expect(within(planning).getByText('Rollback window')).toBeDefined();
    const implementation = screen.getByTestId('change-custom-implementation');
    expect(within(implementation).getByText('Vendor ticket')).toBeDefined();
    expect(screen.queryByText('Hidden here')).toBeNull(); // hidden here and empty
    expect(within(screen.getByTestId('change-custom-other')).getByText('Notes')).toBeDefined();
    // AC2: locked, no edit; the others may be edited.
    expect(screen.getByTestId('change-custom-locked-vendor').textContent).toBe(
      'Read-only in this stage',
    );
    expect(screen.queryByTestId('change-custom-edit-vendor')).toBeNull();
    expect(screen.getByTestId('change-custom-edit-window')).toBeDefined();
  });
});
