import { useQuery } from '@tanstack/react-query';

import { api, call } from './client';
import type { components } from './schema';

// Orders of several catalogue items (WP-047b S4b; REQ-SR-013): one submission, one request per
// item. Reading one shows only the requests this person may see, counted over those only.
export type ServiceRequestOrder = components['schemas']['RequestOrderOut'];
export type ServiceRequestOrderItem = components['schemas']['RequestOrderItemOut'];

export const orderKeys = {
  all: ['service-request-orders'] as const,
  detail: (id: string) => ['service-request-orders', id] as const,
};

/** One order (404: none of its requests is yours to see, and it isn't yours). */
export function useServiceRequestOrder(id: string | null | undefined) {
  return useQuery({
    queryKey: orderKeys.detail(id ?? ''),
    queryFn: () =>
      call(
        api.GET('/api/v1/service-requests/orders/{order_id}', {
          params: { path: { order_id: id ?? '' } },
        }),
      ),
    enabled: id !== null && id !== undefined && id !== '',
    retry: false,
  });
}
