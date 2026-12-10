import { Alert, Button, Card, Empty, Flex, Grid, List, Space, Tag, Typography } from 'antd';
import { useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router';

import {
  useKbArticle,
  useKbArticles,
  useKbTopics,
  type KbArticle,
  type KbArticleRow,
  type KbLanguage,
} from '@supportx/api-client';
import {
  Drawer,
  NoAccess,
  PageHeader,
  RichTextView,
  useAccess,
  useAppearance,
  useDateTime,
  useLabel,
} from '@supportx/ui';

import { ArticleActions } from './ArticleActions';
import { useKnowledgeLive } from './live';
import { articleLanguage, topicPath } from './model';

const DECISIONS = ['approve', 'reject'] as const;
const dirOf = (language: string) => (language === 'ar' ? 'rtl' : 'ltr');

/**
 * The approval inbox (WP-033 3b, D-120): the articles awaiting my approval, each previewed side by
 * side with what readers see now, approved or sent back with a reason. Live: an article someone
 * else decides leaves the queue, and says so instead of vanishing.
 */
export function ApprovalInboxPage() {
  const t = useLabel();
  const { locale } = useAppearance();
  const dt = useDateTime(); // the person's date format (QA 12-09 P6-06)
  const { can } = useAccess();
  const allowed = can('knowledge.approve');
  const language = articleLanguage(locale);
  useKnowledgeLive(allowed);
  const list = useKbArticles({ view: 'awaiting_approval', language }, allowed);
  const topics = useKbTopics(allowed);
  const [params, setParams] = useSearchParams();
  const wide = Grid.useBreakpoint().md ?? true;
  // Articles this screen decided: when one leaves the queue it was us, not someone else.
  const [mine, setMine] = useState<ReadonlySet<string>>(new Set());
  const rows = useMemo(() => list.data ?? [], [list.data]);
  // One row per language version waiting (QA 12-09 P6-04): a row is its article and language.
  const chosen = params.get('article') ?? (wide ? rows[0]?.id : undefined);
  const chosenLanguage =
    params.get('lang') ??
    rows.find((r) => r.id === chosen)?.language ??
    (wide ? rows[0]?.language : undefined);
  const keyOf = (r: { id: string; language: string }) => `${r.id}:${r.language}`;
  const chosenKey = chosen === undefined ? undefined : `${chosen}:${chosenLanguage ?? language}`;

  if (!allowed) return <NoAccess titleKey="knowledge.inbox.title" />;

  const choose = (item: { id: string; language: string } | undefined) => {
    const next = new URLSearchParams(params);
    if (item === undefined) {
      next.delete('article');
      next.delete('lang');
    } else {
      next.set('article', item.id);
      next.set('lang', item.language);
    }
    setParams(next, { replace: true });
  };
  const decided = (key: string) => {
    setMine(new Set(mine).add(key));
    const after = rows.filter((r) => keyOf(r) !== key);
    choose(wide ? after[0] : undefined);
  };
  const gone =
    chosenKey !== undefined && list.data !== undefined && !rows.some((r) => keyOf(r) === chosenKey);
  const row = rows.find((r) => keyOf(r) === chosenKey);
  const preview =
    chosen === undefined ? null : gone ? (
      <Alert
        type="info"
        showIcon
        role="status"
        message={
          mine.has(chosenKey)
            ? t('knowledge.inbox.decided_by_you')
            : t('knowledge.inbox.decided_elsewhere')
        }
        action={
          rows[0] !== undefined && (
            <Button
              size="small"
              onClick={() => {
                choose(rows[0]);
              }}
              data-testid="kb-inbox-next"
            >
              {t('knowledge.inbox.next')}
            </Button>
          )
        }
        data-testid="kb-inbox-gone"
      />
    ) : (
      <Preview
        id={chosen}
        language={(row?.language ?? chosenLanguage ?? language) as KbLanguage}
        onDecided={() => {
          if (chosenKey !== undefined) decided(chosenKey);
        }}
      />
    );

  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <PageHeader
        title={t('knowledge.inbox.title')}
        testId="kb-inbox-header"
        extra={<Link to="/knowledge">{t('knowledge.inbox.back')}</Link>}
      />
      <Flex gap={16} align="start" vertical={!wide}>
        <Card
          title={t('knowledge.inbox.queue', { n: String(rows.length) })}
          style={{ width: wide ? 360 : '100%', flex: 'none' }}
          data-testid="kb-inbox-queue"
        >
          <List<KbArticleRow>
            loading={list.isPending}
            dataSource={rows}
            locale={{ emptyText: <Empty description={t('knowledge.inbox.empty')} /> }}
            renderItem={(item) => (
              <List.Item
                key={keyOf(item)}
                onClick={() => {
                  choose(item);
                }}
                style={{
                  cursor: 'pointer',
                  paddingInline: 8,
                  background:
                    keyOf(item) === chosenKey ? 'var(--ant-control-item-bg-active)' : undefined,
                }}
                aria-current={keyOf(item) === chosenKey ? 'true' : undefined}
                // One row per article keeps its plain ID; a second language version of the same
                // article adds its code (QA 12-09 P6-04).
                data-testid={
                  item.language !== language && rows.some((r) => r.id === item.id && r !== item)
                    ? `kb-inbox-item-${item.display_id}-${item.language}`
                    : `kb-inbox-item-${item.display_id}`
                }
              >
                <Flex vertical gap={2} style={{ minWidth: 0, width: '100%' }}>
                  <Typography.Link
                    ellipsis
                    dir="auto"
                    onClick={() => {
                      choose(item);
                    }}
                    lang={item.language}
                  >
                    {item.title}
                  </Typography.Link>
                  <Typography.Text type="secondary" ellipsis>
                    {[
                      item.display_id,
                      ...topicPath(topics.data ?? [], item.topic_id, language),
                    ].join(' · ')}
                  </Typography.Text>
                  {item.author_name != null && (
                    <Typography.Text type="secondary" data-testid="kb-inbox-author">
                      {t('knowledge.inbox.by', { name: item.author_name })}
                    </Typography.Text>
                  )}
                  <Space size={4}>
                    <Tag>{t(`knowledge.language.${item.language}`)}</Tag>
                    <Typography.Text type="secondary">{dt.format(item.updated_at)}</Typography.Text>
                  </Space>
                </Flex>
              </List.Item>
            )}
          />
        </Card>
        {wide ? (
          <div style={{ flex: 1, minWidth: 0 }}>{preview}</div>
        ) : (
          <Drawer
            open={chosen !== undefined}
            onClose={() => {
              choose(undefined);
            }}
            width="100%"
            title={row?.title ?? t('knowledge.inbox.title')}
            data-testid="kb-inbox-drawer"
          >
            {preview}
          </Drawer>
        )}
      </Flex>
    </Space>
  );
}

/** The version under review next to the published one, and the two decisions. */
function Preview({
  id,
  language,
  onDecided,
}: {
  id: string;
  language: KbLanguage;
  onDecided: () => void;
}) {
  const t = useLabel();
  const article = useKbArticle(id);
  const wide = Grid.useBreakpoint().lg ?? true;
  if (article.data === undefined) return <Card loading />;
  const data: KbArticle = article.data;
  const review = data.drafts[language];
  const live = data.published[language];
  return (
    <Card
      title={
        <Space wrap>
          <Typography.Text type="secondary">{data.display_id}</Typography.Text>
          <span dir="auto">{review?.title ?? ''}</span>
        </Space>
      }
      data-testid="kb-inbox-preview"
    >
      <Space direction="vertical" size="middle" style={{ width: '100%' }}>
        <Typography.Text type="secondary">
          {t('knowledge.inbox.owner', { name: data.owner_name ?? t('knowledge.inbox.unknown') })}
        </Typography.Text>
        {review?.change_note != null && review.change_note !== '' && (
          <Alert
            type="info"
            message={t('knowledge.inbox.note')}
            description={<span dir="auto">{review.change_note}</span>}
            data-testid="kb-inbox-note"
          />
        )}
        {live !== undefined && review !== undefined && live.title !== review.title && (
          <Alert
            type="warning"
            showIcon
            message={t('knowledge.inbox.title_changed', { before: live.title })}
            data-testid="kb-inbox-title-changed"
          />
        )}
        <ArticleActions
          article={data}
          language={language}
          onEdit={() => undefined}
          only={DECISIONS}
          onDecided={onDecided}
        />
        <Flex gap={16} vertical={!wide}>
          <Card
            size="small"
            type="inner"
            title={t('knowledge.inbox.in_review')}
            style={{ flex: 1, minWidth: 0 }}
            data-testid="kb-inbox-review"
          >
            <div dir={dirOf(language)} lang={language}>
              <RichTextView html={review?.body_html ?? null} testId="kb-inbox-review-body" />
            </div>
          </Card>
          <Card
            size="small"
            type="inner"
            title={t('knowledge.inbox.published')}
            style={{ flex: 1, minWidth: 0 }}
            data-testid="kb-inbox-published"
          >
            {live === undefined ? (
              <Typography.Text type="secondary" data-testid="kb-inbox-first">
                {t('knowledge.inbox.first_version')}
              </Typography.Text>
            ) : (
              <div dir={dirOf(language)} lang={language}>
                <RichTextView html={live.body_html} testId="kb-inbox-published-body" />
              </div>
            )}
          </Card>
        </Flex>
      </Space>
    </Card>
  );
}
