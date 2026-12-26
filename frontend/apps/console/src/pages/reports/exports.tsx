import { DownloadOutlined, SettingOutlined } from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import {
  App as AntApp,
  Button,
  Form,
  Input,
  InputNumber,
  List,
  Modal,
  Radio,
  Select,
  Space,
  Tag,
  Tooltip,
  Typography,
} from 'antd';
import { useState } from 'react';

import {
  exportFileUrl,
  queryKeys,
  useMyExports,
  useReportSettings,
  useExportFormats,
  useRequestExport,
  useUpdateReportSettings,
  type ReportDefinition,
  type ReportExport,
  type ReportExportInput,
  type ReportSettings,
} from '@supportx/api-client';
import { useLabels } from '@supportx/labels';
import { refreshList, usePersonalChannel } from '@supportx/realtime';
import {
  ConflictDialog,
  Drawer,
  EmptyText,
  FormProblem,
  lengthLimit,
  type Tone,
  ToneTag,
  useAccess,
  useAppearance,
  useConflict,
  useDateTime,
  useFormProblem,
  WriteButton,
} from '@supportx/ui';

type Format = ReportExportInput['format'];
type Content = NonNullable<ReportExportInput['content']>;

const FORMATS: Format[] = ['xlsx', 'csv', 'pdf'];
const CONTENTS: Content[] = ['summary', 'records'];
const STATUS_TONE: Record<ReportExport['status'], Tone> = {
  running: 'info',
  ready: 'success',
  failed: 'error',
  expired: 'default',
};

/** "Export" on a report: file type and contents; the file is built in the background. */
export function ExportButton({
  title,
  definition,
  canRun,
}: {
  title: string;
  definition: ReportDefinition;
  canRun: boolean;
}) {
  const t = useLabels();
  const { can } = useAccess();
  const { locale } = useAppearance();
  const { message } = AntApp.useApp();
  const request = useRequestExport();
  // Only formats this installation can make now: no PDF without its worker (QA6-RPT-01).
  const offered = useExportFormats();
  // Refusals (queue full, too many rows) at the dialog; failures as the app's toast (D-105).
  const problem = useFormProblem();
  const [open, setOpen] = useState(false);
  const [format, setFormat] = useState<Format>('xlsx');
  const [content, setContent] = useState<Content>('summary');
  const [key, setKey] = useState(() => crypto.randomUUID());
  const allowed = can('reports.export') && canRun;
  const language = (['en', 'ar', 'ur'] as const).find((l) => l === locale) ?? 'en';

  return (
    <>
      <Tooltip title={allowed ? undefined : t('reports.cannot_export')}>
        <Button
          icon={<DownloadOutlined />}
          disabled={!allowed}
          onClick={() => {
            setOpen(true);
          }}
          data-testid="report-export"
        >
          {t('reports.export')}
        </Button>
      </Tooltip>
      <Modal
        open={open}
        title={t('reports.export_title')}
        okText={t('reports.export')}
        cancelText={t('reports.cancel')}
        okButtonProps={{ loading: request.isPending }}
        onCancel={() => {
          setOpen(false);
          problem.clear();
        }}
        onOk={() => {
          problem.clear();
          request.mutate(
            { key, body: { title, definition, format, content, language } },
            {
              onSuccess: () => {
                setOpen(false);
                setKey(crypto.randomUUID());
                void message.info(t('reports.export_started'));
              },
              onError: (error) => {
                problem.show(error);
              },
            },
          );
        }}
      >
        <Form layout="vertical">
          <Form.Item
            label={t('reports.export_format')}
            // Say why PDF is missing rather than leave it out unexplained (QA10-P4-25).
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
              options={FORMATS.filter((f) => (offered.data ?? ['xlsx', 'csv']).includes(f)).map(
                (f) => ({ value: f, label: t(`report_export_format.${f}`) }),
              )}
              data-testid="report-export-format"
            />
          </Form.Item>
          <Form.Item label={t('reports.export_content')}>
            <Radio.Group
              value={content}
              onChange={(event) => {
                setContent(event.target.value as Content);
              }}
              options={CONTENTS.map((c) => ({ value: c, label: t(`report_export_content.${c}`) }))}
              data-testid="report-export-content"
            />
          </Form.Item>
          <FormProblem problem={problem} />
        </Form>
      </Modal>
    </>
  );
}

/** "My exports": what was asked for, its state, and the file while it lasts. Live. */
/**
 * "My exports": a button and its drawer. A header can open the drawer from its "More" menu
 * instead (D-147 template C): it passes `open`/`onOpenChange` and `button={false}`.
 */
export function MyExportsButton({
  open: controlled,
  onOpenChange,
  button = true,
}: { open?: boolean; onOpenChange?: (open: boolean) => void; button?: boolean } = {}) {
  const t = useLabels();
  const dates = useDateTime();
  const queryClient = useQueryClient();
  const [own, setOwn] = useState(false);
  const open = controlled ?? own;
  const setOpen = (next: boolean) => {
    setOwn(next);
    onOpenChange?.(next);
  };
  const exports = useMyExports(open);
  usePersonalChannel(
    (message) => {
      if (message.type === 'reports.export_finished') {
        refreshList(queryClient, queryKeys.reports.exports);
      }
    },
    { covers: [queryKeys.reports.exports] },
  );

  return (
    <>
      {button && (
        <Button
          onClick={() => {
            setOpen(true);
          }}
          data-testid="report-my-exports"
        >
          {t('reports.my_exports')}
        </Button>
      )}
      <Drawer
        open={open}
        title={t('reports.my_exports')}
        onClose={() => {
          setOpen(false);
        }}
        width={480}
        data-testid="report-exports-drawer"
      >
        <List
          loading={exports.isPending}
          dataSource={exports.data ?? []}
          locale={{ emptyText: <EmptyText>{t('reports.no_exports')}</EmptyText> }}
          renderItem={(item) => (
            <List.Item
              actions={
                item.status === 'ready'
                  ? [
                      <a
                        key="download"
                        href={exportFileUrl(item.id)}
                        download
                        data-testid={`report-export-download-${item.id}`}
                      >
                        {t('reports.download')}
                      </a>,
                    ]
                  : []
              }
            >
              <List.Item.Meta
                title={
                  <Space wrap>
                    <span>{item.title}</span>
                    <Tag>{t(`report_export_format.${item.format}`)}</Tag>
                    <ToneTag
                      tone={STATUS_TONE[item.status]}
                      testId={`report-export-status-${item.id}`}
                    >
                      {t(`report_export_status.${item.status}`)}
                    </ToneTag>
                  </Space>
                }
                description={
                  <Space direction="vertical" size={0}>
                    <span>{dates.format(item.created_at)}</span>
                    {item.row_count !== null && (
                      <span>{t('reports.export_rows', { count: item.row_count })}</span>
                    )}
                    {item.problem && (
                      <Typography.Text type="danger">
                        {t(`report_export_problem.${item.problem}`)}
                      </Typography.Text>
                    )}
                  </Space>
                }
              />
            </List.Item>
          )}
        />
      </Drawer>
    </>
  );
}

type SettingsChanges = Pick<
  ReportSettings,
  | 'week_start'
  | 'interactive_timeout_seconds'
  | 'export_link_days'
  | 'max_export_rows'
  | 'footer_text'
>;
// The report settings by the names this drawer gives them (QA WP-029 BUG-05).
const SETTING_NAMES: Record<string, string> = {
  week_start: 'reports.week_start',
  interactive_timeout_seconds: 'reports.timeout_seconds',
  export_link_days: 'reports.link_days',
  max_export_rows: 'reports.max_rows',
  footer_text: 'reports.footer_text',
};

const settingsView = (settings: ReportSettings | null | undefined): SettingsChanges | undefined =>
  settings == null
    ? undefined
    : {
        week_start: settings.week_start,
        interactive_timeout_seconds: settings.interactive_timeout_seconds,
        export_link_days: settings.export_link_days,
        max_export_rows: settings.max_export_rows,
        footer_text: settings.footer_text ?? null,
      };

/** Report settings for admins (D-041): week start, time limit, link lifetime, rows per file, footer. */
export function ReportSettingsButton() {
  const t = useLabels();
  const { can } = useAccess();
  const [open, setOpen] = useState(false);
  const settings = useReportSettings(open);
  const update = useUpdateReportSettings();
  // The saved settings the form was filled from (their version goes with the save): live changes
  // refill an untouched form; with edits, a save meets them in the conflict dialog (BUG-05).
  const [base, setBase] = useState<ReportSettings | null>(null);
  const [dirty, setDirty] = useState(false);
  const conflict = useConflict();
  const problem = useFormProblem();
  const [sent, setSent] = useState<SettingsChanges>();
  const latest = settings.data;
  if (latest !== undefined && latest.version !== base?.version && (base === null || !dirty)) {
    setBase(latest);
  }
  if (!(can('config.reports') || can('settings.manage'))) return null;
  const data = base;
  const submit = (changes: SettingsChanges, version: number) => {
    update.mutate(
      { version, changes },
      {
        onSuccess: (saved) => {
          setBase(saved);
          setDirty(false);
        },
        onError: (error) => {
          if (conflict.take(error)) setSent(changes);
          else problem.show(error);
        },
      },
    );
  };

  return (
    <>
      <Button
        icon={<SettingOutlined />}
        onClick={() => {
          setOpen(true);
        }}
        data-testid="report-settings"
      >
        {t('reports.settings')}
      </Button>
      <Drawer
        open={open}
        title={t('reports.settings')}
        onClose={() => {
          setOpen(false);
        }}
        width={420}
      >
        {data && (
          <Form
            layout="vertical"
            key={data.version}
            initialValues={data}
            onValuesChange={() => {
              setDirty(true);
            }}
            onFinish={(values: typeof data) => {
              submit(
                {
                  week_start: values.week_start,
                  interactive_timeout_seconds: values.interactive_timeout_seconds,
                  export_link_days: values.export_link_days,
                  max_export_rows: values.max_export_rows,
                  // Empty puts the shipped line back (the server keeps null).
                  footer_text: values.footer_text?.trim() ? values.footer_text.trim() : null,
                },
                data.version,
              );
            }}
          >
            <Form.Item name="week_start" label={t('reports.week_start')}>
              <Select
                options={(['monday', 'sunday', 'saturday'] as const).map((d) => ({
                  value: d,
                  label: t(`report_week_start.${d}`),
                }))}
                data-testid="report-settings-week-start"
              />
            </Form.Item>
            <Form.Item name="interactive_timeout_seconds" label={t('reports.timeout_seconds')}>
              <InputNumber min={5} max={60} />
            </Form.Item>
            <Form.Item name="export_link_days" label={t('reports.link_days')}>
              <InputNumber min={1} max={30} />
            </Form.Item>
            <Form.Item name="max_export_rows" label={t('reports.max_rows')}>
              <InputNumber min={1000} max={1_000_000} step={1000} />
            </Form.Item>
            {/* VMQA-55 PR B: the PDF report page's footer line (0289); empty: the shipped line. */}
            <Form.Item
              name="footer_text"
              label={t('reports.footer_text')}
              extra={t('reports.footer_text_help')}
            >
              <Input
                count={lengthLimit(200)}
                placeholder={t('reports.pdf.confidential')}
                data-testid="report-settings-footer"
              />
            </Form.Item>
            <FormProblem problem={problem} />
            <WriteButton
              type="primary"
              htmlType="submit"
              loading={update.isPending}
              data-testid="report-settings-save"
            >
              {t('reports.save')}
            </WriteButton>
          </Form>
        )}
        <ConflictDialog
          open={conflict.open}
          error={conflict.error}
          fieldLabel={(field) => t(SETTING_NAMES[field] ?? 'reports.settings')}
          opened={settingsView(base)}
          latest={settingsView(latest)}
          onReload={() => {
            conflict.clear();
            update.reset();
            if (latest !== undefined) setBase(latest);
            setDirty(false);
          }}
          onKeepMine={() => {
            conflict.clear();
            update.reset();
            if (sent !== undefined) submit(sent, conflict.latestVersion ?? latest?.version ?? 0);
          }}
        />
      </Drawer>
    </>
  );
}
