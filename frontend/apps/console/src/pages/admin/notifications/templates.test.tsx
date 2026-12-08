import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { fakeSession } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from '../../../App';
import { consoleApi } from '../../../test/api';

// WP-056 S1 (REQ-NTF-011, REQ-NTF-013): Admin › Notification templates.

let restore: () => void = () => undefined;
function api(...args: Parameters<typeof consoleApi>) {
  const fake = consoleApi(...args);
  restore = fake.restore;
  return fake;
}
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const ADMIN = fakeSession({ roles: ['tenant_admin'] });
const EVENT = 'incident.assigned';
const ONE = `/api/v1/notifications/templates/${EVENT}/en`;
const SHIPPED = {
  subject: 'Assigned: {{ record.display_id }}',
  body: 'Hello {{ recipient.name }}',
  in_app: '{{ record.display_id }} is yours',
};
const summary = (over: Record<string, unknown> = {}) => ({
  event_code: EVENT,
  record_type: 'incident',
  category: 'assignment',
  language: 'en',
  version: 0,
  is_default: true,
  new_default_available: false,
  locked: false,
  updated_at: null,
  updated_by: null,
  ...over,
});
const template = (over: Record<string, unknown> = {}) => ({
  ...summary(over),
  texts: SHIPPED,
  shipped: SHIPPED,
  variables: [
    { name: 'record.display_id', label: 'notification_variable.record.display_id' },
    { name: 'requester.name', label: 'notification_variable.requester.name' },
  ],
  ...over,
});

function routes(extra: Record<string, unknown> = {}) {
  return {
    'GET /api/v1/notifications/templates': { body: [summary()] },
    [`GET ${ONE}`]: { body: template() },
    [`GET ${ONE}/versions`]: { body: [] },
    'GET /api/v1/notifications/layout/en': {
      body: { language: 'en', header: '', footer: '', version: 0 },
    },
    ...extra,
  } as NonNullable<Parameters<typeof consoleApi>[0]>['routes'];
}

async function openEditor() {
  window.history.pushState({}, '', '/admin/notification-templates');
  render(<App />);
  fireEvent.click(await screen.findByTestId(`template-open-${EVENT}`));
  return screen.findByTestId('template-body');
}

describe('Admin › Notification templates', () => {
  it('lists every event with its state, by name, never by code', async () => {
    api({
      me: ADMIN,
      routes: routes({
        'GET /api/v1/notifications/templates': {
          body: [summary({ version: 3, is_default: false, new_default_available: true })],
        },
      }),
    });
    window.history.pushState({}, '', '/admin/notification-templates');
    render(<App />);
    const table = await screen.findByTestId('notification-templates');
    expect(table.textContent).not.toContain(EVENT);
    expect(await screen.findByTestId(`template-new-default-${EVENT}`)).toBeTruthy();
  });

  it('REQ-NTF-011 AC1: the picker inserts a variable where the cursor was', async () => {
    api({ me: ADMIN, routes: routes() });
    const body = (await openEditor()) as HTMLTextAreaElement;
    fireEvent.focus(body);
    body.setSelectionRange(0, 0);
    fireEvent.click(body);
    const picker = screen.getByTestId('template-variable-picker');
    fireEvent.mouseDown(picker.querySelector('input') ?? picker);
    fireEvent.click(await screen.findByText('Requester › Name'));
    await waitFor(() => {
      expect(body.value.startsWith('{{ requester.name }}')).toBe(true);
    });
  });

  it('AC3: a refused save says what to fix in words, and sends If-Match', async () => {
    const fake = api({
      me: ADMIN,
      routes: routes({
        [`PUT ${ONE}`]: {
          status: 422,
          body: {
            type: 'urn:supportx:problem:validation_failed',
            title: 'Unprocessable Entity',
            status: 422,
            code: 'validation_failed',
            message_key: 'errors.validation_failed',
            params: {},
            errors: [
              {
                field: 'body.body',
                code: 'template_variable_unknown',
                message_key: 'errors.field.template_variable_unknown',
                params: { variable: 'record.secret' },
              },
            ],
          },
        },
      }),
    });
    await openEditor();
    fireEvent.click(screen.getByTestId('template-save'));
    await waitFor(() => {
      expect(fake.find('PUT', ONE)).toHaveLength(1);
    });
    expect(fake.find('PUT', ONE)[0]?.headers.get('If-Match')).toBe('"0"');
    const drawer = screen.getByTestId('template-drawer');
    await waitFor(() => {
      expect(drawer.textContent).toContain('is not a value this notification has');
    });
    expect(drawer.textContent).not.toContain('template_variable_unknown');
  });

  it("rule c: another admin's change reaches the list live", async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    const fake = api({ me: ADMIN, routes: routes() });
    window.history.pushState({}, '', '/admin/notification-templates');
    render(<App />);
    await screen.findByTestId('notification-templates');
    const before = fake.find('GET', '/api/v1/notifications/templates').length;
    act(() => {
      realtime.publish(':broadcast', { type: 'notifications.templates_changed', ids: [] });
    });
    await waitFor(() => {
      expect(fake.find('GET', '/api/v1/notifications/templates').length).toBeGreaterThan(before);
    });
  });

  it('a security notice is read only and says why', async () => {
    api({
      me: ADMIN,
      routes: routes({
        'GET /api/v1/notifications/templates': { body: [summary({ locked: true })] },
        [`GET ${ONE}`]: { body: template({ locked: true }) },
      }),
    });
    await openEditor();
    const drawer = screen.getByTestId('template-drawer');
    expect(within(drawer).queryByTestId('template-save')).toBeNull();
    expect(drawer.textContent).toContain('This is a security notice');
  });

  it("lane C: another admin's save keeps this person's typing and says so; a clean editor follows", async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    let current = template();
    api({ me: ADMIN, routes: routes({ [`GET ${ONE}`]: () => ({ body: current }) }) });
    await openEditor();
    const subject = screen.getByTestId('template-subject');
    fireEvent.change(subject, { target: { value: 'My draft' } });
    current = template({
      version: 1,
      is_default: false,
      texts: { ...SHIPPED, subject: 'Their subject' },
    });
    act(() => {
      realtime.publish(':broadcast', { type: 'notifications.templates_changed', ids: [] });
    });
    expect(await screen.findByTestId('template-changed-elsewhere')).toBeTruthy();
    expect(screen.getByTestId<HTMLInputElement>('template-subject').value).toBe('My draft');
    fireEvent.click(screen.getByTestId('template-load-theirs'));
    await waitFor(() => {
      expect(screen.getByTestId<HTMLInputElement>('template-subject').value).toBe('Their subject');
    });
    expect(screen.queryByTestId('template-changed-elsewhere')).toBeNull();
    // Untouched now: the next change elsewhere simply shows.
    current = template({
      version: 2,
      is_default: false,
      texts: { ...SHIPPED, subject: 'Second change' },
    });
    act(() => {
      realtime.publish(':broadcast', { type: 'notifications.templates_changed', ids: [] });
    });
    await waitFor(() => {
      expect(screen.getByTestId<HTMLInputElement>('template-subject').value).toBe('Second change');
    });
    expect(screen.queryByTestId('template-changed-elsewhere')).toBeNull();
  });

  it('lane C: a second insert goes after the first', async () => {
    api({ me: ADMIN, routes: routes() });
    const body = (await openEditor()) as HTMLTextAreaElement;
    fireEvent.focus(body);
    body.setSelectionRange(0, 0);
    fireEvent.click(body);
    const picker = screen.getByTestId('template-variable-picker');
    for (const name of ['Requester › Name', 'Record › ID']) {
      fireEvent.mouseDown(picker.querySelector('input') ?? picker);
      const options = await screen.findAllByText(name);
      fireEvent.click(options[options.length - 1] ?? picker);
    }
    await waitFor(() => {
      expect(body.value.startsWith('{{ requester.name }}{{ record.display_id }}')).toBe(true);
    });
  });

  it("lane C: the person's own save is no conflict; the next save sends the new version", async () => {
    let current = template();
    const fake = api({
      me: ADMIN,
      routes: routes({
        [`GET ${ONE}`]: () => ({ body: current }),
        [`PUT ${ONE}`]: (call: { body: unknown }) => {
          const sent = (call.body ?? {}) as Record<string, string>;
          current = template({
            version: current.version + 1,
            is_default: false,
            texts: { ...SHIPPED, ...sent },
          });
          return { body: current };
        },
      }),
    });
    await openEditor();
    fireEvent.change(screen.getByTestId('template-subject'), { target: { value: 'Mine 1' } });
    fireEvent.click(screen.getByTestId('template-save'));
    await waitFor(() => {
      expect(fake.find('PUT', ONE)).toHaveLength(1);
    });
    await waitFor(() => {
      expect(fake.find('GET', ONE).length).toBeGreaterThan(1);
    });
    expect(screen.queryByTestId('template-changed-elsewhere')).toBeNull();
    fireEvent.change(screen.getByTestId('template-subject'), { target: { value: 'Mine 2' } });
    fireEvent.click(screen.getByTestId('template-save'));
    await waitFor(() => {
      expect(fake.find('PUT', ONE)).toHaveLength(2);
    });
    expect(fake.find('PUT', ONE)[0]?.headers.get('If-Match')).toBe('"0"');
    expect(fake.find('PUT', ONE)[1]?.headers.get('If-Match')).toBe('"1"');
  });
});
