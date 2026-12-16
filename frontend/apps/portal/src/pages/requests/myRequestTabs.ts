import type { Feature } from '@supportx/api-client';
import type { LabelKey } from '@supportx/labels';

/** The kinds of request a person raises, each its own list; one "My requests" over them (G1). */
export const MY_REQUEST_TABS: { path: string; labelKey: LabelKey; feature?: Feature }[] = [
  { path: '/requests', labelKey: 'portal.my_requests.issues' },
  {
    path: '/service-requests',
    labelKey: 'portal.my_requests.service_requests',
    feature: 'service_request',
  },
  { path: '/changes', labelKey: 'portal.my_requests.changes', feature: 'change' },
];
