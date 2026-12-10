import { describe, expect, it } from 'vitest';

import type { RoleGrant } from '@supportx/api-client';

import { seedMatrix } from './roleSeed';

const grant = (permission: string, scope: string): RoleGrant =>
  ({ permission, scope, condition: null }) as RoleGrant;

describe('copying a role keeps one scope per permission, and says so (QA 2026-12-09, P1-19)', () => {
  it('keeps "Their groups" over "Own records" for a technician-like role, and names what it dropped', () => {
    const { matrix, narrowed } = seedMatrix([
      grant('incidents.view', 'own'),
      grant('incidents.view', 'group'),
      grant('incidents.create', 'all'),
    ]);
    expect(matrix['incidents.view']?.scope).toBe('group');
    expect(matrix['incidents.create']?.scope).toBe('all');
    expect(narrowed).toEqual([
      {
        permission: 'incidents.view',
        kept: 'group',
        dropped: [{ scope: 'own', conditional: false }],
      },
    ]);
  });

  it('reports nothing when every permission has one scope', () => {
    expect(seedMatrix([grant('a.view', 'own'), grant('b.view', 'all')]).narrowed).toEqual([]);
  });

  it('"all" wins over every other scope', () => {
    const { matrix } = seedMatrix([
      grant('x.view', 'group'),
      grant('x.view', 'all'),
      grant('x.view', 'own'),
    ]);
    expect(matrix['x.view']?.scope).toBe('all');
  });

  it('a site/group tie is explicit: no condition first, then site before group, in any order', () => {
    for (const grants of [
      [grant('t.view', 'group'), grant('t.view', 'site')],
      [grant('t.view', 'site'), grant('t.view', 'group')],
    ]) {
      expect(seedMatrix(grants).matrix['t.view']?.scope).toBe('site');
    }
    const conditional = { ...grant('t.view', 'site'), condition: { field: 'x' } } as RoleGrant;
    const { matrix, narrowed } = seedMatrix([conditional, grant('t.view', 'group')]);
    expect(matrix['t.view']?.scope).toBe('group'); // the plain grant reaches more at equal reach
    expect(narrowed[0]?.dropped).toEqual([{ scope: 'site', conditional: true }]);
  });
});
