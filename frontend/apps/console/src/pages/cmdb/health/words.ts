import type { CiHealth } from '@supportx/api-client';
import type { useLabel } from '@supportx/ui';

type Translate = ReturnType<typeof useLabel>;

/** The health in words for a screen reader ("Health from MonetX: Down, 2 open MonetX problems"). */
export function healthAria(t: Translate, health: CiHealth): string {
  const state = t(`monitoring_health.${health.state}`);
  return health.problem_count > 0
    ? t('cmdb.health.aria_problems', { state, count: health.problem_count })
    : t('cmdb.health.aria', { state });
}

/** Whether a chip shows for this health: a CI MonetX doesn't watch shows nothing. */
export function healthShown(health: CiHealth | undefined): health is CiHealth {
  return health !== undefined && health.state !== 'unmonitored';
}
