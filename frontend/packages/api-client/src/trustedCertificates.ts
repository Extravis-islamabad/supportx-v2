import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import type { components } from './schema';

// D-250: the installation's trusted CA certificates. Installation admins only; the list is the
// installation's (a platform table), so the page asks first and shows the refusal's code when
// this admin may not manage it. Adding and removing ask for a recent sign-in (the client confirms
// and retries once).

export type TrustedCertificate = components['schemas']['TrustedCertificateOut'];
export type TrustedCertificates = components['schemas']['TrustedCertificatesOut'];

export const trustedCertificateKeys = {
  all: ['trusted-certificates'] as const,
};

/** The installation's list, soonest to expire first. */
export function useTrustedCertificates(enabled = true) {
  return useQuery({
    queryKey: trustedCertificateKeys.all,
    queryFn: () => call(api.GET('/api/v1/integrations/trusted-certificates')),
    enabled,
    retry: false, // a 403 is an answer (not an installation admin), never worth repeating
  });
}

function useRefresh() {
  const queryClient = useQueryClient();
  return () => void queryClient.invalidateQueries({ queryKey: trustedCertificateKeys.all });
}

/** Trust a certificate file: its bytes, base64 (Idempotency-Key). All of the file's, or none. */
export function useAddTrustedCertificate() {
  const refresh = useRefresh();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ certificate, key }: { certificate: string; key: string }) =>
      call(
        api.POST('/api/v1/integrations/trusted-certificates', {
          params: { header: { 'Idempotency-Key': key } },
          body: { certificate },
        }),
      ),
    onSettled: refresh,
  });
}

/** Stop trusting one. Never refused: connections that relied on it fail their check after. */
export function useRemoveTrustedCertificate() {
  const refresh = useRefresh();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ id }: { id: string }) =>
      call(
        api.DELETE('/api/v1/integrations/trusted-certificates/{certificate_id}', {
          params: { path: { certificate_id: id } },
        }),
      ),
    onSettled: refresh,
  });
}
