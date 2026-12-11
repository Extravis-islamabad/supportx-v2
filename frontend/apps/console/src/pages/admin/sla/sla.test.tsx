import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import type { SlaCalendar, SlaHoliday, SlaHolidayList } from '@supportx/api-client';

import { App } from '../../../App';
import { consoleApi, fakeSession, problem } from '../../../test/api';
import { weekMinutes } from './week';

// WP-025 session 1 screens: Admin › SLA (working calendars, holidays).
let restore: () => void = () => undefined;
/** Type a day into an Ant Design date field and confirm it, as a keyboard user does. */
function typeDate(scope: HTMLElement, testId: string, day: string) {
  const root = within(scope).getByTestId(testId);
  const input = root.tagName === 'INPUT' ? root : root.querySelector('input');
  if (input === null) throw new Error(`no date input in ${testId}`);
  fireEvent.mouseDown(input);
  fireEvent.focus(input);
  // Typed as the picker shows a day: the default written out, "3 Nov 2026" (D-155).
  const [year, month, date] = day.split('-');
  // dayjs's English month names ("Sep", where en-GB's Intl writes "Sept").
  const name = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ')[Number(month) - 1];
  fireEvent.change(input, {
    target: { value: `${String(Number(date))} ${name ?? ''} ${year ?? ''}` },
  });
  fireEvent.keyDown(input, { key: 'Enter', code: 'Enter', keyCode: 13 });
  fireEvent.blur(input);
}

function api(...args: Parameters<typeof consoleApi>) {
  const fake = consoleApi(...args);
  restore = fake.restore;
  return fake;
}

const ADMIN = fakeSession({ display_name: 'Amal Admin', roles: ['tenant_admin', 'technician'] });
const TECH = fakeSession({ display_name: 'Tariq Tech', roles: ['technician'] });
const CALENDARS = '/api/v1/sla/calendars';
const LISTS = '/api/v1/sla/holiday-lists';
const MON_FRI = [0, 1, 2, 3, 4].map((weekday) => ({ weekday, start: '09:00', end: '18:00' }));

function calendar(overrides: Partial<SlaCalendar> = {}): SlaCalendar {
  return {
    id: 'cal-hours',
    name: 'Operating hours',
    labels: {},
    time_zone: 'Asia/Karachi',
    kind: 'hours',
    system_key: 'operating_hours',
    week: MON_FRI,
    holiday_list_ids: [],
    used_by_sites: [],
    used_by_groups: [],
    fixed: false,
    can_manage: true,
    delete_refusal: 'system_calendar',
    special_hours: [],
    version: 1,
    ...overrides,
  };
}

const AROUND = calendar({
  id: 'cal-24',
  name: 'Around the clock',
  kind: 'around_the_clock',
  system_key: 'around_the_clock',
  time_zone: 'UTC',
  week: [],
  fixed: true,
});
const RIYADH = calendar({
  id: 'cal-riyadh',
  name: 'Riyadh office',
  system_key: null,
  time_zone: 'Asia/Riyadh',
  week: [6, 0, 1, 2, 3].map((weekday) => ({ weekday, start: '08:00', end: '17:00' })),
  used_by_sites: [{ id: 's1', name: 'Riyadh HQ' }],
  used_by_groups: [{ id: 'g1', name: 'Service Desk' }],
  delete_refusal: 'calendar_in_use',
  holiday_list_ids: ['list-1'],
});

const LIST: SlaHolidayList = {
  id: 'list-1',
  name: 'Saudi Arabia',
  labels: {},
  holiday_count: 1,
  calendar_ids: ['cal-riyadh'],
  can_manage: true,
  version: 1,
};

function holiday(overrides: Partial<SlaHoliday> = {}): SlaHoliday {
  return {
    id: 'h-1',
    list_id: 'list-1',
    name: 'Founding Day',
    starts_on: `${String(new Date().getFullYear())}-02-22`,
    ends_on: `${String(new Date().getFullYear())}-02-22`,
    part: 'full',
    needs_review: false,
    origin: 'manual',
    version: 1,
    ...overrides,
  };
}

const ROUTES = {
  [`GET ${CALENDARS}`]: { body: [AROUND, calendar(), RIYADH] },
  [`GET ${LISTS}`]: { body: [LIST] },
};

describe('Admin › SLA › Working calendars', () => {
  afterEach(() => {
    restore();
  });

  it('lists the system calendars by label, hours a week, and who uses each one', async () => {
    window.history.pushState({}, '', '/admin/sla/calendars');
    api({ me: ADMIN, routes: ROUTES });
    render(<App />);
    const table = await screen.findByTestId('sla-calendars');
    const around = await within(table).findByTestId('sla-calendar-row-cal-24');
    expect(around.textContent).toContain('Around the clock');
    const hours = within(table).getByTestId('sla-calendar-row-cal-hours');
    expect(hours.textContent).toContain('45 working hours a week');
    expect(hours.textContent).toContain('Asia/Karachi');
    const riyadh = within(table).getByTestId('sla-calendar-row-cal-riyadh');
    expect(riyadh.textContent).toContain('Saudi Arabia');
    expect(within(riyadh).getByTestId('sla-calendar-used-cal-riyadh').textContent).toBe(
      'Riyadh HQ · Service Desk',
    );
    // No raw codes anywhere on the screen.
    expect(document.body.textContent).not.toMatch(/operating_hours|around_the_clock|in_use/);
  });

  it('REQ-SLA-010 AC3: the editor says how many open incidents a change reaches', async () => {
    window.history.pushState({}, '', '/admin/sla/calendars');
    api({
      me: ADMIN,
      routes: {
        ...ROUTES,
        [`GET ${CALENDARS}/cal-riyadh/open-records`]: { body: { count: 12 } },
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sla-calendar-row-cal-riyadh'));
    expect((await screen.findByTestId('sla-calendar-open-records')).textContent).toBe(
      '12 open incidents use this calendar. A change reaches them at their next recalculation.',
    );
  });

  it('says why a calendar cannot be deleted instead of offering it', async () => {
    window.history.pushState({}, '', '/admin/sla/calendars');
    api({ me: ADMIN, routes: ROUTES });
    render(<App />);
    const remove = await screen.findByTestId('sla-calendar-delete-cal-riyadh');
    expect(remove.hasAttribute('disabled')).toBe(true);
    // Its tooltip comes from the action reason, a label.
    const reason = screen.getByTestId('sla-calendar-delete-reason-cal-riyadh');
    fireEvent.mouseEnter(reason.firstElementChild ?? reason);
    const tip = await screen.findByRole('tooltip');
    expect(tip.textContent).toBe('Sites or support groups use this calendar.');
  });

  it('adds a calendar from a preset with one idempotency key, and shows field problems', async () => {
    window.history.pushState({}, '', '/admin/sla/calendars');
    const fake = api({
      me: ADMIN,
      routes: {
        ...ROUTES,
        [`POST ${CALENDARS}`]: {
          status: 422,
          body: problem(422, 'validation_failed', {
            errors: [
              {
                field: 'body.name',
                code: 'name_taken',
                message_key: 'errors.field.name_taken',
                params: {},
              },
            ],
          }),
        },
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sla-calendar-add'));
    const editor = await screen.findByTestId('sla-calendar-editor');
    fireEvent.change(within(editor).getByTestId('sla-calendar-name'), {
      target: { value: 'Riyadh office' },
    });
    fireEvent.click(within(editor).getByTestId('sla-calendar-save'));
    expect(await within(editor).findByText('Another one already uses this name.')).toBeTruthy();
    fireEvent.click(within(editor).getByTestId('sla-calendar-save'));
    await waitFor(() => {
      expect(fake.find('POST', CALENDARS)).toHaveLength(2);
    });
    const [first, second] = fake.find('POST', CALENDARS);
    expect(first?.body).toMatchObject({ name: 'Riyadh office', preset: 'mon_fri' });
    // A retried save reuses the form's key, so it can never make a second calendar.
    expect(first?.headers.get('idempotency-key')).toBe(second?.headers.get('idempotency-key'));
  });

  it('edits the working week: a night period is marked as ending the next day', async () => {
    window.history.pushState({}, '', '/admin/sla/calendars');
    const fake = api({
      me: ADMIN,
      routes: { ...ROUTES, [`PATCH ${CALENDARS}/cal-riyadh`]: { body: RIYADH } },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sla-calendar-row-cal-riyadh'));
    const editor = await screen.findByTestId('sla-calendar-editor');
    expect(within(editor).getByTestId('sla-calendar-used-by').textContent).toContain('Riyadh HQ');
    fireEvent.click(within(editor).getByTestId('sla-week-add'));
    const added = within(editor).getByTestId('sla-week-row-5');
    expect(added.textContent).toContain('Friday');
    const end = within(added).getByRole('combobox', { name: 'To' });
    fireEvent.mouseDown(end);
    fireEvent.click(await screen.findByTitle('02:00'));
    expect(await within(added).findByText('Ends the next day')).toBeTruthy();
    fireEvent.click(within(editor).getByTestId('sla-calendar-save'));
    await waitFor(() => {
      expect(fake.find('PATCH', `${CALENDARS}/cal-riyadh`)).toHaveLength(1);
    });
    const [sent] = fake.find('PATCH', `${CALENDARS}/cal-riyadh`);
    expect(sent?.headers.get('if-match')).toBe('"1"');
    expect((sent?.body as { week: unknown[] }).week).toHaveLength(6);
  });

  it('around the clock only takes a new name', async () => {
    window.history.pushState({}, '', '/admin/sla/calendars');
    api({ me: ADMIN, routes: ROUTES });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sla-calendar-row-cal-24'));
    const editor = await screen.findByTestId('sla-calendar-editor');
    expect(
      within(editor).getByText(
        'Around the clock counts every hour of every day. Only its name can change.',
      ),
    ).toBeTruthy();
    expect(within(editor).queryByTestId('sla-week')).toBeNull();
    expect(within(editor).queryByTestId('sla-calendar-zone')).toBeNull();
  });

  it('technicians read the calendars but cannot change them', async () => {
    window.history.pushState({}, '', '/admin/sla/calendars');
    api({ me: TECH, routes: ROUTES });
    render(<App />);
    await screen.findByTestId('sla-calendar-row-cal-riyadh');
    expect(screen.queryByTestId('sla-calendar-add')).toBeNull();
    expect(screen.queryByTestId('sla-calendar-delete-cal-riyadh')).toBeNull();
  });

  it('coverage §17 (b): a technician has no Admin link, yet opens the SLA calendars read-only by URL', async () => {
    window.history.pushState({}, '', '/admin/sla/calendars');
    api({ me: TECH, routes: ROUTES });
    render(<App />);
    await screen.findByTestId('sla-calendar-row-cal-riyadh');
    const nav = screen.getByRole('navigation', { name: 'Main navigation' });
    expect(within(nav).queryByText('Admin')).toBeNull();
    expect(screen.queryByText(/you do not have permission/i)).toBeNull();
    expect(screen.queryByTestId('sla-calendar-add')).toBeNull();
  });

  it('counts a night period once, across midnight', () => {
    expect(weekMinutes([{ weekday: 0, start: '22:00', end: '06:00' }])).toBe(8 * 60);
    expect(weekMinutes([{ weekday: 0, start: '16:00', end: '24:00' }])).toBe(8 * 60);
    expect(weekMinutes(MON_FRI)).toBe(45 * 60);
  });
});

describe('Admin › SLA › Holidays', () => {
  afterEach(() => {
    restore();
  });

  const year = new Date().getFullYear();
  // The fake API matches the path; the year goes in the query string.
  const holidays = `${LISTS}/list-1/holidays`;

  it('QA6S-AUT-02: an empty holiday says what is missing, in words, without sending', async () => {
    window.history.pushState({}, '', '/admin/sla/holidays');
    const fake = api({ me: ADMIN, routes: { ...ROUTES, [`GET ${holidays}`]: { body: [] } } });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sla-holiday-add'));
    fireEvent.click(await screen.findByTestId('sla-holiday-save'));
    const editor = await screen.findByTestId('sla-holiday-editor');
    await waitFor(() => {
      expect(
        screen.getByTestId('sla-holiday-starts').closest('.ant-form-item')?.textContent,
      ).toContain('This field is required.');
    });
    // The optional last day has no error, and no Pydantic code shows anywhere.
    expect(
      screen.getByTestId('sla-holiday-ends').closest('.ant-form-item')?.className,
    ).not.toContain('ant-form-item-has-error');
    expect(editor.textContent).not.toMatch(/Parsing|Datetime/);
    expect(fake.find('POST', `${LISTS}/list-1/holidays`)).toHaveLength(0);
  });

  it('shows a list’s holidays with their part and a review flag', async () => {
    window.history.pushState({}, '', '/admin/sla/holidays');
    api({
      me: ADMIN,
      routes: {
        ...ROUTES,
        [`GET ${holidays}`]: {
          body: [
            holiday(),
            holiday({
              id: 'h-2',
              name: 'Eid',
              part: 'afternoon',
              needs_review: true,
              origin: 'copy',
            }),
          ],
        },
      },
    });
    render(<App />);
    const table = await screen.findByTestId('sla-holiday-table');
    const eid = await within(table).findByTestId('sla-holiday-row-h-2');
    expect(eid.textContent).toContain('Afternoon off');
    expect(eid.textContent).toContain('Check this date');
    expect(eid.textContent).toContain('Copied from last year');
    expect(screen.getByTestId('sla-holiday-list-list-1').textContent).toContain('1 holiday');
  });

  it('imports an iCalendar file and lists what it skipped, in words', async () => {
    window.history.pushState({}, '', '/admin/sla/holidays');
    const fake = api({
      me: ADMIN,
      routes: {
        ...ROUTES,
        [`GET ${holidays}`]: { body: [] },
        [`POST ${LISTS}/list-1/import`]: {
          status: 201,
          body: {
            created: [holiday()],
            skipped: [
              { name: 'Weekly meeting', reason: 'repeating' },
              { name: 'Founding Day', reason: 'duplicate' },
            ],
          },
        },
      },
    });
    render(<App />);
    await screen.findByTestId('sla-holiday-table');
    const input = document.querySelector<HTMLInputElement>('input[type="file"]');
    if (input === null) throw new Error('no file input');
    // The fake API reads request bodies as JSON, so the stand-in file holds a JSON string.
    const file = new File(['"BEGIN:VCALENDAR"'], 'holidays.ics', { type: 'text/calendar' });
    await act(async () => {
      fireEvent.change(input, { target: { files: [file] } });
      await Promise.resolve();
    });
    const skipped = await screen.findByTestId('sla-import-skipped');
    expect(skipped.textContent).toContain(
      "Weekly meeting: Repeats by a rule: add each year's date instead",
    );
    expect(skipped.textContent).toContain('Founding Day: Already in the list');
    expect(fake.find('POST', `${LISTS}/list-1/import`)).toHaveLength(1);
  });

  it('QA P1-13: a file that is not a calendar says so, and that nothing was imported', async () => {
    window.history.pushState({}, '', '/admin/sla/holidays');
    api({
      me: ADMIN,
      routes: {
        ...ROUTES,
        [`GET ${holidays}`]: { body: [] },
        [`POST ${LISTS}/list-1/import`]: {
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
                field: 'file',
                code: 'ical_invalid',
                message_key: 'errors.field.ical_invalid',
                params: {},
              },
            ],
          },
        },
      },
    });
    render(<App />);
    await screen.findByTestId('sla-holiday-table');
    const input = document.querySelector<HTMLInputElement>('input[type="file"]');
    if (input === null) throw new Error('no file input');
    const file = new File(['"not a calendar"'], 'notes.ics', { type: 'text/calendar' });
    await act(async () => {
      fireEvent.change(input, { target: { files: [file] } });
      await Promise.resolve();
    });
    expect(
      await screen.findByText('This is not an iCalendar (.ics) file. Nothing was imported.'),
    ).toBeTruthy();
    expect(screen.queryByText('Some fields need your attention.')).toBeNull();
  });

  it('copies a year with the next year named on the button', async () => {
    window.history.pushState({}, '', '/admin/sla/holidays');
    const fake = api({
      me: ADMIN,
      routes: {
        ...ROUTES,
        [`GET ${holidays}`]: { body: [holiday()] },
        [`POST ${LISTS}/list-1/copy-year`]: {
          status: 201,
          body: { created: [holiday({ needs_review: true })], skipped: [] },
        },
      },
    });
    render(<App />);
    const copy = await screen.findByTestId('sla-holidays-copy');
    expect(copy.textContent).toBe(`Copy ${String(year)} to ${String(year + 1)}`);
    fireEvent.click(copy);
    await waitFor(() => {
      expect(fake.find('POST', `${LISTS}/list-1/copy-year`)).toHaveLength(1);
    });
    expect(fake.find('POST', `${LISTS}/list-1/copy-year`)[0]?.body).toEqual({ year });
  });

  it('a half day over several days is refused under the field that says so', async () => {
    window.history.pushState({}, '', '/admin/sla/holidays');
    api({
      me: ADMIN,
      routes: {
        ...ROUTES,
        [`GET ${holidays}`]: { body: [] },
        [`POST ${LISTS}/list-1/holidays`]: {
          status: 422,
          body: problem(422, 'validation_failed', {
            errors: [
              {
                field: 'body.part',
                code: 'half_day_single_date',
                message_key: 'errors.field.half_day_single_date',
                params: {},
              },
            ],
          }),
        },
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sla-holiday-add'));
    const editor = await screen.findByTestId('sla-holiday-editor');
    fireEvent.change(within(editor).getByTestId('sla-holiday-name'), {
      target: { value: 'Long weekend' },
    });
    // The dates are given (QA6S-AUT-02 checks them first); the server refuses the part.
    typeDate(editor, 'sla-holiday-starts', '2026-12-17');
    typeDate(editor, 'sla-holiday-ends', '2026-12-19');
    fireEvent.click(within(editor).getByTestId('sla-holiday-save'));
    expect(
      await within(editor).findByText('A morning or afternoon off is one day only.'),
    ).toBeTruthy();
  });
});

describe('Admin › SLA › Special hours for dates', () => {
  afterEach(() => {
    restore();
  });

  const RAMADAN = {
    id: 'sp-1',
    calendar_id: 'cal-riyadh',
    name: 'Ramadan',
    starts_on: '2027-02-08',
    ends_on: '2027-03-09',
    week: [
      ...[0, 1, 2, 3].map((weekday) => ({ weekday, start: '09:00', end: '14:00' })),
      { weekday: 4, start: '09:00', end: '12:30' },
      { weekday: 4, start: '14:00', end: '15:00' },
    ],
    version: 1,
  };

  it('lists a calendar’s date ranges with their hours, and refuses an overlap under the date', async () => {
    window.history.pushState({}, '', '/admin/sla/calendars');
    const withRange = { ...RIYADH, special_hours: [RAMADAN] };
    const fake = api({
      me: ADMIN,
      routes: {
        ...ROUTES,
        [`GET ${CALENDARS}`]: { body: [AROUND, calendar(), withRange] },
        [`POST ${CALENDARS}/cal-riyadh/special-hours`]: {
          status: 422,
          body: problem(422, 'validation_failed', {
            errors: [
              {
                field: 'body.starts_on',
                code: 'exception_ranges_overlap',
                message_key: 'errors.field.exception_ranges_overlap',
                params: {},
              },
            ],
          }),
        },
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sla-calendar-row-cal-riyadh'));
    const editor = await screen.findByTestId('sla-calendar-editor');
    const range = within(editor).getByTestId('sla-special-sp-1');
    expect(range.textContent).toContain('Ramadan');
    expect(range.textContent).toContain('8 Feb 2027'); // a day as the app writes it (QA P1-12)
    expect(range.textContent).toContain('24.5 working hours a week'); // 4 × 5 h + 4.5 h
    fireEvent.click(within(editor).getByTestId('sla-special-add'));
    const special = await screen.findByTestId('sla-special-editor');
    expect(
      within(special).getByText(
        'Give a day two periods to leave a break between them, such as Friday prayer.',
      ),
    ).toBeTruthy();
    fireEvent.change(within(special).getByTestId('sla-special-name'), {
      target: { value: 'Eid week' },
    });
    typeDate(special, 'sla-special-starts', '2027-02-10');
    typeDate(special, 'sla-special-ends', '2027-02-12');
    fireEvent.click(within(special).getByTestId('sla-special-save'));
    expect(
      await within(special).findByText(
        'These dates overlap other special hours of this calendar. Change the dates or edit the other range.',
      ),
    ).toBeTruthy();
    expect(fake.find('POST', `${CALENDARS}/cal-riyadh/special-hours`)).toHaveLength(1);
  });

  it('a new calendar asks to be saved before special hours are added', async () => {
    window.history.pushState({}, '', '/admin/sla/calendars');
    api({ me: ADMIN, routes: ROUTES });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sla-calendar-add'));
    const editor = await screen.findByTestId('sla-calendar-editor');
    expect(
      within(editor).getByText('Save the calendar first, then add special hours.'),
    ).toBeTruthy();
    expect(within(editor).queryByTestId('sla-special-add')).toBeNull();
  });
});
