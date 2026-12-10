import { devSubscription, fixtures } from './stack';

/**
 * After the suite: remove the scroll-test rows, and put Other Company back on its seeded plan in
 * case the read-only test was interrupted before its own restore (same values as db-seed).
 *
 * The tenant-address callbacks stay: they are the dev tenants' real hosts, which the seeds now
 * register through the D-190 job too, so removing them here would break signing in on
 * demo.localhost after a run (QA 2026-12-09, P3-07).
 */
export default function globalTeardown(): void {
  fixtures('delete');
  devSubscription('other', '--expires never --status active --technicians 2');
}
