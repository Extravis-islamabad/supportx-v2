import { useQueryClient } from '@tanstack/react-query';
import { useMemo } from 'react';

import { monitoringKeys, useCiHealth, type CiHealthAnswer } from '@supportx/api-client';
import { refreshQueries, useListChannel } from '@supportx/realtime';
import { useLicence } from '@supportx/ui';

const COVERS = [monitoringKeys.health];

/**
 * Live health of the CIs a screen shows (REQ-CMDB-012 AC1). Read in batches of 200, again every
 * 30 s while the screen is visible (which also keeps the CIs watched by the server), and at once
 * when the CMDB list channel names a shown CI: the server's `HealthChanged` reaches that channel
 * with the CI's ID (`fields: ["health"]` on the record channel). One channel for the whole set,
 * never one per node. Without the MonetX licence nothing is asked (the server would only answer
 * `unmonitored`).
 */
export function useLiveCiHealth(
  ciIds: readonly string[],
  options: { listen?: boolean } = {},
): CiHealthAnswer {
  const queryClient = useQueryClient();
  const { has } = useLicence();
  const licensed = has('monetx_integration');
  const listen = options.listen ?? true;
  const ids = useMemo(() => new Set(ciIds), [ciIds]);
  useListChannel(
    licensed && listen && ids.size > 0 ? 'cmdb' : null,
    (message) => {
      if (message.covered === true) return; // a refresh: `covers` refetched health
      if (message.ids.some((id) => ids.has(id))) refreshQueries(queryClient, monitoringKeys.health);
    },
    { covers: COVERS },
  );
  return useCiHealth(ciIds, licensed);
}
