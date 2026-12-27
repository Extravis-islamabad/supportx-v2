import { ReadOutlined } from '@ant-design/icons';
import { Flex, List, Result, Skeleton, Typography, theme } from 'antd';
import type { ReactNode } from 'react';
import { Fragment } from 'react';
import { Link } from 'react-router';

import { type KbPortalArticleRow, type KbSnippetPart } from '@supportx/api-client';
import { EmptyText, describeError, useDateTime, useLabel } from '@supportx/ui';

import { isKnowledgeOff } from './model';

// WP-060 S2 (REQ-KB-081, 082): components the portal's three knowledge pages share.

/** Knowledge switched off for requesters, or another failure: said in words, never a code. */
export function KnowledgeUnavailable({ error }: { error: unknown }) {
  const t = useLabel();
  const { token } = theme.useToken();
  const off = isKnowledgeOff(error);
  return (
    <div data-testid="portal-kb-off">
      <Result
        icon={
          <ReadOutlined aria-hidden style={{ fontSize: 64, color: token.colorTextSecondary }} />
        }
        title={
          <h1 style={{ fontSize: 'inherit', margin: 0 }}>
            {off ? t('knowledge.portal.off_title') : describeError(error, t).title}
          </h1>
        }
        subTitle={off ? t('knowledge.portal.off_body') : undefined}
      />
    </div>
  );
}

/** A search snippet: the found words marked, everything as text (never HTML). */
function Snippet({ parts }: { parts: KbSnippetPart[] }) {
  return (
    <bdi dir="auto">
      {parts.map((part, index) =>
        part.mark ? (
          <mark key={index}>{part.text}</mark>
        ) : (
          <Fragment key={index}>{part.text}</Fragment>
        ),
      )}
    </bdi>
  );
}

/** Article rows linking to their page, with when each was last updated. */
export function ArticleList({
  rows,
  loading,
  empty,
  testId,
}: {
  rows: KbPortalArticleRow[] | undefined;
  loading: boolean;
  /** What an empty list says: a sentence, or a whole EmptyState. */
  empty: ReactNode;
  testId: string;
}) {
  const { format } = useDateTime();
  if (loading) return <Skeleton active paragraph={{ rows: 2 }} />;
  return (
    <List
      bordered
      data-testid={testId}
      dataSource={rows ?? []}
      locale={{ emptyText: typeof empty === 'string' ? <EmptyText>{empty}</EmptyText> : empty }}
      renderItem={(row) => (
        <List.Item key={row.id} data-testid={`portal-kb-row-${row.id}`}>
          <Flex vertical gap={2} style={{ minWidth: 0 }}>
            <Link to={`/knowledge/articles/${row.id}`}>
              <Typography.Text strong>
                <bdi dir="auto" lang={row.language}>
                  {row.title}
                </bdi>
              </Typography.Text>
            </Link>
            {row.snippet !== undefined && row.snippet.length > 0 && (
              <Typography.Text type="secondary" lang={row.language}>
                <Snippet parts={row.snippet} />
              </Typography.Text>
            )}
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              <span dir="ltr">{row.display_id}</span>
              {' · '}
              <time dateTime={row.updated_at}>{format(row.updated_at)}</time>
            </Typography.Text>
          </Flex>
        </List.Item>
      )}
    />
  );
}
