import { QueryClientProvider } from '@tanstack/react-query';
import { App as AntApp } from 'antd';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { fakeApi } from '@supportx/api-client/testing';
import { AppearanceProvider, createQueryClient, ErrorReporterProvider } from '@supportx/ui';

import { NotifyDialog } from './NotifyDialog';

// REQ-NTF-025: the count is previewed, then confirmed; the send names that count.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

describe('Notify (REQ-NTF-025)', () => {
  it('previews the count, then sends with it confirmed', async () => {
    const fake = fakeApi({
      'GET /api/v1/incidents/reply-templates': {
        body: [{ id: 'tpl-1', name: 'Fixed', kind: 'reply', bodies: { en: '<p>Fixed</p>' } }],
      },
      'POST /api/v1/problems/p-1/notify/preview': {
        body: { requesters: 3, technicians: 0, count: 3, left_out: 1, cap: 500 },
      },
      'POST /api/v1/problems/p-1/notify': {
        body: { requesters: 3, technicians: 0, left_out: 1, skipped: 0 },
      },
    });
    restore = fake.restore;
    render(
      <QueryClientProvider client={createQueryClient()}>
        <AppearanceProvider initialLocale="en">
          <ErrorReporterProvider>
            <AntApp>
              <NotifyDialog base="problems" recordId="p-1" open onClose={() => undefined} />
            </AntApp>
          </ErrorReporterProvider>
        </AppearanceProvider>
      </QueryClientProvider>,
    );
    fireEvent.change(await screen.findByTestId('notify-subject'), {
      target: { value: 'Mail is back' },
    });
    expect(screen.getByTestId('notify-ok')).toHaveProperty('disabled', true); // no message yet
    const picker = screen.getByTestId('notify-template').querySelector('input');
    if (picker === null) throw new Error('no template picker');
    fireEvent.mouseDown(picker);
    fireEvent.click(await screen.findByTitle('Fixed'));
    fireEvent.click(screen.getByTestId('notify-ok')); // first: count who it reaches
    expect((await screen.findByTestId('notify-count')).textContent).toContain(
      'This reaches 3 people, each once.',
    );
    fireEvent.click(screen.getByTestId('notify-ok')); // then: send, with that count
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/problems/p-1/notify')).toHaveLength(1);
    });
    expect(fake.find('POST', '/api/v1/problems/p-1/notify')[0]?.body).toEqual({
      sets: ['linked_requesters'],
      title: 'Mail is back',
      body: null,
      template_id: 'tpl-1',
      expected_count: 3,
    });
  });
});
