import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { App as AntApp } from 'antd';
import { useState } from 'react';
import { createMemoryRouter, Link, Outlet, RouterProvider } from 'react-router';
import { describe, expect, it } from 'vitest';

import { AppearanceProvider, useReportUnsaved } from '@supportx/ui';

import { UnsavedGuardProvider } from './unsaved';

// Lane C's #868 review: one router blocker for the whole console, however many surfaces are
// open; each reports in and out; a blocked move asks once, never twice.

function Surface({ name }: { name: string }) {
  const [dirty, setDirty] = useState(false);
  useReportUnsaved(dirty);
  return (
    <button
      type="button"
      onClick={() => {
        setDirty((d) => !d);
      }}
    >
      {`toggle ${name}`}
    </button>
  );
}

function setup() {
  const router = createMemoryRouter(
    [
      {
        element: (
          <UnsavedGuardProvider>
            <Outlet />
          </UnsavedGuardProvider>
        ),
        children: [
          {
            path: '/',
            element: (
              <>
                <Surface name="a" />
                <Surface name="b" />
                <Link to="/away">away</Link>
              </>
            ),
          },
          { path: '/away', element: <span>arrived</span> },
        ],
      },
    ],
    { initialEntries: ['/'] },
  );
  render(
    <AppearanceProvider>
      <AntApp>
        <RouterProvider router={router} />
      </AntApp>
    </AppearanceProvider>,
  );
  return router;
}

describe('the console guard against leaving with unsaved input', () => {
  it('two open surfaces share one blocker: either dirty blocks, both clean lets you go', async () => {
    const router = setup();
    fireEvent.click(screen.getByText('toggle a'));
    fireEvent.click(screen.getByText('toggle b'));
    fireEvent.click(screen.getByText('toggle a')); // a clean again, b still dirty
    fireEvent.click(screen.getByText('away'));
    expect((await screen.findAllByText('Discard your changes?')).length).toBeGreaterThan(0);
    expect(router.state.location.pathname).toBe('/');
    fireEvent.click(screen.getByRole('button', { name: 'Keep editing' }));
    fireEvent.click(screen.getByText('toggle b')); // both clean
    fireEvent.click(screen.getByText('away'));
    expect(await screen.findByText('arrived')).toBeTruthy();
  });

  it('a blocked move asks once, however often it is tried while asking', async () => {
    setup();
    fireEvent.click(screen.getByText('toggle a'));
    fireEvent.click(screen.getByText('away'));
    await screen.findAllByText('Discard your changes?');
    await act(async () => {
      fireEvent.click(screen.getByText('away'));
      await Promise.resolve();
    });
    await waitFor(() => {
      expect(document.querySelectorAll('.ant-modal-confirm')).toHaveLength(1);
    });
    fireEvent.click(screen.getByRole('button', { name: 'Discard' }));
    expect(await screen.findByText('arrived')).toBeTruthy();
  });
});
