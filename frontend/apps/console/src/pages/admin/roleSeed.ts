import type { RoleGrant } from '@supportx/api-client';

export type Matrix = Record<string, RoleGrant | undefined>;

// A custom role holds one scope per permission; a built-in role may hold two that reach different
// records (Technician: "Their groups" and "Own records"). A copy keeps the broadest and says what
// it dropped, never silently (QA 2026-12-09, P1-19).
const SCOPE_RANK: Record<string, number> = { all: 3, site: 2, group: 2, own: 1 };
// Ties are explicit (lane C, #887): at the same reach a grant without a condition wins (it
// reaches every such record), then this fixed order; never the order the grants arrived in.
const TIE_ORDER = ['all', 'site', 'group', 'own'];

/** Whether `a` is kept over `b`: broader reach, then no condition, then the fixed order. */
function better(a: RoleGrant, b: RoleGrant): boolean {
  const reach = (SCOPE_RANK[a.scope] ?? 0) - (SCOPE_RANK[b.scope] ?? 0);
  if (reach !== 0) return reach > 0;
  const plain = Number(a.condition == null) - Number(b.condition == null);
  if (plain !== 0) return plain > 0;
  return TIE_ORDER.indexOf(a.scope) < TIE_ORDER.indexOf(b.scope);
}

/** A dropped grant as the note names it: its scope, and whether it had a condition. */
export interface Dropped {
  scope: string;
  conditional: boolean;
}

export function seedMatrix(grants: readonly RoleGrant[]): {
  matrix: Matrix;
  narrowed: { permission: string; kept: string; dropped: Dropped[] }[];
} {
  const byPermission = new Map<string, RoleGrant[]>();
  for (const grant of grants) {
    byPermission.set(grant.permission, [...(byPermission.get(grant.permission) ?? []), grant]);
  }
  const matrix: Matrix = {};
  const narrowed: { permission: string; kept: string; dropped: Dropped[] }[] = [];
  for (const [permission, held] of byPermission) {
    const kept = held.reduce((best, grant) => (better(grant, best) ? grant : best));
    matrix[permission] = kept;
    const dropped = held
      .filter((g) => g !== kept)
      .map((g) => ({ scope: g.scope, conditional: g.condition != null }));
    if (dropped.length > 0) narrowed.push({ permission, kept: kept.scope, dropped });
  }
  return { matrix, narrowed };
}
