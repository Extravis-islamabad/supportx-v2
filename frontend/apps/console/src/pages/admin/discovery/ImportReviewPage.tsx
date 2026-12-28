import { useQueryClient } from '@tanstack/react-query';
import { Alert, Button, Card, Empty, Flex, Select, Space, Table, Typography } from 'antd';
import { useState } from 'react';
import { Link, useParams } from 'react-router';

import {
  discoveryKeys,
  useDecideImportRow,
  useImportReviewRows,
  useImportRun,
  type ImportDecision,
  type ImportRow,
} from '@supportx/api-client';
import { useTenantChannel } from '@supportx/realtime';
import { ToneTag, useAccess, useLabel, type Tone } from '@supportx/ui';

import { problemText } from '../../assets/problemText';
import { ADMIN_IMPORT_SOURCES, mergeChoices, type Review } from './importReview';

// BID-047 (D-246): the rows an import held for a person to decide, one run at a time. Each says
// why (a labelled code), the row's values as this reader may see them (the server drops money
// without `assets.view_financials` and names it in `hidden`) and the assets it names. A person
// with `assets.manage` adds it as new, applies it to one of those assets, or leaves it out;
// If-Match on the row. Live: a decision moves the run on, and `discovery.sources_changed`
// refetches. No bulk decisions yet (a follow-up after 30 Jan).

const STATE_TONE: Record<string, Tone> = {
  open: 'warning',
  accepted: 'success',
  merged: 'success',
  rejected: 'default',
  expired: 'default',
};

export function ImportReviewPage() {
  const t = useLabel();
  const access = useAccess();
  const queryClient = useQueryClient();
  const { runId = '' } = useParams();
  const run = useImportRun(runId, runId !== '');
  const rows = useImportReviewRows(runId, runId !== '');
  useTenantChannel(
    (event) => {
      if (event.type === 'discovery.sources_changed') {
        void queryClient.invalidateQueries({ queryKey: discoveryKeys.all });
      }
    },
    { covers: [discoveryKeys.all] },
  );
  const manage = access.can('assets.manage');
  const back = (
    <Link to={ADMIN_IMPORT_SOURCES} data-testid="import-review-back">
      {t('import_review.back')}
    </Link>
  );
  if (run.isError) {
    return (
      <Flex vertical gap={12}>
        {back}
        <Alert
          type="error"
          showIcon
          message={problemText(t, run.error) ?? t('import_review.not_found')}
          data-testid="import-review-error"
        />
      </Flex>
    );
  }
  const items = (rows.data?.pages ?? []).flatMap((page) => page.items);
  const remaining = run.data?.awaiting_review_count;
  return (
    <Flex vertical gap={12} data-testid="import-review">
      {back}
      <Flex justify="space-between" align="center" wrap gap={8}>
        <Typography.Title level={3} style={{ margin: 0 }}>
          {t('import_review.title')}
        </Typography.Title>
        {remaining !== undefined && (
          <ToneTag tone={remaining > 0 ? 'warning' : 'success'} testId="import-review-left">
            {remaining > 0
              ? t('import_review.left', { count: remaining })
              : t('import_review.done')}
          </ToneTag>
        )}
      </Flex>
      {!manage && <Alert type="info" showIcon message={t('import_review.read_only')} />}
      <Card size="small">
        <Table<ImportRow>
          size="small"
          rowKey="id"
          pagination={false}
          loading={rows.isLoading}
          dataSource={items}
          scroll={{ x: 'max-content' }}
          locale={{
            emptyText: rows.isLoading ? ' ' : <Empty description={t('import_review.none')} />,
          }}
          data-testid="import-review-rows"
          columns={[
            {
              key: 'row',
              title: t('import_review.row'),
              render: (_: unknown, row) => row.row_number,
            },
            {
              key: 'reason',
              title: t('import_review.reason'),
              render: (_: unknown, row) =>
                row.problems.map((p) => (
                  <div key={String(p.code)}>{t(`errors.field.${String(p.code)}`)}</div>
                )),
            },
            {
              key: 'values',
              title: t('import_review.values'),
              render: (_: unknown, row) => <RowValues review={row.review} />,
            },
            {
              key: 'candidates',
              title: t('import_review.candidates'),
              render: (_: unknown, row) => (
                <Candidates candidates={(row.review as Review | null)?.candidates ?? []} />
              ),
            },
            {
              key: 'decision',
              title: t('import_review.decision'),
              render: (_: unknown, row) =>
                row.state === 'open' && manage ? (
                  <Decide runId={runId} row={row} />
                ) : (
                  <Decided row={row} />
                ),
            },
          ]}
        />
        {rows.hasNextPage && (
          <Button
            style={{ marginBlockStart: 8 }}
            loading={rows.isFetchingNextPage}
            onClick={() => void rows.fetchNextPage()}
            data-testid="import-review-more"
          >
            {t('import_review.more')}
          </Button>
        )}
      </Card>
    </Flex>
  );
}

function RowValues({ review }: { review: Review | null }) {
  const t = useLabel();
  // The row's cells as the file had them (text); anything else is not shown.
  const values = Object.entries(review?.values ?? {}).flatMap(([key, v]) =>
    typeof v === 'string' || typeof v === 'number'
      ? String(v) === ''
        ? []
        : [[key, String(v)] as const]
      : [],
  );
  return (
    <Flex vertical gap={2}>
      {values.map(([key, value]) => (
        <span key={key}>
          {t(`asset_import_column.${key}`)}: <bdi dir="auto">{value}</bdi>
        </span>
      ))}
      {(review?.hidden ?? []).length > 0 && (
        <Typography.Text type="secondary" data-testid="import-review-hidden">
          {t('import_review.hidden_money')}
        </Typography.Text>
      )}
    </Flex>
  );
}

function Candidates({ candidates }: { candidates: NonNullable<Review['candidates']> }) {
  const t = useLabel();
  if (candidates.length === 0) return <span>{t('import_review.no_candidates')}</span>;
  return (
    <Flex vertical gap={2}>
      {candidates.map((c, i) =>
        c.id === null || c.hidden === true ? (
          <span key={`hidden-${String(i)}`}>
            {t(`import_review.role.${c.role}`)}: {t('import_review.candidate_hidden')}
          </span>
        ) : (
          <span key={c.id}>
            {t(`import_review.role.${c.role}`)}:{' '}
            <Link to={`/assets/${c.id}`}>
              <bdi dir="ltr">{c.tag}</bdi>
            </Link>
          </span>
        ),
      )}
    </Flex>
  );
}

function Decided({ row }: { row: ImportRow }) {
  const t = useLabel();
  const state = row.state ?? 'open';
  return (
    <Space size={4} wrap>
      <ToneTag tone={STATE_TONE[state] ?? 'default'}>{t(`import_row_state.${state}`)}</ToneTag>
      {row.record_id !== null && (
        <Link to={`/assets/${row.record_id}`}>{t('import_review.open_record')}</Link>
      )}
    </Space>
  );
}

function Decide({ runId, row }: { runId: string; row: ImportRow }) {
  const t = useLabel();
  const decide = useDecideImportRow();
  const choices = mergeChoices((row.review as Review | null)?.candidates ?? []);
  const [target, setTarget] = useState<string | undefined>(
    choices.length === 1 ? (choices[0]?.id ?? undefined) : undefined,
  );
  const [problem, setProblem] = useState<string | null>(null);
  const send = (decision: ImportDecision, mergeInto?: string) => {
    setProblem(null);
    decide.mutate(
      { runId, rowId: row.id, version: row.version, decision, mergeInto },
      {
        onError: (error) => {
          setProblem(problemText(t, error) ?? t('import_review.failed'));
        },
      },
    );
  };
  return (
    <Flex vertical gap={6} data-testid={`import-review-decide-${String(row.row_number)}`}>
      <Space size={6} wrap>
        <Button
          size="small"
          loading={decide.isPending}
          onClick={() => {
            send('accept');
          }}
          data-testid="import-review-accept"
        >
          {t('import_decision.accept')}
        </Button>
        {choices.length > 0 && (
          <>
            <Select
              size="small"
              style={{ minWidth: 140 }}
              aria-label={t('import_review.merge_into')}
              placeholder={t('import_review.merge_into')}
              value={target}
              onChange={(id: string) => {
                setTarget(id);
              }}
              options={choices.map((c) => ({ value: c.id ?? '', label: c.tag ?? '' }))}
              data-testid="import-review-merge-target"
            />
            <Button
              size="small"
              disabled={target === undefined}
              loading={decide.isPending}
              onClick={() => {
                if (target !== undefined) send('merge', target);
              }}
              data-testid="import-review-merge"
            >
              {t('import_decision.merge')}
            </Button>
          </>
        )}
        <Button
          size="small"
          danger
          loading={decide.isPending}
          onClick={() => {
            send('reject');
          }}
          data-testid="import-review-reject"
        >
          {t('import_decision.reject')}
        </Button>
      </Space>
      {problem !== null && (
        <Alert type="error" showIcon message={problem} data-testid="import-review-problem" />
      )}
    </Flex>
  );
}
