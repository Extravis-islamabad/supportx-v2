import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { fakeApi } from '@supportx/api-client/testing';
import { AppearanceProvider, createQueryClient, ErrorReporterProvider } from '@supportx/ui';

import { AssetPickerField } from './RecordAssets';

// REQ-AST-046: the record asset picker searches any part of an identifier (serial included),
// filters by product type and site, and pages; the person's own assets come first while nothing
// is searched (REQ-AST-025). Scope (AC2) is the server's: it answers only what the reader may see.

const LAPTOP = { id: 'a-1', tag: 'AST-1', name: 'Laptop', state_id: null, mine: true };
const FOUND = { id: 'a-2', tag: 'AST-2', name: 'Dell 7440', state_id: null, mine: false };

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

function show(value: string[] = []) {
  const client = createQueryClient();
  render(
    <QueryClientProvider client={client}>
      <AppearanceProvider initialLocale="en">
        <ErrorReporterProvider>
          <AssetPickerField value={value} onChange={() => undefined} forUser="u-1" testId="pick" />
        </ErrorReporterProvider>
      </AppearanceProvider>
    </QueryClientProvider>,
  );
}

describe('the record asset picker (REQ-AST-046)', () => {
  it('lists the person own first, then finds an asset by part of its serial', async () => {
    const fake = fakeApi({
      'GET /api/v1/assets/picker': { body: [LAPTOP] },
      'GET /api/v1/assets/picker/search': ({ url }) => ({
        body: {
          items: url.searchParams.get('q') === '7440' ? [FOUND] : [],
          next_cursor: null,
        },
      }),
      'GET /api/v1/assets/product-types': { body: [] },
      'GET /api/v1/organization/sites': { body: [] },
    });
    restore = fake.restore;
    show();
    const box = screen.getByRole('combobox');
    fireEvent.mouseDown(box);
    expect(await screen.findByText('AST-1 · Laptop (yours)')).toBeDefined();
    expect(screen.getByTestId('pick-filters')).toBeDefined();
    fireEvent.change(box, { target: { value: '7440' } });
    expect(await screen.findByText('AST-2 · Dell 7440')).toBeDefined();
    await waitFor(() => {
      expect(screen.queryByText('AST-1 · Laptop (yours)')).toBeNull(); // a search: no own list
    });
    const searched = fake.find('GET', '/api/v1/assets/picker/search').at(-1);
    expect(searched?.url.searchParams.get('q')).toBe('7440');
  });
});
