import { CalendarOutlined, MailOutlined } from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  App as AntApp,
  Button,
  DatePicker,
  Form,
  Input,
  InputNumber,
  List,
  Modal,
  Popconfirm,
  Radio,
  Select,
  Space,
  Tag,
  TimePicker,
  Typography,
} from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { useMemo, useState } from 'react';
import { useSearchParams } from 'react-router';

import {
  queryKeys,
  useEmailReport,
  useExportFormats,
  useReportSchedules,
  useScheduleChange,
  useStructure,
  useUsers,
  type ReportSchedule,
  type ReportScheduleInput,
} from '@supportx/api-client';
import { useIsolate, useLabels } from '@supportx/labels';
import { refreshList, usePersonalChannel } from '@supportx/realtime';
import {
  ConflictDialog,
  Drawer,
  EmptyText,
  FormProblem,
  lengthLimit,
  pickerFormat,
  type Tone,
  ToneTag,
  useAccess,
  useAppearance,
  useConflict,
  useDateTime,
  useFormProblem,
  useTimeZone,
  WriteButton,
} from '@supportx/ui';

import { nobodyFound } from '../incidents/nobodyFound';

type Frequency = ReportScheduleInput['frequency'];
type Format = NonNullable<ReportScheduleInput['format']>;

const FREQUENCIES: Frequency[] = ['weekly', 'daily', 'monthly'];
const WEEKDAYS = [6, 0, 1, 2, 3, 4, 5]; // shown from Sunday; stored 0 = Monday
const FORMATS: Format[] = ['xlsx', 'csv', 'pdf'];
const STATUS_TONE: Record<ReportSchedule['status'], Tone> = {
  active: 'success',
  paused: 'warning',
  finished: 'default',
};

function PeopleSelect({ value, onChange }: { value: string[]; onChange: (v: string[]) => void }) {
  const t = useLabels();
  const [search, setSearch] = useState('');
  const users = useUsers({ q: search, sort: 'display_name', limit: 20 });
  const options = (users.data?.pages ?? [])
    .flatMap((p) => p.items)
    .filter((u) => u.status !== 'disabled')
    .map((u) => ({ value: u.id, label: `${u.display_name} · ${u.email ?? ''}` }));
  return (
    <Select
      mode="multiple"
      showSearch
      filterOption={false}
      onSearch={setSearch}
      value={value}
      onChange={onChange}
      options={options}
      loading={users.isFetching}
      aria-label={t('reports.schedule_people')}
      notFoundContent={t(nobodyFound(search))}
      data-testid="schedule-people"
    />
  );
}

function GroupsSelect({ value, onChange }: { value: string[]; onChange: (v: string[]) => void }) {
  const t = useLabels();
  const groups = useStructure('groups', true, true);
  return (
    <Select
      mode="multiple"
      optionFilterProp="label"
      value={value}
      onChange={onChange}
      options={(groups.data ?? [])
        .filter((g) => !g.disabled)
        .map((g) => ({ value: g.id, label: g.name }))}
      aria-label={t('reports.schedule_groups')}
      data-testid="schedule-groups"
    />
  );
}

/**
 * "Email" on a built-in or saved report (REQ-RPT-057): send it now to people and groups, as a
 * file with a note. Each recipient gets their own result, built with their rights and in their
 * language, as a scheduled run does; it sends what is saved, so unsaved changes say so first.
 */
export function EmailButton({
  reportRef,
  title,
  changed,
}: {
  reportRef: string;
  title: string;
  changed: boolean;
}) {
  const t = useLabels();
  const { can } = useAccess();
  const { message } = AntApp.useApp();
  const zone = useTimeZone();
  const schedules = useReportSchedules(can('reports.schedule'));
  const send = useEmailReport();
  const problem = useFormProblem();
  const [open, setOpen] = useState(false);
  const [key, setKey] = useState(() => crypto.randomUUID());
  const [people, setPeople] = useState<string[]>([]);
  const [groups, setGroups] = useState<string[]>([]);
  const [format, setFormat] = useState<Format>('xlsx');
  const offered = useExportFormats();
  const formats = FORMATS.filter((f) => (offered.data ?? ['xlsx', 'csv']).includes(f));
  const [note, setNote] = useState('');
  if (!can('reports.schedule')) return null;
  const mailReady = schedules.data?.mail_configured ?? true;
  const whyNot = !mailReady
    ? t('reports.mail_not_set_up')
    : changed
      ? t('reports.email_save_first')
      : undefined;

  const submit = () => {
    problem.clear();
    send.mutate(
      {
        key,
        body: {
          report_ref: reportRef,
          title,
          time_zone: zone,
          recipient_users: people,
          recipient_groups: groups,
          format,
          content: 'summary',
          message: note.trim() || null,
        },
      },
      {
        onSuccess: () => {
          setOpen(false);
          setKey(crypto.randomUUID());
          setPeople([]);
          setGroups([]);
          setNote('');
          void message.success(t('reports.email_sending'));
        },
        onError: (error) => {
          problem.show(error);
        },
      },
    );
  };

  return (
    <>
      {/* D-155, REQ-RPT-055 AC2: disabled with its reason, reachable by pointer and keyboard
          (a disabled antd Button fires no pointer events, so a Tooltip on it never showed). */}
      <WriteButton
        icon={<MailOutlined />}
        disabled={whyNot !== undefined}
        whyDisabled={whyNot}
        onClick={() => {
          setOpen(true);
        }}
        data-testid="report-email"
      >
        {t('reports.email')}
      </WriteButton>
      <Modal
        open={open}
        title={t('reports.email_title')}
        okText={t('reports.email_send')}
        cancelText={t('reports.cancel')}
        okButtonProps={{
          disabled: people.length === 0 && groups.length === 0,
          loading: send.isPending,
        }}
        onCancel={() => {
          setOpen(false);
          problem.clear();
        }}
        onOk={submit}
        width={560}
      >
        <Form layout="vertical">
          <Alert type="info" showIcon message={t('reports.schedule_recipients_hint')} />
          <Form.Item label={t('reports.schedule_people')} style={{ marginTop: 12 }}>
            <PeopleSelect value={people} onChange={setPeople} />
          </Form.Item>
          <Form.Item label={t('reports.schedule_groups')}>
            <GroupsSelect value={groups} onChange={setGroups} />
          </Form.Item>
          <Form.Item label={t('reports.export_format')}>
            <Radio.Group
              value={format}
              onChange={(event) => {
                setFormat(event.target.value as Format);
              }}
              options={formats.map((f) => ({ value: f, label: t(`report_export_format.${f}`) }))}
              data-testid="email-format"
            />
          </Form.Item>
          <Form.Item label={t('reports.schedule_message')}>
            <Input.TextArea
              value={note}
              onChange={(event) => {
                setNote(event.target.value);
              }}
              count={lengthLimit(2000)}
              autoSize={{ minRows: 2, maxRows: 5 }}
            />
          </Form.Item>
          <FormProblem problem={problem} />
        </Form>
      </Modal>
    </>
  );
}

/** "Schedule" on a built-in or saved report: when, to whom, which file (REQ-RPT-052). */
export function ScheduleButton({
  reportRef,
  title,
  changed,
}: {
  reportRef: string;
  title: string;
  /** The report on screen differs from what is saved: schedules send what is saved. */
  changed: boolean;
}) {
  const t = useLabels();
  // The person's date format in the pickers (QA10-P3-14).
  const dayFormat = pickerFormat(useAppearance().dates, false);
  const { can } = useAccess();
  const { message } = AntApp.useApp();
  const zone = useTimeZone();
  const schedules = useReportSchedules(can('reports.schedule'));
  const change = useScheduleChange();
  // Refusals (no recipient, a day missing) at the form; failures as the app's toast (D-105).
  const problem = useFormProblem();
  const [open, setOpen] = useState(false);
  const [key, setKey] = useState(() => crypto.randomUUID());
  const [frequency, setFrequency] = useState<Frequency>('weekly');
  const [weekdays, setWeekdays] = useState<number[]>([0]);
  const [dayOfMonth, setDayOfMonth] = useState<number>(1);
  const [at, setAt] = useState<Dayjs>(dayjs().hour(7).minute(0));
  const [start, setStart] = useState<Dayjs>(dayjs());
  const [end, setEnd] = useState<Dayjs | null>(null);
  const [people, setPeople] = useState<string[]>([]);
  const [groups, setGroups] = useState<string[]>([]);
  const [format, setFormat] = useState<Format>('xlsx');
  // The same formats as Export: no PDF that the server could not make (QA10-P4-25).
  const offered = useExportFormats();
  const formats = FORMATS.filter((f) => (offered.data ?? ['xlsx', 'csv']).includes(f));
  const [note, setNote] = useState('');
  if (!can('reports.schedule')) return null;
  const mailReady = schedules.data?.mail_configured ?? true;
  const whyNot = !mailReady
    ? t('reports.mail_not_set_up')
    : changed
      ? t('reports.schedule_save_first')
      : undefined;

  const submit = () => {
    problem.clear();
    change.mutate(
      {
        kind: 'create',
        key,
        body: {
          title,
          report_ref: reportRef,
          frequency,
          at_time: at.format('HH:mm'),
          time_zone: zone,
          start_date: start.format('YYYY-MM-DD'),
          end_date: end ? end.format('YYYY-MM-DD') : null,
          weekdays: frequency === 'monthly' ? [] : weekdays,
          day_of_month: frequency === 'monthly' ? dayOfMonth : null,
          recipient_users: people,
          recipient_groups: groups,
          format,
          content: 'summary',
          message: note.trim() || null,
        },
      },
      {
        onSuccess: () => {
          setOpen(false);
          setKey(crypto.randomUUID());
          void message.success(t('reports.schedule_saved'));
        },
        onError: (error) => {
          problem.show(error);
        },
      },
    );
  };

  return (
    <>
      {/* D-155, REQ-RPT-055 AC2: disabled with its reason, reachable by pointer and keyboard
          (a disabled antd Button fires no pointer events, so a Tooltip on it never showed). */}
      <WriteButton
        icon={<CalendarOutlined />}
        disabled={whyNot !== undefined}
        whyDisabled={whyNot}
        onClick={() => {
          setOpen(true);
        }}
        data-testid="report-schedule"
      >
        {t('reports.schedule')}
      </WriteButton>
      <Modal
        open={open}
        title={t('reports.schedule_title')}
        okText={t('reports.save')}
        cancelText={t('reports.cancel')}
        okButtonProps={{
          disabled: people.length === 0 && groups.length === 0,
          loading: change.isPending,
        }}
        onCancel={() => {
          setOpen(false);
          problem.clear();
        }}
        onOk={submit}
        width={560}
      >
        <Form layout="vertical">
          <Form.Item label={t('reports.schedule_frequency')}>
            <Radio.Group
              value={frequency}
              onChange={(event) => {
                const next = event.target.value as Frequency;
                setFrequency(next);
                if (next === 'weekly') setWeekdays([weekdays[0] ?? 0]);
              }}
              options={FREQUENCIES.map((f) => ({ value: f, label: t(`report_frequency.${f}`) }))}
              data-testid="schedule-frequency"
            />
          </Form.Item>
          {frequency !== 'monthly' && (
            <Form.Item label={t('reports.schedule_days')}>
              <Select
                mode={frequency === 'daily' ? 'multiple' : undefined}
                value={frequency === 'daily' ? weekdays : weekdays[0]}
                onChange={(next: number | number[]) => {
                  setWeekdays(Array.isArray(next) ? next : [next]);
                }}
                options={WEEKDAYS.map((d) => ({ value: d, label: t(`weekday.${String(d)}`) }))}
                aria-label={t('reports.schedule_days')}
                data-testid="schedule-days"
              />
            </Form.Item>
          )}
          {frequency === 'monthly' && (
            <Form.Item label={t('reports.schedule_day_of_month')}>
              <InputNumber
                min={1}
                max={28}
                value={dayOfMonth}
                onChange={(n) => {
                  setDayOfMonth(n ?? 1);
                }}
              />
            </Form.Item>
          )}
          <Space wrap>
            <Form.Item label={t('reports.schedule_time')}>
              <TimePicker
                format="HH:mm"
                minuteStep={5}
                value={at}
                allowClear={false}
                onChange={(value) => {
                  setAt(value);
                }}
              />
            </Form.Item>
            <Form.Item label={t('reports.schedule_zone')}>
              {/* Never cut off (QA10-P4-26): the zone wraps rather than being clipped. */}
              <Typography.Text style={{ whiteSpace: 'normal', wordBreak: 'break-word' }}>
                <bdi dir="ltr">{zone}</bdi>
              </Typography.Text>
            </Form.Item>
          </Space>
          <Space wrap>
            <Form.Item label={t('reports.schedule_start')}>
              <DatePicker
                format={dayFormat}
                value={start}
                allowClear={false}
                onChange={(value) => {
                  setStart(value);
                }}
              />
            </Form.Item>
            <Form.Item label={t('reports.schedule_end')}>
              <DatePicker format={dayFormat} value={end} onChange={setEnd} />
            </Form.Item>
          </Space>
          <Alert type="info" showIcon message={t('reports.schedule_recipients_hint')} />
          <Form.Item label={t('reports.schedule_people')} style={{ marginTop: 12 }}>
            <PeopleSelect value={people} onChange={setPeople} />
          </Form.Item>
          <Form.Item label={t('reports.schedule_groups')}>
            <GroupsSelect value={groups} onChange={setGroups} />
          </Form.Item>
          <Form.Item
            label={t('reports.export_format')}
            extra={
              offered.data !== undefined && !offered.data.includes('pdf')
                ? t('errors.pdf_not_available')
                : undefined
            }
          >
            <Radio.Group
              value={format}
              onChange={(event) => {
                setFormat(event.target.value as Format);
              }}
              options={formats.map((f) => ({ value: f, label: t(`report_export_format.${f}`) }))}
              data-testid="schedule-format"
            />
          </Form.Item>
          <Form.Item label={t('reports.schedule_message')}>
            <Input.TextArea
              value={note}
              onChange={(event) => {
                setNote(event.target.value);
              }}
              count={lengthLimit(2000)}
              autoSize={{ minRows: 2, maxRows: 5 }}
            />
          </Form.Item>
          <FormProblem problem={problem} />
        </Form>
      </Modal>
    </>
  );
}

type ScheduleAction = 'pause' | 'resume' | 'delete';
// A schedule's settings by the names the schedule form gives them (QA WP-029 BUG-05).
const SCHEDULE_PARTS: Record<string, string> = {
  title: 'reports.name',
  status: 'reports.schedule_status',
  frequency: 'reports.schedule_frequency',
  weekdays: 'reports.schedule_days',
  day_of_month: 'reports.schedule_day_of_month',
  at_time: 'reports.schedule_time',
  time_zone: 'reports.schedule_zone',
  start_date: 'reports.schedule_start',
  end_date: 'reports.schedule_end',
  recipient_users: 'reports.schedule_people',
  recipient_groups: 'reports.schedule_groups',
  message: 'reports.schedule_message',
  format: 'reports.export_format',
  content: 'reports.export_content',
};
/** What a person sets of a schedule (not its run history), for the conflict dialog. */
const scheduleView = (item: ReportSchedule | undefined) =>
  item &&
  Object.fromEntries(
    Object.keys(SCHEDULE_PARTS).map((part) => [part, (item as Record<string, unknown>)[part]]),
  );

/** "Schedules": next run, last result, pause, resume, delete. Live (REQ-RPT-052 AC2, 056). */
/** The query that opens the schedules list (a notice links to `/reports?schedules=open`). */
export const SCHEDULES_QUERY = 'schedules';

export function SchedulesButton() {
  const t = useLabels();
  const isolate = useIsolate();
  const { can } = useAccess();
  const dates = useDateTime();
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [open, setOpen] = useState(params.get(SCHEDULES_QUERY) === 'open');
  const schedules = useReportSchedules(open);
  const change = useScheduleChange();
  usePersonalChannel(
    (message) => {
      if (message.type === 'reports.schedules_changed') {
        refreshList(queryClient, queryKeys.reports.schedules);
      }
    },
    { covers: [queryKeys.reports.schedules] },
  );
  const items = useMemo(() => schedules.data?.items ?? [], [schedules.data]);
  // A schedule someone changed first (409): the shared dialog; "Keep my changes" acts again.
  const conflict = useConflict();
  const problem = useFormProblem();
  const [tried, setTried] = useState<{ item: ReportSchedule; kind: ScheduleAction }>();
  const live = items.find((item) => item.id === tried?.item.id);
  const act = (item: ReportSchedule, kind: ScheduleAction, version = item.version) => {
    change.mutate(
      { kind, id: item.id, version },
      {
        onError: (error) => {
          if (conflict.take(error)) setTried({ item, kind });
          else problem.show(error);
        },
      },
    );
  };
  if (!can('reports.schedule')) return null;

  return (
    <>
      <Button
        icon={<CalendarOutlined />}
        onClick={() => {
          setOpen(true);
        }}
        data-testid="report-schedules"
      >
        {t('reports.schedules')}
      </Button>
      <Drawer
        open={open}
        title={t('reports.schedules')}
        onClose={() => {
          setOpen(false);
          if (params.has(SCHEDULES_QUERY)) {
            const next = new URLSearchParams(params);
            next.delete(SCHEDULES_QUERY);
            setParams(next, { replace: true });
          }
        }}
        width={520}
      >
        {schedules.data && !schedules.data.mail_configured && (
          <Alert type="warning" showIcon message={t('reports.mail_not_set_up')} />
        )}
        <List
          loading={schedules.isPending}
          dataSource={items}
          locale={{ emptyText: <EmptyText>{t('reports.no_schedules')}</EmptyText> }}
          renderItem={(item) => (
            <List.Item
              actions={[
                item.status === 'active' ? (
                  <WriteButton
                    key="pause"
                    size="small"
                    onClick={() => {
                      act(item, 'pause');
                    }}
                    data-testid={`schedule-pause-${item.id}`}
                  >
                    {t('reports.pause')}
                  </WriteButton>
                ) : (
                  <WriteButton
                    key="resume"
                    size="small"
                    onClick={() => {
                      act(item, 'resume');
                    }}
                    data-testid={`schedule-resume-${item.id}`}
                  >
                    {t('reports.resume')}
                  </WriteButton>
                ),
                <Popconfirm
                  key="delete"
                  title={t('reports.schedule_delete_confirm', { name: isolate(item.title) })}
                  okText={t('reports.delete')}
                  cancelText={t('reports.cancel')}
                  onConfirm={() => {
                    act(item, 'delete');
                  }}
                >
                  <WriteButton size="small" danger data-testid={`schedule-delete-${item.id}`}>
                    {t('reports.delete')}
                  </WriteButton>
                </Popconfirm>,
              ]}
            >
              <List.Item.Meta
                title={
                  <Space wrap>
                    <span>{item.title}</span>
                    <Tag>{t(`report_frequency.${item.frequency}`)}</Tag>
                    <ToneTag tone={STATUS_TONE[item.status]} testId={`schedule-status-${item.id}`}>
                      {t(`report_schedule_status.${item.status}`)}
                    </ToneTag>
                  </Space>
                }
                description={
                  <Space direction="vertical" size={0}>
                    {item.next_run_at && item.status === 'active' && (
                      <span>
                        {t('reports.next_run', { time: isolate(dates.format(item.next_run_at)) })}
                      </span>
                    )}
                    {item.last_run_at && item.last_result && (
                      <span data-testid={`schedule-last-${item.id}`}>
                        {t('reports.last_run', {
                          time: isolate(dates.format(item.last_run_at)),
                          result: t(`report_schedule_result.${item.last_result}`),
                        })}
                      </span>
                    )}
                    {item.paused_reason !== null && (
                      <Typography.Text type="warning">
                        {t(`report_schedule_result.${item.paused_reason}`)}
                      </Typography.Text>
                    )}
                  </Space>
                }
              />
            </List.Item>
          )}
        />
        <FormProblem problem={problem} />
        <ConflictDialog
          open={conflict.open}
          error={conflict.error}
          fieldLabel={(field) => t(SCHEDULE_PARTS[field] ?? 'reports.schedules')}
          opened={scheduleView(tried?.item)}
          latest={scheduleView(live)}
          onReload={() => {
            conflict.clear();
            change.reset();
            setTried(undefined);
          }}
          onKeepMine={() => {
            conflict.clear();
            change.reset();
            if (tried !== undefined && live !== undefined) {
              act(live, tried.kind, conflict.latestVersion ?? live.version);
            }
            setTried(undefined);
          }}
        />
      </Drawer>
    </>
  );
}
