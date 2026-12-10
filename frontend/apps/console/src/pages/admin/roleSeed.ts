import type { RoleGrant } from '@supportx/api-client';

export type Matrix = Record<string, RoleGrant | undefined>;

// A custom role holds one scope per permission; a built-in role may hold two that reach different
// records (Technician: "Their groups" and "Own records"). A copy keeps the broadest and says what
// it dropped, never silently (QA 2026-12-09, P1-19).
const SCOPE_RANK: Record<string, number> = { all: 3, site: 2, group: 2, own: 1 };

/** The grants as one per permission (the broadest kept), and those that had more than one. */
export function seedMatrix(grants: readonly RoleGrant[]): {
  matrix: Matrix;
  narrowed: { permission: string; kept: string; dropped: string[] }[];
} {
  const byPermission = new Map<string, RoleGrant[]>();
  for (const grant of grants) {
    byPermission.set(grant.permission, [...(byPermission.get(grant.permission) ?? []), grant]);
  }
  const matrix: Matrix = {};
  const narrowed: { permission: string; kept: string; dropped: string[] }[] = [];
  for (const [permission, held] of byPermission) {
    const kept = held.reduce((best, grant) =>
      (SCOPE_RANK[grant.scope] ?? 0) > (SCOPE_RANK[best.scope] ?? 0) ? grant : best,
    );
    matrix[permission] = kept;
    const dropped = held.filter((g) => g !== kept).map((g) => g.scope);
    if (dropped.length > 0) narrowed.push({ permission, kept: kept.scope, dropped });
  }
  return { matrix, narrowed };
}
