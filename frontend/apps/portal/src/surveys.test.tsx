import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { fakeApi, fakeEntitlements, fakeSession } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from './App';

// Survey engine SV2c (REQ-PRT-012, D-191): answering in the portal and through the mail link.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
  window.history.pushState({}, '', '/');
});

const ME = fakeSession({ user_type: 'requester', roles: ['requester'] });
const SURVEY = {
  language: 'en',
  name: 'After closure',
  intro: '',
  thanks: '',
  scale: [
    { code: 'poor', label: 'Poor' },
    { code: 'good', label: 'Good' },
  ],
  questions: [
    {
      key: 'overall',
      kind: 'rating',
      label: 'How did we do?',
      required: true,
      options: [],
      conditional: false,
      show_when: null,
    },
    {
      key: 'why',
      kind: 'text',
      label: 'What went wrong?',
      required: false,
      options: [],
      conditional: true,
      show_when: { field: 'answers.overall', op: 'eq', value: 'poor' },
    },
  ],
};
const INVITE = {
  invite_id: '01900000-0000-7000-8000-00000000f501',
  work_item_id: '01900000-0000-7000-8000-00000000f001',
  expires_at: '2026-12-17T10:00:00Z',
  survey: SURVEY,
};
const ANSWERED = {
  status: 409,
  body: {
    type: 'about:blank',
    title: 'Conflict',
    status: 409,
    code: 'survey_already_answered',
    message_key: 'errors.survey_already_answered',
    params: {},
    errors: [],
  },
};

function portal(routes: Record<string, unknown>) {
  const fake = fakeApi({
    'GET /api/v1/auth/me': { body: ME },
    'GET /api/v1/entitlements': { body: fakeEntitlements() },
    'GET /api/v1/announcements/feed': { body: { items: [], next_change_in_seconds: null } },
    ...routes,
  });
  restore = fake.restore;
  return fake;
}

describe('portal: your surveys', () => {
  // REQ-ADM-070 AC1 ("what went wrong?" only after a poor rating) and AC2's browser half (the
  // send button stays disabled until the required rating is chosen).
  it('a new survey shows live; the follow-up shows only when its condition holds', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    window.history.pushState({}, '', '/surveys');
    let rows: unknown[] = [];
    const fake = portal({
      'GET /api/v1/portal/surveys': () => ({ body: rows }),
      [`POST /api/v1/portal/surveys/${INVITE.invite_id}/answer`]: { status: 204 },
    });
    render(<App />);
    expect(await screen.findByText('No surveys for you right now.')).toBeTruthy();
    rows = [INVITE];
    act(() => {
      realtime.publish(`:user:${ME.user.id}`, {
        type: 'work_items.my_surveys_changed',
        ids: [INVITE.invite_id],
      });
    });
    expect(await screen.findByText('After closure')).toBeTruthy();
    // The choices are named by their question for screen readers (lane C).
    expect(screen.getByRole('radiogroup', { name: 'How did we do?' })).toBeTruthy();
    const form = `portal-survey-form-${INVITE.invite_id}`;
    expect(screen.getByTestId(`${form}-send`).hasAttribute('disabled')).toBe(true);
    expect(screen.queryByText('What went wrong?')).toBeNull();
    fireEvent.click(screen.getByText('Good'));
    expect(screen.queryByText('What went wrong?')).toBeNull();
    fireEvent.click(screen.getByText('Poor'));
    fireEvent.change(await screen.findByTestId(`${form}-q-why`), {
      target: { value: 'Too slow' },
    });
    fireEvent.click(screen.getByTestId(`${form}-send`));
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/portal/surveys/${INVITE.invite_id}/answer`)).toHaveLength(
        1,
      );
    });
    const [call] = fake.find('POST', `/api/v1/portal/surveys/${INVITE.invite_id}/answer`);
    expect(call?.body).toEqual({ answers: { overall: 'poor', why: 'Too slow' } });
    expect(await screen.findByTestId('portal-survey-thanks')).toBeTruthy();
  });

  it('a hidden follow-up is never sent, even after it was typed', async () => {
    window.history.pushState({}, '', '/surveys');
    const fake = portal({
      'GET /api/v1/portal/surveys': { body: [INVITE] },
      [`POST /api/v1/portal/surveys/${INVITE.invite_id}/answer`]: { status: 204 },
    });
    render(<App />);
    const form = `portal-survey-form-${INVITE.invite_id}`;
    fireEvent.click(await screen.findByText('Poor'));
    fireEvent.change(await screen.findByTestId(`${form}-q-why`), {
      target: { value: 'Too slow' },
    });
    fireEvent.click(screen.getByText('Good'));
    fireEvent.click(screen.getByTestId(`${form}-send`));
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/portal/surveys/${INVITE.invite_id}/answer`)).toHaveLength(
        1,
      );
    });
    const [call] = fake.find('POST', `/api/v1/portal/surveys/${INVITE.invite_id}/answer`);
    expect(call?.body).toEqual({ answers: { overall: 'good' } });
  });
});

describe('portal: your surveys in their own words (ADM-072)', () => {
  // Lane C's #1001 review: the signed-in page too, not only the link page.
  it('thanks in the survey own words and sends the reader language', async () => {
    window.history.pushState({}, '', '/surveys');
    const fake = portal({
      // A signed-in reader's language is their profile's (Arabic here).
      'GET /api/v1/auth/me': { body: { ...ME, user: { ...ME.user, locale: 'ar' } } },
      'GET /api/v1/portal/surveys': {
        body: [{ ...INVITE, survey: { ...SURVEY, thanks: 'شكرًا لك!' } }],
      },
      [`POST /api/v1/portal/surveys/${INVITE.invite_id}/answer`]: { status: 204 },
    });
    render(<App />);
    const form = `portal-survey-form-${INVITE.invite_id}`;
    fireEvent.click(await screen.findByText('Good'));
    fireEvent.click(screen.getByTestId(`${form}-send`));
    const thanks = await screen.findByTestId('portal-survey-thanks');
    expect(thanks.textContent).toContain('شكرًا لك!');
    const [call] = fake.find('POST', `/api/v1/portal/surveys/${INVITE.invite_id}/answer`);
    expect(call?.url.searchParams.get('language')).toBe('ar');
  });

  it('an expired survey refuses in its own words, shown as plain text in the form', async () => {
    window.history.pushState({}, '', '/surveys');
    portal({
      'GET /api/v1/portal/surveys': { body: [INVITE] },
      [`POST /api/v1/portal/surveys/${INVITE.invite_id}/answer`]: {
        status: 409,
        body: {
          ...ANSWERED.body,
          code: 'survey_expired',
          message_key: 'errors.survey_expired',
          params: { message: 'This survey closed on Friday.' },
        },
      },
    });
    render(<App />);
    const form = `portal-survey-form-${INVITE.invite_id}`;
    fireEvent.click(await screen.findByText('Good'));
    fireEvent.click(screen.getByTestId(`${form}-send`));
    const words = await screen.findByTestId(`${form}-own-words`);
    expect(words.textContent).toBe('This survey closed on Friday.');
  });
});

describe('portal: a survey from its mail link', () => {
  const TOKEN = 'tok-abc_123';

  it('opens on the mailed level, sends nothing until pressed, and the token only in bodies', async () => {
    window.history.pushState({}, '', `/survey?t=acme&level=good#${TOKEN}`);
    const fake = portal({
      'POST /api/v1/public/survey-links/peek': {
        body: { survey: SURVEY, expires_at: INVITE.expires_at },
      },
      'POST /api/v1/public/survey-links/answer': { status: 204 },
    });
    render(<App />);
    expect(await screen.findByText('After closure')).toBeTruthy();
    expect(screen.queryByText('Your surveys')).toBeNull(); // no session, no portal menu
    const [peek] = fake.find('POST', '/api/v1/public/survey-links/peek');
    expect(peek?.body).toEqual({ token: TOKEN, tenant: 'acme', language: 'en' });
    expect(fake.find('POST', '/api/v1/public/survey-links/answer')).toHaveLength(0);
    expect(screen.getByTestId('public-survey-form-send').hasAttribute('disabled')).toBe(false);
    fireEvent.click(screen.getByTestId('public-survey-form-send'));
    expect(await screen.findByTestId('public-survey-done')).toBeTruthy();
    const [sent] = fake.find('POST', '/api/v1/public/survey-links/answer');
    expect(sent?.body).toEqual({
      token: TOKEN,
      tenant: 'acme',
      language: 'en',
      answers: { overall: 'good' },
    });
    expect(fake.calls.every((c) => !c.url.href.includes(TOKEN))).toBe(true);
  });

  it('an answered link says so and shows no form', async () => {
    window.history.pushState({}, '', `/survey?t=acme#${TOKEN}`);
    portal({ 'POST /api/v1/public/survey-links/peek': ANSWERED });
    render(<App />);
    expect(
      await screen.findByText('This survey has already been answered. Thank you.'),
    ).toBeTruthy();
    expect(screen.queryByTestId('public-survey-form')).toBeNull();
  });
});

describe('portal: a survey in its own words (ADM-072)', () => {
  const TOKEN = 'tok-own_words';

  it('a closed link shows the survey own message, as plain text', async () => {
    window.history.pushState({}, '', `/survey?t=acme#${TOKEN}`);
    portal({
      'POST /api/v1/public/survey-links/peek': {
        ...ANSWERED,
        body: { ...ANSWERED.body, params: { message: '<b>Already</b> answered, thank you!' } },
      },
    });
    render(<App />);
    const words = await screen.findByTestId('public-survey-own-words');
    // Plain text: the admin's markup is shown as typed, never turned into HTML.
    expect(words.textContent).toBe('<b>Already</b> answered, thank you!');
    expect(words.querySelector('b')).toBeNull();
    expect(screen.queryByText('This survey has already been answered. Thank you.')).toBeNull();
  });

  it('with no message of its own, the generic words stay', async () => {
    window.history.pushState({}, '', `/survey?t=acme#${TOKEN}`);
    portal({
      'POST /api/v1/public/survey-links/peek': {
        ...ANSWERED,
        body: { ...ANSWERED.body, params: { message: '   ' } },
      },
    });
    render(<App />);
    expect(
      await screen.findByText('This survey has already been answered. Thank you.'),
    ).toBeTruthy();
    expect(screen.queryByTestId('public-survey-own-words')).toBeNull();
  });

  it('after answering, the survey own thanks shows instead of the generic one', async () => {
    window.history.pushState({}, '', `/survey?t=acme&level=good#${TOKEN}`);
    portal({
      'POST /api/v1/public/survey-links/peek': {
        body: {
          survey: { ...SURVEY, thanks: 'Shukriya! We read every answer.' },
          expires_at: INVITE.expires_at,
        },
      },
      'POST /api/v1/public/survey-links/answer': { status: 204 },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('public-survey-form-send'));
    const done = await screen.findByTestId('public-survey-done');
    expect(done.textContent).toContain('Shukriya! We read every answer.');
  });
});

describe('portal: a survey link in Arabic', () => {
  // REQ-ADM-071 AC1: an Arabic requester gets the survey in Arabic, right to left.
  it('reads right to left, asks for the Arabic survey and labels its button in Arabic', async () => {
    window.localStorage.setItem('supportx.locale', 'ar');
    window.history.pushState({}, '', '/survey?t=acme&level=good#tok-ar');
    const arabic = {
      ...SURVEY,
      language: 'ar',
      name: 'بعد الإغلاق',
      scale: [
        { code: 'poor', label: 'ضعيف' },
        { code: 'good', label: 'جيد' },
      ],
    };
    const fake = fakeApi({
      'POST /api/v1/public/survey-links/peek': {
        body: { survey: arabic, expires_at: INVITE.expires_at },
      },
    });
    restore = () => {
      fake.restore();
      window.localStorage.removeItem('supportx.locale');
    };
    render(<App />);
    expect(await screen.findByText('بعد الإغلاق')).toBeTruthy();
    expect(document.documentElement.dir).toBe('rtl');
    const [peek] = fake.find('POST', '/api/v1/public/survey-links/peek');
    expect(peek?.body).toEqual({ token: 'tok-ar', tenant: 'acme', language: 'ar' });
    expect(screen.getByTestId('public-survey-form-send').textContent).toContain('إرسال الإجابات');
    expect(screen.getByText('جيد').closest('label')?.className).toContain('checked');
  });
});
