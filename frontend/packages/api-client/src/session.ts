import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef } from 'react';

import { api, call, setCsrfToken } from './client';
import { ApiError } from './errors';
import { queryKeys } from './keys';
import type { components } from './schema';

/** GET /auth/me (generated from the OpenAPI contract, never hand-written). */
export type MeResponse = components['schemas']['MeResponse'];
export type SessionUser = components['schemas']['UserOut'];
export type SessionTenant = components['schemas']['TenantOut'];

/** Load the session; remembers its CSRF token for later state-changing calls. */
export async function fetchMe(): Promise<MeResponse> {
  const me = await call(api.GET('/api/v1/auth/me'));
  setCsrfToken(me.csrf_token);
  return me;
}

// Why the last /me had no session, when the server said (QA10: "console_requester_only" sends a
// requester to the portal, not to a password page).
let refusal: string | null = null;

/** The code of the last "no session" answer, or null (a plain sign-out or none yet). */
export function sessionRefusalCode(): string | null {
  return refusal;
}

/** The current session. A 401 resolves to `null` (not logged in) rather than an error. */
export function useSession() {
  return useQuery({
    queryKey: queryKeys.session,
    queryFn: async (): Promise<MeResponse | null> => {
      try {
        const me = await fetchMe();
        refusal = null;
        return me;
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) {
          setCsrfToken(null);
          refusal = error.code;
          return null;
        }
        throw error;
      }
    },
    retry: false,
    staleTime: 60_000,
  });
}

/** Who and where the session is: `<user>:<tenant>`, or null when signed out. */
export function identityOf(me: MeResponse | null | undefined): string | null {
  return me ? `${me.user.id}:${me.tenant.id}` : null;
}

// The identity this tab's own tenant switch is moving to: that change is expected, and its
// queries were already replaced (useSwitchTenant), so it is not a foreign change.
let expectedIdentity: string | null = null;

/** This tab is switching to `me` itself (useSwitchTenant): the guard leaves that change alone. */
export function expectIdentity(me: MeResponse): void {
  expectedIdentity = identityOf(me);
}

/**
 * Another user or tenant took over this browser's session (a sign-in in another tab): never keep
 * showing the previous identity's cached records. The cache is cleared at once and the page
 * reloads, which also reopens every realtime subscription under the new identity (lane C,
 * QA 2026-12-09, P1-20). The session query refetches on focus, so this fires when the tab is
 * used again. A switch made in this tab is expected and left alone.
 */
export function useIdentityGuard(
  reload: () => void = () => {
    window.location.reload();
  },
): void {
  const queryClient = useQueryClient();
  const { data } = useSession();
  const last = useRef<string | null>(null);
  useEffect(() => {
    const now = identityOf(data);
    if (now === null) return; // signed out: remember who was here, for the next sign-in
    const before = last.current;
    last.current = now;
    if (before === null || before === now) return;
    if (expectedIdentity === now) {
      expectedIdentity = null;
      return;
    }
    queryClient.clear();
    reload();
  }, [data, queryClient, reload]);
}

/** Log out (ends the BFF and Keycloak sessions); the app then asks for a new login. */
export function useLogout(): () => Promise<void> {
  const queryClient = useQueryClient();
  return async () => {
    try {
      await call(api.POST('/api/v1/auth/logout'));
    } catch (error) {
      // 401: the server ended the session already (idle limit, deactivation). Signing out
      // here must still happen, or the screen stays "signed in" with nothing behind it
      // (QA WP-039 BUG-03).
      if (!(error instanceof ApiError && error.status === 401)) throw error;
    }
    setCsrfToken(null);
    queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== queryKeys.session[0] });
    queryClient.setQueryData(queryKeys.session, null);
  };
}

/**
 * Switch the session to another of the user's tenants (POST /auth/switch-tenant). Every cached
 * query belongs to the old tenant, so the whole cache is dropped and the new session stored.
 */
export function useSwitchTenant() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (tenantId: string) =>
      call(api.POST('/api/v1/auth/switch-tenant', { body: { tenant_id: tenantId } })),
    onSuccess: (me) => {
      setCsrfToken(me.csrf_token);
      expectIdentity(me);
      // Everything but the session itself (which the app shell observes) is replaced.
      queryClient.removeQueries({
        predicate: (query) => query.queryKey[0] !== queryKeys.session[0],
      });
      queryClient.setQueryData(queryKeys.session, me);
    },
  });
}
