import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { App } from '../../App';
import { consoleApi } from '../../test/api';

// WP-047b S3 (REQ-CAT-029): the technical catalogue view lists technician-only items with the
// business service each belongs to (AC1, AC2), and the service's CIs on expand, as the reader
// may see them (a hidden one counted, never named).

const SERVICE = '01a1a2b3-0000-7000-8000-00000000b501';
const ci = (id: string, name: string | null, hidden = false) => ({
  id,
  display_id: name === null ? null : `CI-${id.slice(-2)}`,
  name,
  type_label_key: null,
  type_names: {},
  state_category: null,
  gone: false,
  hidden,
});
// Only the fields the view reads (the item's ID, names and audience).
const item = (id: string, name: string, audience: string) => ({
  id,
  names: { en: name },
  audience,
});

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

describe('console: the technical catalogue view (REQ-CAT-029)', () => {
  it('lists technician-only items with their business service, and its CIs on expand', async () => {
    window.history.pushState({}, '', '/requests/catalog');
    const fake = consoleApi({
      routes: {
        'GET /api/v1/catalog/technical-view': {
          body: [
            {
              item: item('01a1a2b3-0000-7000-8000-00000000c901', 'Reset a server', 'technicians'),
              business_service: ci(SERVICE, 'Payroll'),
            },
            {
              item: item('01a1a2b3-0000-7000-8000-00000000c902', 'New laptop', 'everyone'),
              business_service: null,
            },
          ],
        },
        [`GET /api/v1/catalog/business-services/${SERVICE}/cis`]: {
          body: {
            cis: [ci('01a1a2b3-0000-7000-8000-00000000d001', 'Payroll DB')],
            hidden: 2,
            more: 0,
          },
        },
      },
    });
    restore = fake.restore;
    render(<App />);
    expect(
      await screen.findByTestId('tech-only-01a1a2b3-0000-7000-8000-00000000c901'),
    ).toBeTruthy();
    expect(
      screen.getByTestId('tech-service-01a1a2b3-0000-7000-8000-00000000c901').textContent,
    ).toContain('Payroll');
    expect(screen.queryByTestId('tech-only-01a1a2b3-0000-7000-8000-00000000c902')).toBeNull();
    const expand = screen.getAllByRole('button', { name: /expand/i })[0];
    if (expand === undefined) throw new Error('no expand button');
    fireEvent.click(expand);
    const cis = await screen.findByTestId(`tech-cis-${SERVICE}`);
    await waitFor(() => {
      expect(cis.textContent).toContain('Payroll DB');
    });
    expect(cis.textContent).toContain('2 more you cannot see');
  });
});
