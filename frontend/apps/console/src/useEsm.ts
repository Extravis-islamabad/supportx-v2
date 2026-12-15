import { useReleaseFlag } from '@supportx/api-client';
import { useLicence } from '@supportx/ui';

/**
 * Whether desks (enterprise service management) are shown: the tenant's licence has ESM AND the
 * release flag `esm` is on (D-226: desks are hidden for the POC; off by default). The licence
 * stays the entitlement; the flag only hides unfinished work (ADR-058, rule 5f). The server
 * refuses the desk writes on its own while the flag is off, so this is never the only guard.
 */
export function useEsm(): boolean {
  const licensed = useLicence().has('esm');
  const released = useReleaseFlag('esm');
  return licensed && released;
}
