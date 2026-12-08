import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, describe, expect, it } from 'vitest';

import { consoleApi, fakeSession } from '../../test/api';
import { editShare, useDraftOutcome } from './draftOutcome';

// REQ-AI-034 AC2: what the person did with an AI draft, measured when the reply is sent.

const CALL = '01900000-0000-7000-8000-00000000c001';
let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

function sending() {
  const fake = consoleApi({
    me: fakeSession({ roles: ['technician'] }),
    routes: { [`POST /api/v1/ai/calls/${CALL}/outcome`]: { status: 204 } },
  });
  restore = fake.restore;
  const client = new QueryClient();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  const rendered = renderHook(() => useDraftOutcome(), { wrapper });
  return { fake, hook: rendered.result, unmount: rendered.unmount };
}

describe('editShare', () => {
  it('is 0 for the draft sent as it was, words added around it included', () => {
    expect(editShare('We are on it.', 'We are on it.')).toBe(0);
    expect(editShare('We are on it.', 'Hello Sara, We are on it. Regards')).toBe(0);
  });

  it('counts the draft words not kept, in order', () => {
    expect(editShare('one two three four', 'one two four')).toBe(25);
    expect(editShare('one two three four', 'something else entirely')).toBe(100);
    expect(editShare('a b c d', 'd c b a')).toBe(75); // one word kept in order
  });

  it('is 0 for an empty draft and stays bounded for long text', () => {
    expect(editShare('', 'anything')).toBe(0);
    const long = Array.from({ length: 5000 }, (_, i) => `w${String(i)}`).join(' ');
    expect(editShare(long, long)).toBe(0);
  });
});

describe('useDraftOutcome', () => {
  it('records "edited" with the share when the sent reply changed the draft', async () => {
    const { fake, hook } = sending();
    act(() => {
      hook.current.used(CALL, 'one two three four');
      hook.current.sent('<p>one two four</p>');
    });
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/ai/calls/${CALL}/outcome`)[0]?.body).toEqual({
        outcome: 'edited',
        edit_ratio: 25,
      });
    });
  });

  it('records "accepted" for the draft sent unchanged, and nothing for a reply without one', async () => {
    const { fake, hook } = sending();
    act(() => {
      hook.current.sent('<p>typed by hand</p>'); // no draft used: nothing to record
      hook.current.used(CALL, 'We are on it.');
      hook.current.sent('<p>We are on it.</p>');
      hook.current.sent('<p>a second reply</p>'); // settled once
    });
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/ai/calls/${CALL}/outcome`)).toHaveLength(1);
    });
    expect(fake.find('POST', `/api/v1/ai/calls/${CALL}/outcome`)[0]?.body).toEqual({
      outcome: 'accepted',
    });
  });

  it('a draft inserted, cleared and replaced by other words records "discarded" (lane A)', async () => {
    const { fake, hook } = sending();
    act(() => {
      hook.current.used(CALL, 'We are on it.');
      hook.current.sent('<p>Something I wrote myself</p>');
    });
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/ai/calls/${CALL}/outcome`)[0]?.body).toEqual({
        outcome: 'discarded',
      });
    });
  });

  it('a draft inserted and never sent records nothing, never "accepted" (lane A)', async () => {
    const { fake, hook, unmount } = sending();
    act(() => {
      hook.current.used(CALL, 'We are on it.');
    });
    unmount(); // the page left with the draft unsent
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(fake.find('POST', `/api/v1/ai/calls/${CALL}/outcome`)).toHaveLength(0);
  });
});
