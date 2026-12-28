/**
 * The portal's first load (WP-066 S2a): the English labels its shell renders before any screen
 * loads (the header, menu, notices, the notification bell's events, error toasts, the home page
 * and My requests), registered at import. Every other namespace arrives with the screen that uses
 * it (`withLabels` in the portal's router); a language switch loads only the namespaces in use.
 *
 *     import '@supportx/labels/first/portal';
 */
import { startFromFirstLoad } from '../label';
import { en as announcements } from '../resources/announcements/en';
import { en as errors } from '../resources/errors/en';
import { en as files } from '../resources/files/en';
import { en as knowledge } from '../resources/knowledge/en';
import { en as notifications } from '../resources/notifications/en';
import { en as shared } from '../resources/shared/en';
import { en as workItems } from '../resources/work_items/en';

/** The namespaces the portal's first load carries (the rest load with their screens). */
export const PORTAL_FIRST_LOAD = [
  'shared',
  'errors',
  'work_items',
  'announcements',
  'files',
  'knowledge',
  'notifications',
] as const;

/** Register the portal's first load (at import; tests call it again after forgetting). */
export function registerPortalFirstLoad(): void {
  startFromFirstLoad({
    shared,
    errors,
    work_items: workItems,
    announcements,
    files,
    knowledge,
    notifications,
  });
}

registerPortalFirstLoad();
