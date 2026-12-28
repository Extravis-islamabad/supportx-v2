/**
 * The console's first load, for its test mode only (WP-066 S2b): the app still registers every
 * label (`@supportx/labels/full`) until the console's screens load their own (after the 8 Jan
 * demo: incidents per tab). With `SX_LABELS=first` the console's tests start from this set, and a
 * label outside it fails the test that showed it, so the chunking starts from a measured map.
 *
 * The set: the portal's shell namespaces plus those the console's eager screens use (incidents,
 * requests, changes, problems, releases, tasks, home: the demo path and a technician's landing
 * page, the coordinator 12-23). CMDB, integrations and procurement load with their screens.
 */
import { startFromFirstLoad } from '../label';
import { en as ai } from '../resources/ai/en';
import { en as analytics } from '../resources/analytics/en';
import { en as announcements } from '../resources/announcements/en';
import { en as assets } from '../resources/assets/en';
import { en as audit } from '../resources/audit/en';
import { en as automation } from '../resources/automation/en';
import { en as errors } from '../resources/errors/en';
import { en as files } from '../resources/files/en';
import { en as identityAccess } from '../resources/identity_access/en';
import { en as knowledge } from '../resources/knowledge/en';
import { en as licensing } from '../resources/licensing/en';
import { en as metadata } from '../resources/metadata/en';
import { en as notifications } from '../resources/notifications/en';
import { en as organization } from '../resources/organization/en';
import { en as shared } from '../resources/shared/en';
import { en as sla } from '../resources/sla/en';
import { en as workItems } from '../resources/work_items/en';

/** The namespaces the console's first load would carry (the rest load with their screens). */
export const CONSOLE_FIRST_LOAD = [
  'shared',
  'errors',
  'work_items',
  'announcements',
  'files',
  'notifications',
  'ai',
  'analytics',
  'assets',
  'audit',
  'automation',
  'identity_access',
  'knowledge',
  'licensing',
  'metadata',
  'organization',
  'sla',
] as const;

/** Register the console's first load (tests only, under SX_LABELS=first). */
export function registerConsoleFirstLoad(): void {
  startFromFirstLoad({
    shared,
    errors,
    work_items: workItems,
    announcements,
    files,
    notifications,
    ai,
    analytics,
    assets,
    audit,
    automation,
    identity_access: identityAccess,
    knowledge,
    licensing,
    metadata,
    organization,
    sla,
  });
}

registerConsoleFirstLoad();
