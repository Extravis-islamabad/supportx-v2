import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { fakeSession } from '@supportx/api-client/testing';

import { App } from '../../../App';
import { consoleApi } from '../../../test/api';

// REQ-CHG-015: Admin › Change fields: a template's field rules by stage, saved with If-Match.

const TEMPLATE = {
  id: 'tpl-normal',
  code: 'normal',
  labels: { en: 'Normal change' },
  version: 4,
  is_default: true,
  disabled: false,
  stage_path: 'default',
  stage_rules: { review: { 'custom.notes': { read_only: true } } },
  custom_fields: {},
  defaults: {},
  fields: {},
  description: null,
  for_requesters: false,
  group_name: null,
  lifecycle: 'standard',
  copied_from_id: null,
};
const FIELD = {
  key: 'vendor',
  entity: 'change',
  field_type: 'text',
  labels: { en: 'Vendor ticket' },
  retired: false,
};

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

describe('Admin › Change fields › Field rules by stage (REQ-CHG-015)', () => {
  it('QA P5-07: the change fields say "changes", never "incidents"', async () => {
    const fake = consoleApi({
      me: fakeSession({ roles: ['tenant_admin'] }),
      routes: {
        'GET /api/v1/changes/templates': { body: [TEMPLATE] },
        'GET /api/v1/custom-fields': { body: [FIELD] },
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', '/admin/change-fields');
    render(<App />);
    expect(await screen.findByText(/Fields your organisation adds to changes\./)).toBeDefined();
    expect(document.body.textContent).not.toContain('adds to incidents');
  });

  it('sets "read-only from this stage on" and keeps the other rules as they were', async () => {
    const fake = consoleApi({
      me: fakeSession({ roles: ['tenant_admin'] }),
      routes: {
        'GET /api/v1/changes/templates': { body: [TEMPLATE] },
        'GET /api/v1/custom-fields': { body: [FIELD] },
        [`PATCH /api/v1/changes/templates/${TEMPLATE.id}`]: {
          body: { ...TEMPLATE, version: 5 },
          headers: { ETag: '"5"' },
        },
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', '/admin/change-fields/stages');
    render(<App />);
    const grid = await screen.findByTestId('change-fields-grid');
    await within(grid).findByText('Vendor ticket');
    // Implementation: read-only from here on ("after CAB review").
    const stagePicker = screen.getByTestId('change-fields-stage').querySelector('input');
    if (stagePicker === null) throw new Error('no stage picker');
    fireEvent.mouseDown(stagePicker);
    fireEvent.click(await screen.findByTitle('Implementation'));
    fireEvent.click(await screen.findByTestId('change-fields-read_only_from-custom.vendor'));
    fireEvent.click(screen.getByTestId('change-fields-save'));
    await waitFor(() => {
      expect(fake.find('PATCH', `/api/v1/changes/templates/${TEMPLATE.id}`)).toHaveLength(1);
    });
    const sent = fake.find('PATCH', `/api/v1/changes/templates/${TEMPLATE.id}`)[0];
    expect(sent?.headers.get('If-Match')).toBe('"4"');
    const rules = (sent?.body as { stage_rules: Record<string, Record<string, unknown>> })
      .stage_rules;
    expect(rules.implementation?.['custom.vendor']).toEqual({
      shown: true,
      required: false,
      read_only: false,
      read_only_from: true,
    });
    // The review rule nobody touched is still there.
    expect(rules.review?.['custom.notes']).toMatchObject({ read_only: true });
  });
});
