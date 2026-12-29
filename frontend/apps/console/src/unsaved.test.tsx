import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { App as AntApp } from 'antd';
import { useRef, useState } from 'react';
import { createMemoryRouter, Link, Outlet, RouterProvider, useNavigate } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { AppearanceProvider, EditDialog, EditDrawer, useReportUnsaved } from '@supportx/ui';

import { useLeaveGuard } from './pages/admin/useLeaveGuard';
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

// QA-BID-010: React Router asks only the last blocker registered. A page that held its own beside
// the console's was asked or not by mount order: mounted in the same commit as the layout (a
// direct link, a reload), the layout's blocker registered last and let a changed page go.

/** A settings-like page: its own question, its own move let through after a save. */
function GuardedPage() {
  const [dirty, setDirty] = useState(false);
  const own = useRef(false);
  const navigate = useNavigate();
  useLeaveGuard(dirty, () => own.current);
  return (
    <>
      <button
        type="button"
        onClick={() => {
          setDirty(true);
        }}
      >
        change
      </button>
      <button
        type="button"
        onClick={() => {
          own.current = true;
          void navigate('/away');
        }}
      >
        save and go
      </button>
      <Link to="/away">away</Link>
    </>
  );
}

/** The page and the guard in ONE first commit: the order that let a changed page go. */
function pageSetup(drawer = false) {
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
                <GuardedPage />
                {drawer && <Surface name="drawer" />}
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

describe('QA-BID-010: a page with its own question still has one blocker', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('a changed page mounted with the layout asks its own question, and Stay keeps it', async () => {
    const warn = vi.spyOn(console, 'warn');
    const router = pageSetup();
    fireEvent.click(screen.getByText('change'));
    fireEvent.click(screen.getByText('away'));
    const ask = await screen.findByRole('dialog');
    expect(within(ask).getAllByText('Leave without saving?')).not.toHaveLength(0);
    expect(router.state.location.pathname).toBe('/');
    fireEvent.click(within(ask).getByRole('button', { name: 'Stay' }));
    await waitFor(() => {
      expect(
        router.state.blockers.size === 0 ||
          [...router.state.blockers.values()].every((b) => b.state === 'unblocked'),
      ).toBe(true);
    });
    expect(router.state.location.pathname).toBe('/');
    // One blocker only: react-router's "one blocker at a time" warning never comes.
    expect(warn.mock.calls.flat().join(' ')).not.toContain('one blocker');
  });

  it("the page's own move after a save goes through without a question", async () => {
    const router = pageSetup();
    fireEvent.click(screen.getByText('change'));
    fireEvent.click(screen.getByText('save and go'));
    expect(await screen.findByText('arrived')).toBeTruthy();
    expect(router.state.location.pathname).toBe('/away');
    expect(screen.queryByText('Leave without saving?')).toBeNull();
  });

  it("with a dirty drawer over a changed page, the page's question is asked, once", async () => {
    pageSetup(true);
    fireEvent.click(screen.getByText('change'));
    fireEvent.click(screen.getByText('toggle drawer'));
    fireEvent.click(screen.getByText('away'));
    await screen.findAllByText('Leave without saving?');
    expect(screen.queryByText('Discard your changes?')).toBeNull();
    await waitFor(() => {
      expect(document.querySelectorAll('.ant-modal-confirm')).toHaveLength(1);
    });
  });
});
