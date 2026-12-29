import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { problem } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';

import { App } from '../../App';
import { consoleApi, fakeSession } from '../../test/api';

// BID-033: find an asset by scanning (or typing) its code. One match opens it; a code several
// assets share asks which, never picking the first; a code naming nothing says so in words.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const ONE = 'a0000000-0000-7000-8000-0000000003a1';
const TWO = 'a0000000-0000-7000-8000-0000000003a2';
const match = (id: string, tag: string, name: string) => ({ id, tag, name });

function api(lookup: (code: string) => { status?: number; body: unknown }) {
  const fake = consoleApi({
    me: fakeSession({ roles: ['technician'] }),
    routes: {
      'GET /api/v1/assets/lookup': (request: Request) =>
        lookup(new URL(request.url).searchParams.get('code') ?? ''),
    },
  });
  restore = fake.restore;
  return fake;
}

function scan(code: string) {
  const field = screen.getByTestId('asset-scan');
  fireEvent.change(field, { target: { value: code } });
  fireEvent.keyDown(field, { key: 'Enter', code: 'Enter', keyCode: 13, charCode: 13 });
}

describe('Find an asset by scan (BID-033)', () => {
  it('opens the one asset a code names', async () => {
    const fake = api(() => ({ body: [match(ONE, 'AST-7', 'Dell laptop')] }));
    window.history.pushState({}, '', '/assets/scan');
    render(<App />);
    await screen.findByTestId('asset-scan-page');
    scan('ast-7');
    await waitFor(() => {
      expect(window.location.pathname).toBe(`/assets/${ONE}`);
    });
    const [sent] = fake.find('GET', '/api/v1/assets/lookup');
    expect(new URL(sent?.url ?? 'http://x').searchParams.get('code')).toBe('ast-7');
  });

  it('asks which when several assets share the code', async () => {
    api(() => ({ body: [match(ONE, 'AST-7', 'Dell laptop'), match(TWO, 'AST-9', 'HP laptop')] }));
    window.history.pushState({}, '', '/assets/scan');
    render(<App />);
    await screen.findByTestId('asset-scan-page');
    scan('SN-SHARED');
    const choices = await screen.findByTestId('asset-scan-choices');
    expect(within(choices).getByText('2 assets have this code. Which one?')).toBeTruthy();
    expect(window.location.pathname).toBe('/assets/scan');
    fireEvent.click(within(choices).getByTestId(`asset-scan-choice-${TWO}`));
    await waitFor(() => {
      expect(window.location.pathname).toBe(`/assets/${TWO}`);
    });
  });

  it('says in words when nothing is found, and never shows a code', async () => {
    api(() => ({ status: 404, body: problem(404, 'asset_not_found') }));
    window.history.pushState({}, '', '/assets/scan');
    render(<App />);
    await screen.findByTestId('asset-scan-page');
    scan('NOPE');
    const said = await screen.findByTestId('asset-scan-missing');
    expect(said.textContent).toBe("This asset no longer exists, or you can't see it.");
    expect(said.textContent).not.toContain('asset_not_found');
    expect(window.location.pathname).toBe('/assets/scan');
  });
});
