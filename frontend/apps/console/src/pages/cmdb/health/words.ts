import type { CiHealth } from '@supportx/api-client';
import type { useLabel } from '@supportx/ui';

type Translate = ReturnType<typeof useLabel>;

/** The health in words for a screen reader ("Health from MonetX: Down, 2 open MonetX problems"). */
export function healthAria(t: Translate, health: CiHealth, since?: string): string {
  const state = t(`monitoring_health.${health.state}`);
  const words =
    health.problem_count > 0
      ? t('cmdb.health.aria_problems', { state, count: health.problem_count })
      : t('cmdb.health.aria', { state });
  // A map node has no tooltip, so its label says since when too (lane C's #746 note).
  return since === undefined
    ? words
    : t('cmdb.health.aria_since', {
        health: words,
        since: t('cmdb.health.since', { time: since }),
      });
}

/** Whether a chip shows for this health: a CI MonetX doesn't watch shows nothing. */
export function healthShown(health: CiHealth | undefined): health is CiHealth {
  return health !== undefined && health.state !== 'unmonitored';
}
