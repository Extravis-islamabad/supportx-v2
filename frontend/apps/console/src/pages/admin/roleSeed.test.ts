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
    expect(narrowed).toEqual([{ permission: 'incidents.view', kept: 'group', dropped: ['own'] }]);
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
});
