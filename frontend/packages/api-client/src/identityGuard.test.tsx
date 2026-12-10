import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { describe, expect, it, vi } from 'vitest';

import { queryKeys } from './keys';
import { expectIdentity, identityOf, useIdentityGuard, type MeResponse } from './session';

function me(user: string, tenant: string): MeResponse {
  return { user: { id: user }, tenant: { id: tenant }, csrf_token: 'x' } as unknown as MeResponse;
}

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const reload = vi.fn();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  client.setQueryData(queryKeys.session, me('admin', 'tenant-a'));
  renderHook(
    () => {
      useIdentityGuard(reload);
    },
    { wrapper },
  );
  return { client, reload };
}

describe("another identity in this browser never sees the previous one's records (lane C, P1-20)", () => {
  it('names an identity by user and tenant', () => {
    expect(identityOf(me('u', 't'))).toBe('u:t');
    expect(identityOf(null)).toBeNull();
  });

  it("drops tenant A's cached list and reloads when the session becomes tenant B", async () => {
    const { client, reload } = setup();
    client.setQueryData(['users', 'list'], ['tenant A people']);
    act(() => {
      client.setQueryData(queryKeys.session, me('admin', 'tenant-b')); // a sign-in elsewhere
    });
    await waitFor(() => {
      expect(reload).toHaveBeenCalledOnce();
    });
    expect(client.getQueryData(['users', 'list'])).toBeUndefined();
  });

  it('does the same when another user signs in on the same tenant', async () => {
    const { client, reload } = setup();
    act(() => {
      client.setQueryData(queryKeys.session, me('nadia', 'tenant-a'));
    });
    await waitFor(() => {
      expect(reload).toHaveBeenCalledOnce();
    });
  });

  it('a refetch of the same identity changes nothing', async () => {
    const { client, reload } = setup();
    client.setQueryData(['users', 'list'], ['kept']);
    act(() => {
      client.setQueryData(queryKeys.session, me('admin', 'tenant-a'));
    });
    await new Promise((resolve) => setTimeout(resolve, 20)); // let any observer notification run
    expect(client.getQueryData(['users', 'list'])).toEqual(['kept']);
    expect(reload).not.toHaveBeenCalled();
  });

  it("this tab's own tenant switch is left alone (its queries were already replaced)", async () => {
    const { client, reload } = setup();
    act(() => {
      expectIdentity(me('admin', 'tenant-b'));
      client.setQueryData(queryKeys.session, me('admin', 'tenant-b'));
    });
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(reload).not.toHaveBeenCalled();
  });
});
