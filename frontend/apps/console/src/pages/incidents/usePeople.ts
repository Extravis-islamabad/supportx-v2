import { useUsers } from '@supportx/api-client';

import { shownName, useHiddenPersonLabel } from '../../maskedPeople';

/** People's shown names by ID, fetched in one call (masked names read as a stand-in, D-180). */
export function usePeople(ids: (string | null | undefined)[]): Map<string, string> {
  const hidden = useHiddenPersonLabel(); // D-180: masked names read as a stand-in
  const wanted = [...new Set(ids.filter((id): id is string => typeof id === 'string'))].sort();
  const users = useUsers(
    { filter: { field: 'id', op: 'in', value: wanted }, limit: 100 },
    wanted.length > 0,
  );
  return new Map(
    (users.data?.pages ?? [])
      .flatMap((page) => page.items)
      .map((u) => [u.id, shownName(u.display_name, hidden)]),
  );
}
