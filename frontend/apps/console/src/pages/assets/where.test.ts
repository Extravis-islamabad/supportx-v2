import { describe, expect, it } from 'vitest';

import { bulkChanges } from './batch';
import { bodyOf, draftOf } from './draft';

// BID-005 (0293): an asset's site and where in it (building, floor, room), saved and bulk-set.
describe('where an asset is', () => {
  it('a new asset sends its site, building, floor and room; blanks are left out', () => {
    const draft = {
      ...draftOf(null),
      name: 'Branch laptop',
      product_id: 'p1',
      site_id: 's1',
      building: ' Tower B ',
      floor: '3',
      room: '',
    };
    const body = bodyOf(draft);
    expect(body).toMatchObject({ site_id: 's1', building: 'Tower B', floor: '3' });
    expect(body).not.toHaveProperty('room');
  });

  it('a change sends only what moved, and a cleared room as null', () => {
    const before = { ...draftOf(null), name: 'A', product_id: 'p1', floor: '3', room: '301' };
    const after = { ...before, floor: '4', room: '' };
    expect(bodyOf(after, before)).toEqual({ floor: '4', room: null });
  });

  it('a bulk edit sets the building, floor and room typed, and nothing left empty', () => {
    const changes = bulkChanges('edit', {
      location: '',
      building: 'Annex',
      floor: ' 1 ',
      room: '',
      costCentre: '',
      glCode: '',
      reason: '',
      holderKind: 'none',
    });
    expect(changes).toEqual({ building: 'Annex', floor: '1' });
  });

  it('BID-011: a bulk assignment to a location sends where in its site, and only that', () => {
    expect(
      bulkChanges('assign', {
        location: '',
        building: 'HQ',
        floor: '',
        room: ' 204 ',
        costCentre: '',
        glCode: '',
        reason: '',
        holderKind: 'location',
        holderId: 's1',
      }),
    ).toEqual({ holder_kind: 'location', holder_id: 's1', building: 'HQ', room: '204' });
    expect(
      bulkChanges('assign', {
        location: '',
        building: 'HQ',
        costCentre: '',
        glCode: '',
        reason: '',
        holderKind: 'user',
        holderId: 'u1',
      }),
    ).toEqual({ holder_kind: 'user', holder_id: 'u1' });
  });
});
