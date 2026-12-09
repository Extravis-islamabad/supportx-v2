import { useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  App as AntApp,
  Button,
  Flex,
  Input,
  Popconfirm,
  Select,
  Skeleton,
  Table,
  Tag,
  Typography,
  type TableColumnsType,
} from 'antd';
import { useMemo, useRef, useState } from 'react';

import {
  queryKeys,
  useNotificationLayout,
  useNotificationTemplate,
  useNotificationTemplateVersions,
  useNotificationTemplates,
  usePreviewNotificationTemplate,
  useResetNotificationTemplate,
  useRestoreNotificationTemplate,
  useSaveNotificationLayout,
  useSaveNotificationTemplate,
  useSendTestNotificationTemplate,
  PREVIEW_MISSING,
  type NotificationLayout,
  type NotificationPreview,
  type NotificationTemplate,
  type NotificationTemplateSummary,
  type NotificationTemplateTexts,
} from '@supportx/api-client';
import { useTenantChannel } from '@supportx/realtime';
import {
  Drawer,
  EmptyText,
  FormProblem,
  SettingsCard,
  useDateTime,
  useFormProblem,
  useLabel,
  WriteButton,
} from '@supportx/ui';

// WP-056 S1 (REQ-NTF-011, REQ-NTF-013): Admin › Notifications › Templates. Every event's message
// per language, shipped until saved; the shared header and footer; versions, restore and reset.
// Live (rule c): another admin's change reaches this page through the tenant channel.

const LANGUAGES = ['en', 'ar', 'ur'] as const;

/** The server's words for one field (`body.<part>`), labelled, never its code (rule d). */
function FieldMessages({
  problem,
  field,
}: {
  problem: ReturnType<typeof useFormProblem>;
  field: string;
}) {
  const t = useLabel();
  const found = (problem.error?.problem?.errors ?? []).filter((e) => e.field === `body.${field}`);
  if (found.length === 0) return null;
  return (
    <Flex vertical gap={2} role="alert" data-testid={`template-errors-${field}`}>
      {found.map((e, i) => (
        <Typography.Text type="danger" key={`${e.code}-${String(i)}`}>
          {t(e.message_key, e.params)}
        </Typography.Text>
      ))}
    </Flex>
  );
}
type Part = keyof NotificationTemplateTexts;
const PARTS: Part[] = ['subject', 'body', 'in_app'];

export function NotificationTemplatesPage() {
  const t = useLabel();
  const queryClient = useQueryClient();
  const [language, setLanguage] = useState<string>('en');
  const [open, setOpen] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const list = useNotificationTemplates(language);
  const { format } = useDateTime();
  useTenantChannel(
    (event) => {
      if (event.type === 'notifications.templates_changed') {
        void queryClient.invalidateQueries({ queryKey: queryKeys.notifications.templates });
      }
    },
    { covers: [queryKeys.notifications.templates] },
  );

  const query = search.trim().toLocaleLowerCase();
  const rows = useMemo(
    () =>
      (list.data ?? []).filter(
        (row) =>
          query === '' ||
          `${t(`notification_event.${row.event_code}`)} ${t(`notification_area.${row.record_type}`)}`
            .toLocaleLowerCase()
            .includes(query),
      ),
    [list.data, query, t],
  );
  const columns: TableColumnsType<NotificationTemplateSummary> = [
    {
      key: 'event',
      title: t('notification_templates.col.event'),
      render: (_, row) => (
        <Flex vertical gap={4}>
          <Typography.Text strong>{t(`notification_event.${row.event_code}`)}</Typography.Text>
          <Typography.Text type="secondary">
            {t(`notification_area.${row.record_type}`)}
          </Typography.Text>
        </Flex>
      ),
    },
    {
      key: 'state',
      title: t('notification_templates.col.state'),
      render: (_, row) => (
        <Flex gap={4} wrap>
          {row.locked && <Tag>{t('notification_templates.locked')}</Tag>}
          {!row.locked && row.is_default && <Tag>{t('notification_templates.shipped')}</Tag>}
          {!row.is_default && (
            <Tag color="blue">
              {t('notification_templates.changed', { when: format(row.updated_at) })}
            </Tag>
          )}
          {row.new_default_available && (
            <Tag color="gold" data-testid={`template-new-default-${row.event_code}`}>
              {t('notification_templates.new_default')}
            </Tag>
          )}
        </Flex>
      ),
    },
    {
      key: 'open',
      title: t('notification_templates.col.actions'),
      render: (_, row) => (
        <Button
          size="small"
          onClick={() => {
            setOpen(row.event_code);
          }}
          data-testid={`template-open-${row.event_code}`}
        >
          {row.locked ? t('notification_templates.view') : t('notification_templates.edit')}
        </Button>
      ),
    },
  ];

  return (
    <Flex vertical gap={16}>
      <Flex gap={12} wrap align="center">
        <Select
          value={language}
          onChange={setLanguage}
          aria-label={t('notification_templates.language')}
          options={LANGUAGES.map((code) => ({ value: code, label: t(`locale.${code}`) }))}
          style={{ minWidth: 160 }}
          data-testid="template-language"
        />
        <Input.Search
          allowClear
          value={search}
          onChange={(event) => {
            setSearch(event.target.value);
          }}
          placeholder={t('notification_templates.search')}
          aria-label={t('notification_templates.search')}
          style={{ maxWidth: 320 }}
        />
      </Flex>
      <LayoutCard language={language} />
      {list.isPending ? (
        <Skeleton active />
      ) : rows.length === 0 ? (
        <EmptyText>{t('notification_templates.none')}</EmptyText>
      ) : (
        <Table<NotificationTemplateSummary>
          rowKey="event_code"
          dataSource={rows}
          columns={columns}
          size="small"
          pagination={{ pageSize: 25, hideOnSinglePage: true }}
          scroll={{ x: 'max-content' }}
          data-testid="notification-templates"
        />
      )}
      <TemplateDrawer
        eventCode={open}
        language={language}
        onClose={() => {
          setOpen(null);
        }}
      />
    </Flex>
  );
}

/** Someone saved this while it was being edited here: the typing is kept until they choose. */
function ChangedElsewhere({ onLoad }: { onLoad: () => void }) {
  const t = useLabel();
  return (
    <Alert
      type="warning"
      showIcon
      message={t('notification_templates.changed_elsewhere')}
      action={
        <Button size="small" onClick={onLoad} data-testid="template-load-theirs">
          {t('notification_templates.load_theirs')}
        </Button>
      }
      data-testid="template-changed-elsewhere"
    />
  );
}

/** The shared header and footer of every e-mail in this language (REQ-NTF-011 AC4). */
function LayoutCard({ language }: { language: string }) {
  const t = useLabel();
  const layout = useNotificationLayout(language);
  return (
    <SettingsCard
      title={t('notification_templates.layout_title')}
      description={t('notification_templates.layout_help')}
      testId="template-layout"
    >
      {layout.data === undefined ? (
        <Skeleton active />
      ) : (
        // Keyed by the language: a save in another window never drops this person's typing.
        <LayoutForm key={language} language={language} saved={layout.data} />
      )}
    </SettingsCard>
  );
}

function LayoutForm({ language, saved }: { language: string; saved: NotificationLayout }) {
  const t = useLabel();
  const { message } = AntApp.useApp();
  const save = useSaveNotificationLayout();
  const problem = useFormProblem();
  const [base, setBase] = useState(saved);
  const [header, setHeader] = useState(saved.header);
  const [footer, setFooter] = useState(saved.footer);
  const dirty = header !== base.header || footer !== base.footer;
  const load = () => {
    setBase(saved);
    setHeader(saved.header);
    setFooter(saved.footer);
  };
  // Saved elsewhere (live): untouched, it follows; with typing, it says so (lane C, #835).
  // Their own save comes back as the new version with the same text: that is no conflict.
  const same = header === saved.header && footer === saved.footer;
  if (saved.version !== base.version && (!dirty || same)) load();
  const stale = saved.version !== base.version;
  return (
    <>
      {stale && <ChangedElsewhere onLoad={load} />}
      <FormProblem problem={problem} />
      <Flex vertical gap={8}>
        <Input.TextArea
          value={header}
          rows={2}
          aria-label={t('notification_templates.header')}
          placeholder={t('notification_templates.header')}
          onChange={(event) => {
            setHeader(event.target.value);
          }}
          data-testid="template-layout-header"
        />
        <FieldMessages problem={problem} field="header" />
        <Input.TextArea
          value={footer}
          rows={3}
          aria-label={t('notification_templates.footer')}
          placeholder={t('notification_templates.footer')}
          onChange={(event) => {
            setFooter(event.target.value);
          }}
          data-testid="template-layout-footer"
        />
        <FieldMessages problem={problem} field="footer" />
        <WriteButton
          type="primary"
          style={{ alignSelf: 'flex-start' }}
          loading={save.isPending}
          onClick={() => {
            problem.clear();
            save.mutate(
              { language, header, footer, version: base.version },
              {
                onSuccess: () => void message.success(t('notification_templates.saved')),
                onError: problem.show,
              },
            );
          }}
          data-testid="template-layout-save"
        >
          {t('notification_templates.save')}
        </WriteButton>
      </Flex>
    </>
  );
}

/** One event's message: edit the three parts, insert variables, see and restore versions. */
function TemplateDrawer({
  eventCode,
  language,
  onClose,
}: {
  eventCode: string | null;
  language: string;
  onClose: () => void;
}) {
  const t = useLabel();
  const one = useNotificationTemplate(eventCode, language);
  return (
    <Drawer
      open={eventCode !== null}
      onClose={onClose}
      width={720}
      title={eventCode === null ? '' : t(`notification_event.${eventCode}`)}
      destroyOnHidden
      data-testid="template-drawer"
    >
      {one.data === undefined ? (
        <Skeleton active />
      ) : (
        // Keyed by event and language: another admin's save never drops unsaved typing.
        <TemplateEditor
          key={`${one.data.event_code}-${language}`}
          template={one.data}
          language={language}
        />
      )}
    </Drawer>
  );
}

/**
 * REQ-NTF-012: the template on a real record, as you would read it (your own access picks what
 * shows; lane B), in this language and its direction (AC1), with empty values highlighted (AC3);
 * the texts being edited are previewed before they are saved. A test e-mail goes only to your own
 * address, marked "Test" (AC2).
 */
function TemplatePreview({
  template,
  language,
  texts,
}: {
  template: NotificationTemplate;
  language: string;
  texts: NotificationTemplateTexts | undefined;
}) {
  const t = useLabel();
  const { message } = AntApp.useApp();
  const preview = usePreviewNotificationTemplate();
  const sendTest = useSendTestNotificationTemplate();
  const problem = useFormProblem();
  const [record, setRecord] = useState('');
  const args = { eventCode: template.event_code, language, record: record.trim(), texts };
  // A preview shows only while the texts and record it was made from are unchanged (lane C).
  const [madeFrom, setMadeFrom] = useState('');
  const current = JSON.stringify(args);
  const shown = madeFrom === current ? preview.data : undefined;
  const labelOf = (name: string) => {
    const found = template.variables.find((v) => v.name === name);
    return found === undefined ? name : t(found.label);
  };
  return (
    <Flex vertical gap={8} data-testid="template-preview">
      <Typography.Title level={5}>{t('notification_templates.preview.title')}</Typography.Title>
      <Typography.Text type="secondary">{t('notification_templates.preview.help')}</Typography.Text>
      <FormProblem problem={problem} />
      <Flex gap={8} wrap>
        <Input
          value={record}
          onChange={(event) => {
            setRecord(event.target.value);
          }}
          placeholder={t('notification_templates.preview.record_placeholder')}
          aria-label={t('notification_templates.preview.record')}
          style={{ maxWidth: 240 }}
          data-testid="template-preview-record"
        />
        <Button
          disabled={args.record === ''}
          loading={preview.isPending}
          onClick={() => {
            problem.clear();
            setMadeFrom(current);
            preview.mutate(args, { onError: problem.show });
          }}
          data-testid="template-preview-show"
        >
          {t('notification_templates.preview.show')}
        </Button>
        <WriteButton
          disabled={args.record === ''}
          loading={sendTest.isPending}
          onClick={() => {
            problem.clear();
            sendTest.mutate(args, {
              onSuccess: () => void message.success(t('notification_templates.preview.test_sent')),
              onError: problem.show,
            });
          }}
          data-testid="template-send-test"
        >
          {t('notification_templates.preview.send_test')}
        </WriteButton>
      </Flex>
      {shown !== undefined && <PreviewShown shown={shown} labelOf={labelOf} />}
    </Flex>
  );
}

function PreviewShown({
  shown,
  labelOf,
}: {
  shown: NotificationPreview;
  labelOf: (name: string) => string;
}) {
  const t = useLabel();
  // Odd pieces are the names of empty variables (AC3): shown by their label, highlighted.
  const marked = (text: string) =>
    text.split(PREVIEW_MISSING).map((piece, index) =>
      index % 2 === 1 ? (
        <Tag color="warning" key={index} data-testid="template-preview-missing">
          {/* Not by colour alone (lane C): a screen reader hears that it has no value. */}
          <span className="sx-visually-hidden">{`${t('notification_templates.preview.no_value')} `}</span>
          {labelOf(piece)}
        </Tag>
      ) : (
        <span key={index}>{piece}</span>
      ),
    );
  return (
    <Flex
      vertical
      gap={8}
      dir={shown.direction}
      lang={shown.language}
      data-testid="template-preview-result"
    >
      {shown.missing.length > 0 && (
        <Alert
          type="warning"
          showIcon
          message={t('notification_templates.preview.missing', { count: shown.missing.length })}
        />
      )}
      {shown.fallback_parts.length > 0 && (
        <Alert type="info" showIcon message={t('notification_templates.preview.fallback')} />
      )}
      {(['subject', 'body', 'in_app'] as const).map((part) => (
        <Flex vertical gap={2} key={part}>
          <Typography.Text type="secondary">
            {t(`notification_templates.preview.${part}`)}
          </Typography.Text>
          <Typography.Paragraph
            style={{ whiteSpace: 'pre-wrap', marginBottom: 0 }}
            data-testid={`template-preview-${part}`}
          >
            {marked(shown[part])}
          </Typography.Paragraph>
        </Flex>
      ))}
    </Flex>
  );
}

function TemplateEditor({
  template,
  language,
}: {
  template: NotificationTemplate;
  language: string;
}) {
  const t = useLabel();
  const { message } = AntApp.useApp();
  const versions = useNotificationTemplateVersions(template.event_code, language);
  const save = useSaveNotificationTemplate();
  const reset = useResetNotificationTemplate();
  const restore = useRestoreNotificationTemplate();
  const problem = useFormProblem();
  const { format } = useDateTime();
  const [base, setBase] = useState(template);
  const [texts, setTexts] = useState<NotificationTemplateTexts>(template.texts);
  const dirty = PARTS.some((part) => texts[part] !== base.texts[part]);
  const load = () => {
    setBase(template);
    setTexts(template.texts);
  };
  // Changed elsewhere (live): untouched, it follows; with typing, it says so (lane C, #835).
  // Their own save comes back as the new version with the same text: that is no conflict.
  const same = PARTS.every((part) => texts[part] === template.texts[part]);
  if (template.version !== base.version && (!dirty || same)) load();
  const stale = template.version !== base.version;
  const [compare, setCompare] = useState<number | null>(null);
  // Where the picker inserts: the part last focused, at its cursor.
  const last = useRef<{ part: Part; at: number }>({ part: 'body', at: 0 });
  const locked = template.locked;
  // Saves name the version this person started from: a change elsewhere is a 409, never lost.
  const version = base.version;
  const done = (key: string) => () => void message.success(t(key));
  const insert = (name: string) => {
    const { part, at } = last.current;
    const token = `{{ ${name} }}`;
    setTexts((current) => {
      const text = current[part];
      const spot = Math.min(at, text.length);
      return { ...current, [part]: text.slice(0, spot) + token + text.slice(spot) };
    });
    // The next insert goes after this one (lane C, #835).
    last.current = { part, at: at + token.length };
  };
  const track =
    (part: Part) => (event: { currentTarget: HTMLInputElement | HTMLTextAreaElement }) => {
      last.current = { part, at: event.currentTarget.selectionStart ?? 0 };
    };
  const compared = (versions.data ?? []).find((v) => v.number === compare);

  return (
    <Flex vertical gap={12}>
      {stale && <ChangedElsewhere onLoad={load} />}
      {locked && <Alert type="info" showIcon message={t('notification_templates.locked_help')} />}
      {template.new_default_available && (
        <Alert
          type="warning"
          showIcon
          message={t('notification_templates.new_default_help')}
          data-testid="template-new-default-alert"
        />
      )}
      <FormProblem problem={problem} />
      <Select<string>
        showSearch
        disabled={locked}
        value={null}
        placeholder={t('notification_templates.insert_variable')}
        aria-label={t('notification_templates.insert_variable')}
        optionFilterProp="label"
        options={template.variables.map((v) => ({ value: v.name, label: t(v.label) }))}
        onChange={(name) => {
          insert(name);
        }}
        data-testid="template-variable-picker"
      />
      {PARTS.map((part) => {
        const shared = {
          value: texts[part],
          disabled: locked,
          'aria-label': t(`notification_templates.part.${part}`),
          onFocus: track(part),
          onSelect: track(part),
          onKeyUp: track(part),
          onClick: track(part),
          'data-testid': `template-${part}`,
        };
        return (
          <Flex vertical gap={4} key={part}>
            <Typography.Text strong>{t(`notification_templates.part.${part}`)}</Typography.Text>
            {part === 'body' ? (
              <Input.TextArea
                {...shared}
                rows={8}
                onChange={(event) => {
                  setTexts({ ...texts, body: event.target.value });
                }}
              />
            ) : (
              <Input
                {...shared}
                onChange={(event) => {
                  setTexts({ ...texts, [part]: event.target.value });
                }}
              />
            )}
            <FieldMessages problem={problem} field={part} />
          </Flex>
        );
      })}
      {!locked && (
        <Flex gap={8} wrap>
          <WriteButton
            type="primary"
            loading={save.isPending}
            onClick={() => {
              problem.clear();
              save.mutate(
                { eventCode: template.event_code, language, texts, version },
                { onSuccess: done('notification_templates.saved'), onError: problem.show },
              );
            }}
            data-testid="template-save"
          >
            {t('notification_templates.save')}
          </WriteButton>
          <Button
            onClick={() => {
              setTexts(template.shipped);
            }}
            data-testid="template-use-shipped"
          >
            {t('notification_templates.use_shipped')}
          </Button>
          {!template.is_default && (
            <Popconfirm
              title={t('notification_templates.reset_confirm')}
              okText={t('notification_templates.reset')}
              cancelText={t('notification_templates.cancel')}
              onConfirm={() => {
                reset.mutate(
                  { eventCode: template.event_code, language, version },
                  {
                    onSuccess: done('notification_templates.reset_done'),
                    onError: problem.show,
                  },
                );
              }}
            >
              <WriteButton danger loading={reset.isPending} data-testid="template-reset">
                {t('notification_templates.reset')}
              </WriteButton>
            </Popconfirm>
          )}
        </Flex>
      )}
      <TemplatePreview template={template} language={language} texts={locked ? undefined : texts} />
      <Typography.Title level={5}>{t('notification_templates.versions')}</Typography.Title>
      {(versions.data ?? []).length === 0 ? (
        <EmptyText>{t('notification_templates.no_versions')}</EmptyText>
      ) : (
        <Table
          rowKey="number"
          size="small"
          pagination={false}
          dataSource={versions.data ?? []}
          data-testid="template-versions"
          columns={[
            {
              key: 'number',
              title: t('notification_templates.col.version'),
              render: (_, v) =>
                v.restored_from === null
                  ? t('notification_templates.version', { number: v.number })
                  : t('notification_templates.version_restored', {
                      number: v.number,
                      from: v.restored_from,
                    }),
            },
            {
              key: 'when',
              title: t('notification_templates.col.when'),
              render: (_, v) => format(v.created_at),
            },
            {
              key: 'actions',
              title: t('notification_templates.col.actions'),
              render: (_, v) => (
                <Flex gap={4} wrap>
                  <Button
                    size="small"
                    onClick={() => {
                      setCompare(compare === v.number ? null : v.number);
                    }}
                    data-testid={`template-compare-${String(v.number)}`}
                  >
                    {t('notification_templates.compare')}
                  </Button>
                  {!locked && (
                    <WriteButton
                      size="small"
                      onClick={() => {
                        restore.mutate(
                          {
                            eventCode: template.event_code,
                            language,
                            number: v.number,
                            version,
                          },
                          {
                            onSuccess: done('notification_templates.restored'),
                            onError: problem.show,
                          },
                        );
                      }}
                      data-testid={`template-restore-${String(v.number)}`}
                    >
                      {t('notification_templates.restore')}
                    </WriteButton>
                  )}
                </Flex>
              ),
            },
          ]}
        />
      )}
      {compared !== undefined && (
        <Flex gap={12} wrap data-testid="template-compare">
          {[
            { key: 'now', title: t('notification_templates.compare_now'), texts },
            {
              key: 'then',
              title: t('notification_templates.version', { number: compared.number }),
              texts: compared.texts,
            },
          ].map((side) => (
            <Flex vertical gap={4} key={side.key} style={{ flex: '1 1 300px', minWidth: 0 }}>
              <Typography.Text strong>{side.title}</Typography.Text>
              {PARTS.map((part) => (
                <Typography.Paragraph
                  key={part}
                  style={{ whiteSpace: 'pre-wrap', marginBottom: 4 }}
                >
                  <Typography.Text type="secondary">
                    {t(`notification_templates.part.${part}`)}:{' '}
                  </Typography.Text>
                  {side.texts[part]}
                </Typography.Paragraph>
              ))}
            </Flex>
          ))}
        </Flex>
      )}
    </Flex>
  );
}
