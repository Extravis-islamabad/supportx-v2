import { DownloadOutlined, UploadOutlined } from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Flex,
  Form,
  Progress,
  Select,
  Steps,
  Table,
  Tag,
  Typography,
} from 'antd';
import { useRef, useState } from 'react';

import {
  fileLink,
  KB_IMPORT_PROGRESS,
  kbImportKeys,
  useKbImport,
  useKbImports,
  useRunKbImport,
  useStartKbImport,
  useUser,
  type KbImport,
  type KbImportMode,
  type KbImportProblem,
  type KbImportResult,
} from '@supportx/api-client';
import { usePersonalChannel } from '@supportx/realtime';
import { NoAccess, reportError, useAccess, useDateTime, useLabel, WriteButton } from '@supportx/ui';

import { problemText } from '../../assets/problemText';
import { columnText, failureText, rowProblemText, WORDS } from './importText';
import sampleUrl from './knowledge-import-sample.csv?url';

// Admin › Import articles (WP-060 S7; REQ-KB-088), on the asset import's pattern: a CSV or Excel
// file with fixed columns (the sample file shows them), a dry run that saves nothing and says
// what each row would do, then the run. Both run on the server; their progress arrives live on
// the person's own channel. The history lists every import with its file, who ran it and its
// results (AC4). The server decides who may import and publish; the page only asks.

const MODES: KbImportMode[] = ['create', 'create_update'];
const MAX_BYTES = Number(WORDS.max_mb) * 1024 * 1024; // the cap the server holds too

function PersonChip({ id }: { id: string | null }) {
  const t = useLabel();
  const user = useUser(id ?? undefined, { silent: true });
  return <bdi dir="auto">{user.data?.display_name ?? t('audit.ui.erased_person')}</bdi>;
}

async function download(id: string) {
  try {
    window.open(await fileLink(id, 'attachment'), '_blank', 'noopener');
  } catch (error) {
    reportError(error);
  }
}

function ImportProgress({
  job,
  onRun,
  running,
}: {
  job: KbImport;
  onRun: () => void;
  running: boolean;
}) {
  const t = useLabel();
  const busy = job.status === 'queued' || job.status === 'running';
  const percent = job.total === 0 ? 0 : Math.round((job.processed / job.total) * 100);
  const counts = {
    created: job.created_count,
    updated: job.updated_count,
    failed: job.failed_count,
  };
  const topics = job.dry_run ? job.topics_planned : job.topics_created.length;
  return (
    <Flex vertical gap={12} data-testid="kb-import-progress">
      <Typography.Text strong>{t(`kb_import_status.${job.status}`)}</Typography.Text>
      {busy && (
        <>
          <Progress percent={percent} />
          <Typography.Text>
            {t(job.dry_run ? 'knowledge.import.checking' : 'knowledge.import.importing', {
              processed: job.processed,
              total: job.total,
            })}
          </Typography.Text>
        </>
      )}
      {job.status === 'failed' && (
        <Alert
          type="error"
          showIcon
          message={failureText(t, job)}
          data-testid="kb-import-failure"
        />
      )}
      {(job.status === 'checked' || job.status === 'done') && (
        <>
          <Typography.Text data-testid="kb-import-counts">
            {t(
              job.status === 'checked' ? 'knowledge.import.would' : 'knowledge.import.did',
              counts,
            )}
          </Typography.Text>
          <Typography.Text data-testid="kb-import-topics">
            {t(
              job.status === 'checked'
                ? 'knowledge.import.topics_would'
                : 'knowledge.import.topics_did',
              { count: topics },
            )}
          </Typography.Text>
          <Typography.Text type="secondary" data-testid="kb-import-publish">
            {t(job.publish ? 'knowledge.import.will_publish' : 'knowledge.import.as_drafts')}
          </Typography.Text>
          {job.status === 'checked' && (
            <Typography.Text type="secondary">
              {t('knowledge.import.nothing_saved')}
            </Typography.Text>
          )}
        </>
      )}
      {job.results.length > 0 && (
        <Table<KbImportResult>
          size="small"
          rowKey={(row) => String(row.row)}
          pagination={{ pageSize: 10, hideOnSinglePage: true }}
          dataSource={job.results}
          data-testid="kb-import-results"
          columns={[
            { key: 'row', title: t('knowledge.import.row'), render: (_, row) => row.row },
            {
              key: 'outcome',
              title: t('knowledge.import.outcome'),
              render: (_, row) => t(`kb_import_outcome.${row.outcome}`),
            },
            {
              key: 'topics',
              title: t('knowledge.import.new_topics'),
              render: (_, row) => row.new_topics,
            },
          ]}
        />
      )}
      {job.problems.length > 0 && (
        <Table<KbImportProblem>
          size="small"
          rowKey={(row) => `${String(row.row)}-${row.field ?? ''}-${row.code}`}
          pagination={{ pageSize: 10, hideOnSinglePage: true }}
          dataSource={job.problems}
          data-testid="kb-import-problems"
          columns={[
            { key: 'row', title: t('knowledge.import.row'), render: (_, row) => row.row },
            {
              key: 'column',
              title: t('knowledge.import.column'),
              render: (_, row) => columnText(t, row.field),
            },
            {
              key: 'problem',
              title: t('knowledge.import.problem'),
              render: (_, row) => rowProblemText(t, row.code),
            },
          ]}
        />
      )}
      {job.status === 'checked' && job.dry_run && (
        <WriteButton type="primary" loading={running} onClick={onRun} data-testid="kb-import-run">
          {t('knowledge.import.run')}
        </WriteButton>
      )}
    </Flex>
  );
}

function History() {
  const t = useLabel();
  const { format } = useDateTime();
  const jobs = useKbImports();
  return (
    <Card title={t('knowledge.import.history')} data-testid="kb-import-history">
      <Table<KbImport>
        size="small"
        rowKey="id"
        loading={jobs.isLoading}
        dataSource={jobs.data ?? []}
        pagination={{ pageSize: 10, hideOnSinglePage: true }}
        locale={{ emptyText: t('knowledge.import.history_empty') }}
        scroll={{ x: 'max-content' }}
        columns={[
          {
            key: 'when',
            title: t('knowledge.import.when'),
            render: (_, job) => format(job.created_at),
          },
          {
            key: 'by',
            title: t('knowledge.import.by'),
            render: (_, job) => <PersonChip id={job.created_by} />,
          },
          {
            key: 'file',
            title: t('knowledge.import.file'),
            render: (_, job) => (
              <Flex gap={8} align="center" wrap>
                <bdi dir="auto">{job.file_name}</bdi>
                {job.file_id !== null && (
                  <Button
                    size="small"
                    icon={<DownloadOutlined />}
                    aria-label={t('knowledge.import.download')}
                    title={t('knowledge.import.download')}
                    onClick={() => {
                      if (job.file_id !== null) void download(job.file_id);
                    }}
                    data-testid={`kb-import-download-${job.id}`}
                  />
                )}
                {job.file_purged_at != null && (
                  <Typography.Text type="secondary" data-testid={`kb-import-purged-${job.id}`}>
                    {t('knowledge.import.file_purged')}
                  </Typography.Text>
                )}
              </Flex>
            ),
          },
          {
            key: 'status',
            title: t('knowledge.import.status'),
            render: (_, job) => (
              <Flex gap={4} wrap>
                <span>{t(`kb_import_status.${job.status}`)}</span>
                {job.dry_run && <Tag>{t('knowledge.import.dry_run')}</Tag>}
              </Flex>
            ),
          },
          {
            key: 'counts',
            title: t('knowledge.import.rows'),
            render: (_, job) =>
              t('knowledge.import.counts', {
                created: job.created_count,
                updated: job.updated_count,
                failed: job.failed_count,
              }),
          },
        ]}
      />
    </Card>
  );
}

/** Upload, a dry run with each row's result, then the run; the history below. */
export function KnowledgeImportPage() {
  const t = useLabel();
  const { can } = useAccess();
  const allowed = can('knowledge.import');
  const queryClient = useQueryClient();
  const start = useStartKbImport();
  const runImport = useRunKbImport();
  const [mode, setMode] = useState<KbImportMode>('create');
  const [publish, setPublish] = useState(false);
  const [file, setFile] = useState<File>();
  const [jobId, setJobId] = useState<string>();
  const [problem, setProblem] = useState<string | null>(null);
  const [key, setKey] = useState(() => crypto.randomUUID());
  const input = useRef<HTMLInputElement>(null);
  const job = useKbImport(jobId);
  usePersonalChannel(
    (message) => {
      if (message.type !== KB_IMPORT_PROGRESS) return;
      void queryClient.invalidateQueries({ queryKey: kbImportKeys.all });
      for (const id of message.ids) {
        void queryClient.invalidateQueries({ queryKey: kbImportKeys.one(id) });
      }
    },
    {
      covers:
        jobId === undefined ? [kbImportKeys.all] : [kbImportKeys.all, kbImportKeys.one(jobId)],
    },
  );
  if (!allowed) return <NoAccess titleKey="nav.admin_knowledge_import" />;
  const reset = () => {
    setFile(undefined);
    setJobId(undefined);
    setProblem(null);
    setKey(crypto.randomUUID());
  };
  const check = () => {
    if (file === undefined) return;
    setProblem(null);
    if (file.size > MAX_BYTES) {
      setProblem(t('errors.kb_import_file_too_large', WORDS));
      return;
    }
    start.mutate(
      { key, file, mode, publish },
      {
        onSuccess: (made) => {
          setJobId(made.id);
        },
        onError: (error) => {
          setProblem(problemText(t, error));
        },
      },
    );
  };
  const run = () => {
    if (job.data === undefined) return;
    setProblem(null);
    runImport.mutate(
      { id: job.data.id, version: job.data.version },
      {
        onError: (error) => {
          setProblem(problemText(t, error));
        },
      },
    );
  };
  const current = job.data;
  const step = current === undefined ? 0 : current.dry_run ? 1 : 2;
  return (
    <Flex vertical gap={16} data-testid="kb-import-page">
      <Card>
        <Flex vertical gap={16}>
          <Typography.Paragraph style={{ marginBottom: 0 }}>
            {t('knowledge.import.intro')}
          </Typography.Paragraph>
          <a href={sampleUrl} download="knowledge-import-sample.csv" data-testid="kb-import-sample">
            <DownloadOutlined /> {t('knowledge.import.sample')}
          </a>
          <Steps
            size="small"
            current={step}
            items={[
              { title: t('knowledge.import.step_upload') },
              { title: t('knowledge.import.step_check') },
              { title: t('knowledge.import.step_run') },
            ]}
          />
          {problem !== null && (
            <Alert type="error" showIcon message={problem} data-testid="kb-import-problem" />
          )}
          {current === undefined ? (
            <Form layout="vertical" component="div">
              <Form.Item label={t('knowledge.import.mode')}>
                <Select
                  value={mode}
                  onChange={setMode}
                  options={MODES.map((m) => ({ value: m, label: t(`kb_import_mode.${m}`) }))}
                  data-testid="kb-import-mode"
                />
              </Form.Item>
              <Form.Item help={t('knowledge.import.publish_help')}>
                <Checkbox
                  checked={publish}
                  onChange={(event) => {
                    setPublish(event.target.checked);
                  }}
                  data-testid="kb-import-publish-tick"
                >
                  {t('knowledge.import.publish')}
                </Checkbox>
              </Form.Item>
              <Form.Item
                label={t('knowledge.import.file')}
                help={t('knowledge.import.limits', WORDS)}
              >
                <input
                  ref={input}
                  type="file"
                  accept=".csv,.txt,.xlsx"
                  // Out of sight and out of the tab order: the styled button opens it (the asset
                  // import's QA 2026-11-12 F-03 fix).
                  hidden
                  style={{ display: 'none' }}
                  tabIndex={-1}
                  aria-hidden
                  onChange={(event) => {
                    setFile(event.target.files?.[0]);
                  }}
                  data-testid="kb-import-file"
                />
                <Flex gap={8} align="center" wrap>
                  <Button
                    icon={<UploadOutlined />}
                    onClick={() => {
                      input.current?.click();
                    }}
                  >
                    {t('knowledge.import.choose_file')}
                  </Button>
                  <Typography.Text
                    type={file === undefined ? 'secondary' : undefined}
                    data-testid="kb-import-file-name"
                  >
                    {file === undefined ? (
                      t('knowledge.import.no_file')
                    ) : (
                      <bdi dir="auto">{file.name}</bdi>
                    )}
                  </Typography.Text>
                </Flex>
              </Form.Item>
              <WriteButton
                type="primary"
                disabled={file === undefined}
                whyDisabled={file === undefined ? t('knowledge.import.choose_file') : undefined}
                loading={start.isPending}
                onClick={check}
                data-testid="kb-import-check"
              >
                {t('knowledge.import.check')}
              </WriteButton>
            </Form>
          ) : (
            <>
              <ImportProgress job={current} onRun={run} running={runImport.isPending} />
              {(current.status === 'done' || current.status === 'failed') && (
                <Button onClick={reset} data-testid="kb-import-again">
                  {t('knowledge.import.again')}
                </Button>
              )}
            </>
          )}
        </Flex>
      </Card>
      <History />
    </Flex>
  );
}
