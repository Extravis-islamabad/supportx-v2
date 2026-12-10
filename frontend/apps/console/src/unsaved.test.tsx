import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { App as AntApp } from 'antd';
import { useState } from 'react';
import { createMemoryRouter, Link, Outlet, RouterProvider, useNavigate } from 'react-router';
import { describe, expect, it } from 'vitest';

import { AppearanceProvider, EditDialog, EditDrawer, useReportUnsaved } from '@supportx/ui';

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

  it('a dialog that saves and then opens what it made is never asked (lane C, workflows.spec:135)', async () => {
    const router = surfaceSetup(true);
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'E2E keyboard' } });
    fireEvent.click(screen.getByTestId('edit-ok'));
    expect(await screen.findByText('arrived')).toBeTruthy();
    expect(router.state.location.pathname).toBe('/away');
    expect(screen.queryByText('Discard your changes?')).toBeNull();
  });

  it('a save that fails keeps the guard: leaving after it still asks', async () => {
    const router = surfaceSetup(false);
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'E2E keyboard' } });
    fireEvent.click(screen.getByTestId('edit-ok'));
    expect(await screen.findByText('refused')).toBeTruthy(); // the save ended, the dialog stays
    fireEvent.click(screen.getByText('away'));
    expect((await screen.findAllByText('Discard your changes?')).length).toBeGreaterThan(0);
    expect(router.state.location.pathname).toBe('/');
  });

  it('closing a dirty drawer asks once: one confirm mounted (lane C, #888 P1-03)', async () => {
    drawerSetup();
    fireEvent.change(screen.getByLabelText('Region'), { target: { value: 'North' } });
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    await screen.findAllByText('Discard your changes?');
    await waitFor(() => {
      expect(document.querySelectorAll('.ant-modal-confirm')).toHaveLength(1);
    });
  });
});

/** "Add workflow": typed, saved; on success it opens what it made, as the console's dialogs do. */
function CreateDialog({ succeeds }: { succeeds: boolean }) {
  const navigate = useNavigate();
  const [saving, setSaving] = useState(false);
  const [refused, setRefused] = useState(false);
  return (
    <>
      <EditDialog
        open
        title="Add workflow"
        saving={saving}
        onCancel={() => undefined}
        onOk={() => {
          setSaving(true);
          // As a mutation's onSuccess: the move comes before the page re-renders.
          void Promise.resolve().then(() => {
            if (succeeds) void navigate('/away');
            else {
              setSaving(false);
              setRefused(true);
            }
          });
        }}
      >
        <label htmlFor="name">Name</label>
        <input id="name" />
      </EditDialog>
      {refused && <span>refused</span>}
      <Link to="/away">away</Link>
    </>
  );
}

function surfaceSetup(succeeds: boolean) {
  const router = createMemoryRouter(
    [
      {
        element: (
          <UnsavedGuardProvider>
            <Outlet />
          </UnsavedGuardProvider>
        ),
        children: [
          { path: '/', element: <CreateDialog succeeds={succeeds} /> },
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

function drawerSetup() {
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
              <EditDrawer open title="Edit site" onCancel={() => undefined} onOk={() => undefined}>
                <label htmlFor="region">Region</label>
                <input id="region" />
              </EditDrawer>
            ),
          },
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
}
