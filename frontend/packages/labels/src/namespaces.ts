import type { Locale } from './label';

// WP-066: each module's labels, one chunk per language, so an app's first load carries only the
// namespaces its shell needs and the rest arrive with the screens that use them. Vite makes a
// chunk of each dynamic import below. The joined dictionaries (`resources/en.ts`, ar, ur) stay
// for types (`LabelKey`), the backend label checks and the mobile app.

type Dictionary = object; // a flat key → text map

/** Every label namespace: the module folders under resources/. */
export const NAMESPACES = [
  'shared',
  'ai',
  'analytics',
  'announcements',
  'assets',
  'audit',
  'automation',
  'cmdb',
  'discovery',
  'errors',
  'files',
  'identity_access',
  'integrations',
  'knowledge',
  'licensing',
  'metadata',
  'notifications',
  'organization',
  'procurement',
  'sla',
  'work_items',
] as const;
export type Namespace = (typeof NAMESPACES)[number];

export const NAMESPACE_LOADERS: Record<Namespace, Record<Locale, () => Promise<Dictionary>>> = {
  shared: {
    en: () => import('./resources/shared/en.ts').then((m) => m.en),
    ar: () => import('./resources/shared/ar.ts').then((m) => m.ar),
    ur: () => import('./resources/shared/ur.ts').then((m) => m.ur),
  },
  ai: {
    en: () => import('./resources/ai/en.ts').then((m) => m.en),
    ar: () => import('./resources/ai/ar.ts').then((m) => m.ar),
    ur: () => import('./resources/ai/ur.ts').then((m) => m.ur),
  },
  analytics: {
    en: () => import('./resources/analytics/en.ts').then((m) => m.en),
    ar: () => import('./resources/analytics/ar.ts').then((m) => m.ar),
    ur: () => import('./resources/analytics/ur.ts').then((m) => m.ur),
  },
  announcements: {
    en: () => import('./resources/announcements/en.ts').then((m) => m.en),
    ar: () => import('./resources/announcements/ar.ts').then((m) => m.ar),
    ur: () => import('./resources/announcements/ur.ts').then((m) => m.ur),
  },
  assets: {
    en: () => import('./resources/assets/en.ts').then((m) => m.en),
    ar: () => import('./resources/assets/ar.ts').then((m) => m.ar),
    ur: () => import('./resources/assets/ur.ts').then((m) => m.ur),
  },
  audit: {
    en: () => import('./resources/audit/en.ts').then((m) => m.en),
    ar: () => import('./resources/audit/ar.ts').then((m) => m.ar),
    ur: () => import('./resources/audit/ur.ts').then((m) => m.ur),
  },
  automation: {
    en: () => import('./resources/automation/en.ts').then((m) => m.en),
    ar: () => import('./resources/automation/ar.ts').then((m) => m.ar),
    ur: () => import('./resources/automation/ur.ts').then((m) => m.ur),
  },
  cmdb: {
    en: () => import('./resources/cmdb/en.ts').then((m) => m.en),
    ar: () => import('./resources/cmdb/ar.ts').then((m) => m.ar),
    ur: () => import('./resources/cmdb/ur.ts').then((m) => m.ur),
  },
  discovery: {
    en: () => import('./resources/discovery/en.ts').then((m) => m.en),
    ar: () => import('./resources/discovery/ar.ts').then((m) => m.ar),
    ur: () => import('./resources/discovery/ur.ts').then((m) => m.ur),
  },
  errors: {
    en: () => import('./resources/errors/en.ts').then((m) => m.en),
    ar: () => import('./resources/errors/ar.ts').then((m) => m.ar),
    ur: () => import('./resources/errors/ur.ts').then((m) => m.ur),
  },
  files: {
    en: () => import('./resources/files/en.ts').then((m) => m.en),
    ar: () => import('./resources/files/ar.ts').then((m) => m.ar),
    ur: () => import('./resources/files/ur.ts').then((m) => m.ur),
  },
  identity_access: {
    en: () => import('./resources/identity_access/en.ts').then((m) => m.en),
    ar: () => import('./resources/identity_access/ar.ts').then((m) => m.ar),
    ur: () => import('./resources/identity_access/ur.ts').then((m) => m.ur),
  },
  integrations: {
    en: () => import('./resources/integrations/en.ts').then((m) => m.en),
    ar: () => import('./resources/integrations/ar.ts').then((m) => m.ar),
    ur: () => import('./resources/integrations/ur.ts').then((m) => m.ur),
  },
  knowledge: {
    en: () => import('./resources/knowledge/en.ts').then((m) => m.en),
    ar: () => import('./resources/knowledge/ar.ts').then((m) => m.ar),
    ur: () => import('./resources/knowledge/ur.ts').then((m) => m.ur),
  },
  licensing: {
    en: () => import('./resources/licensing/en.ts').then((m) => m.en),
    ar: () => import('./resources/licensing/ar.ts').then((m) => m.ar),
    ur: () => import('./resources/licensing/ur.ts').then((m) => m.ur),
  },
  metadata: {
    en: () => import('./resources/metadata/en.ts').then((m) => m.en),
    ar: () => import('./resources/metadata/ar.ts').then((m) => m.ar),
    ur: () => import('./resources/metadata/ur.ts').then((m) => m.ur),
  },
  notifications: {
    en: () => import('./resources/notifications/en.ts').then((m) => m.en),
    ar: () => import('./resources/notifications/ar.ts').then((m) => m.ar),
    ur: () => import('./resources/notifications/ur.ts').then((m) => m.ur),
  },
  organization: {
    en: () => import('./resources/organization/en.ts').then((m) => m.en),
    ar: () => import('./resources/organization/ar.ts').then((m) => m.ar),
    ur: () => import('./resources/organization/ur.ts').then((m) => m.ur),
  },
  procurement: {
    en: () => import('./resources/procurement/en.ts').then((m) => m.en),
    ar: () => import('./resources/procurement/ar.ts').then((m) => m.ar),
    ur: () => import('./resources/procurement/ur.ts').then((m) => m.ur),
  },
  sla: {
    en: () => import('./resources/sla/en.ts').then((m) => m.en),
    ar: () => import('./resources/sla/ar.ts').then((m) => m.ar),
    ur: () => import('./resources/sla/ur.ts').then((m) => m.ur),
  },
  work_items: {
    en: () => import('./resources/work_items/en.ts').then((m) => m.en),
    ar: () => import('./resources/work_items/ar.ts').then((m) => m.ar),
    ur: () => import('./resources/work_items/ur.ts').then((m) => m.ur),
  },
};
