import { afterEach, describe, expect, it } from 'vitest';

import { api, call, onPreviewEnded, PREVIEW_HEADER, previewApplies, setPreviewId } from './client';
import { fakeApi, problem } from './testing';

// PRT-032 (lane B's condition 3): the preview header on every call but the session layer's
// (except /auth/me) and the preview's own; only preview_ended tells the app the preview is over.

describe('a portal preview', () => {
  let restore: () => void = () => undefined;
  afterEach(() => {
    restore();
    setPreviewId(null);
  });

  it('goes on every call but the session layer and the preview routes', () => {
    expect(previewApplies('/api/v1/catalog/items')).toBe(true);
    expect(previewApplies('/api/v1/auth/me')).toBe(true);
    expect(previewApplies('/api/v1/auth/logout')).toBe(false);
    expect(previewApplies('/api/v1/auth/sessions')).toBe(false);
    expect(previewApplies('/api/v1/identity/previews/claim')).toBe(false);
    expect(previewApplies('/api/v1/identity/previews/p1/end')).toBe(false);
  });

  it('sends the header while set, and says when the server ended the preview', async () => {
    const fake = fakeApi({
      'GET /api/v1/catalog/items': { body: [] },
      'GET /api/v1/portal/summary': {
        status: 403,
        body: problem(403, 'preview_ended'),
      },
      'POST /api/v1/auth/logout': { status: 204 },
    });
    restore = fake.restore;
    const ended: string[] = [];
    const stop = onPreviewEnded((code) => ended.push(code));
    setPreviewId('p1');
    await call(api.GET('/api/v1/catalog/items', {}));
    await call(api.POST('/api/v1/auth/logout')).catch(() => undefined);
    await call(api.GET('/api/v1/portal/summary')).catch(() => undefined);
    stop();
    const [items, logout] = fake.calls;
    expect(items?.headers.get(PREVIEW_HEADER)).toBe('p1');
    expect(logout?.headers.get(PREVIEW_HEADER)).toBeNull();
    expect(ended).toEqual(['preview_ended']);
  });
});
