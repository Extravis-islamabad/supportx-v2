import { PrinterOutlined, ReadOutlined } from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import { Alert, Button, Flex, List, Result, Segmented, Space, Timeline, Typography } from 'antd';
import { useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';

import {
  ApiError,
  queryKeys,
  useKbArticle,
  useKbArticleLinks,
  useKbHistory,
  useKbTopics,
  useKbTypes,
  useKbVersions,
  useSession,
  type KbArticle,
  type KbLanguage,
} from '@supportx/api-client';
import { useJoinParts, useListFormat } from '@supportx/labels';
import { refreshQueries, useRecordChannel } from '@supportx/realtime';
import {
  EmptyText,
  NoAccess,
  PresenceAvatars,
  PropertiesPanel,
  PropertyList,
  RecordHeader,
  RecordPage,
  RichTextView,
  useAccess,
  useAppearance,
  useDateTime,
  useLabel,
  Tabs,
} from '@supportx/ui';

import { ArticleActions } from './ArticleActions';
import { ArticleLinks } from './ArticleLinks';
import { ArticlePreview } from './ArticlePreview';
import { ArticleSettings } from './ArticleSettings';
import { AudienceSummary } from './AudienceFields';
import { useKnowledgeLive } from './live';
import {
  articleLanguage,
  headings,
  historyLine,
  LANGUAGES,
  shownLanguage,
  topicPath,
  typeName,
} from './model';
import { ArticleFlags, VersionStatusTag } from './tags';
import { FeedbackPanel, HelpfulPrompt } from './Votes';

/** The article page (REQ-KB-077, 078): live on its own channel `kb:{id}`. */
export function ArticlePage() {
  const t = useLabel();
  const { id } = useParams();
  const { can } = useAccess();
  const article = useKbArticle(id);
  useKnowledgeLive(can('knowledge.view'));
  if (!can('knowledge.view')) return <NoAccess titleKey="nav.knowledge" />;
  if (article.error instanceof ApiError && article.error.status === 404) {
    const withdrawn = article.error.code === 'kb_article_withdrawn';
    return (
      <div data-testid="kb-not-available">
        <Result
          status="404"
          title={t(withdrawn ? 'errors.kb_article_withdrawn' : 'errors.kb_article_not_found')}
          extra={
            <Link to="/knowledge" data-testid="kb-back">
              {t('knowledge.back')}
            </Link>
          }
        />
      </div>
    );
  }
  if (article.data === undefined) return null;
  return <ArticleView article={article.data} reload={() => article.refetch()} />;
}

function ArticleView({ article, reload }: { article: KbArticle; reload: () => Promise<unknown> }) {
  const t = useLabel();
  const navigate = useNavigate();
  const joinParts = useJoinParts();
  const { locale } = useAppearance();
  const queryClient = useQueryClient();
  const me = useSession().data?.user.id ?? null;
  const [wanted, setWanted] = useState<KbLanguage>(articleLanguage(locale));
  const language = shownLanguage(article, wanted);
  const shown = article.published[language] ?? article.drafts[language];
  const draft = article.drafts[language];
  const topics = useKbTopics();
  const types = useKbTypes();
  const body = useRef<HTMLDivElement>(null);
  const [settings, setSettings] = useState(false);
  const [previewing, setPreviewing] = useState(false);

  const viewers = useRecordChannel(
    'kb',
    article.id,
    (event) => {
      if (event.covered === true) {
        void reload(); // the rest of the article is covered below
        return;
      }
      const cached = queryClient.getQueryData<KbArticle>(queryKeys.knowledge.detail(article.id));
      if (event.version !== undefined && cached !== undefined && event.version < cached.version) {
        return;
      }
      void reload();
      refreshQueries(queryClient, queryKeys.knowledge.versions(article.id));
      refreshQueries(queryClient, queryKeys.knowledge.links(article.id));
      refreshQueries(queryClient, queryKeys.knowledge.history(article.id));
      // A vote anywhere refreshes the score here (REQ-KB-069 AC4), and the owner's feedback list
      // (`knowledge.vote.saved`, REQ-KB-070).
      refreshQueries(queryClient, queryKeys.knowledge.votes(article.id));
      refreshQueries(queryClient, queryKeys.knowledge.feedback(article.id));
    },
    {
      covers: [
        queryKeys.knowledge.versions(article.id),
        queryKeys.knowledge.links(article.id),
        queryKeys.knowledge.history(article.id),
        queryKeys.knowledge.votes(article.id),
        queryKeys.knowledge.feedback(article.id),
      ],
    },
  );

  // The path is part of the screen, so it reads in the screen's language (QA10-P4-35), as the
  // topic tree does, whatever language the article itself is shown in.
  const path = topicPath(topics.data ?? [], article.topic_id, articleLanguage(locale));
  const type = (types.data ?? []).find((row) => row.code === article.type_code);
  const contents = useMemo(() => headings(shown?.body_html ?? ''), [shown?.body_html]);
  // The shared formatter (QA 12-09 P6-06): the person's date and time format, never US order.
  const dt = useDateTime();
  const work = article.can_edit || article.can_approve || article.can_withdraw;
  const missing = LANGUAGES.filter(
    (value) => article.published[value] === undefined && article.drafts[value] === undefined,
  );
  // Preview as a reader (WP-060 S6): the previewers' rights, or the article's author or owner.
  // The server decides and audits; this only hides a button that would be refused.
  const { can } = useAccess();
  const mayPreview =
    can('knowledge.edit_any') ||
    can('knowledge.approve') ||
    can('knowledge.manage_settings') ||
    article.can_edit ||
    (me !== null && me === article.owner_id);

  const jump = (index: number) => {
    body.current?.querySelectorAll('h2, h3, h4')[index]?.scrollIntoView({ block: 'start' });
  };

  const dir = language === 'ar' ? 'rtl' : 'ltr';
  // The printed copy says which version it is and when (REQ-KB-068 AC2): a draft its last save.
  const printedAt = shown?.published_at ?? shown?.updated_at;
  // Template A (D-147): the header and actions in one card, the alerts, then the article and its
  // tabs on the start side and its properties in the panel on the end side.
  // Printing (WP-060 S8, REQ-KB-068): the browser's own print, which also saves as PDF. The
  // page's print rules (AppearanceProvider) keep only the article: its header, the version line
  // and the body; the panel, tabs, actions and votes are marked not for print.
  return (
    <div data-sx-print-article>
      <RecordPage
        testId="kb-article"
        header={
          <RecordHeader
            icon={<ReadOutlined />}
            kind="article"
            typeLabel={t('knowledge.article')}
            displayId={article.display_id}
            title={shown?.title ?? ''}
            testIds={{ title: 'kb-heading' }}
            renderTitle={(title) => (
              <span dir={dir} lang={language}>
                {title}
              </span>
            )}
            tags={
              <>
                {shown !== undefined && <VersionStatusTag status={shown.status} />}
                {draft !== undefined && article.published[language] !== undefined && (
                  <VersionStatusTag status={draft.status} />
                )}
                <ArticleFlags flags={article} />
              </>
            }
            meta={[
              <span key="path" data-testid="kb-path">
                {joinParts([t('knowledge.title'), ...path], ' › ')}
              </span>,
            ]}
            extra={
              <Flex gap={8} align="center" wrap data-sx-no-print>
                <PresenceAvatars viewers={viewers} selfUserId={me} />
                <Segmented<KbLanguage>
                  value={language}
                  onChange={setWanted}
                  options={LANGUAGES.map((value) => ({
                    value,
                    label: t(`knowledge.language.${value}`),
                    disabled: missing.includes(value),
                    // Greyed out says why (QA 12-09 P6-03).
                    title: missing.includes(value)
                      ? t('knowledge.language_missing', {
                          language: t(`knowledge.language.${value}`),
                        })
                      : undefined,
                  }))}
                  data-testid="kb-language"
                />
                {/* A language with no version yet: an editor starts it here, never by typing
                    an address (QA 12-09 P6-03; bilingual articles, D-121). */}
                {article.can_edit &&
                  missing.map((value) => (
                    <Button
                      key={value}
                      data-testid={`kb-add-${value}`}
                      onClick={() => {
                        void navigate(`/knowledge/articles/${article.id}/edit/${value}`);
                      }}
                    >
                      {t('knowledge.add_language', { language: t(`knowledge.language.${value}`) })}
                    </Button>
                  ))}
              </Flex>
            }
          />
        }
        actions={
          <Space wrap data-sx-no-print>
            {/* At most 4 actions beside More (QA 12-09 P6-08): up to 3 steps and Print; the
                article settings and the preview are in More with the rest. */}
            {work ? (
              <ArticleActions
                article={article}
                language={language}
                onEdit={() => {
                  void navigate(`/knowledge/articles/${article.id}/edit/${language}`);
                }}
                extras={[
                  ...(article.can_edit
                    ? [
                        {
                          key: 'settings',
                          label: t('knowledge.article_settings'),
                          onClick: () => {
                            setSettings(true);
                          },
                        },
                      ]
                    : []),
                  ...(mayPreview
                    ? [
                        {
                          key: 'preview',
                          label: t('knowledge.preview.open'),
                          onClick: () => {
                            setPreviewing(true);
                          },
                        },
                      ]
                    : []),
                ]}
              />
            ) : (
              mayPreview && <ArticlePreview articleId={article.id} language={language} />
            )}
            {work && mayPreview && (
              <ArticlePreview
                articleId={article.id}
                language={language}
                opened={previewing}
                onClose={() => {
                  setPreviewing(false);
                }}
              />
            )}
            {/* Every reader may print (WP-060 S8), so the bar always shows. */}
            <Button
              icon={<PrinterOutlined aria-hidden />}
              onClick={() => {
                window.print();
              }}
              data-testid="kb-print"
            >
              {t('knowledge.print_action')}
            </Button>
          </Space>
        }
        alerts={
          <>
            {language !== wanted && (
              <Alert
                data-sx-no-print
                type="info"
                showIcon
                message={t('knowledge.no_translation')}
                data-testid="kb-fallback"
              />
            )}
            {article.withdrawn && (
              <Alert
                type="warning"
                showIcon
                data-testid="kb-withdrawn"
                message={t('knowledge.withdrawn_notice')}
                description={
                  article.withdrawn_reason === null
                    ? undefined
                    : t('history.reason', { reason: article.withdrawn_reason })
                }
              />
            )}
            {draft !== undefined && draft.reject_reason !== null && draft.status === 'draft' && (
              <Alert
                type="warning"
                showIcon
                data-testid="kb-reject-reason"
                message={t('knowledge.sent_back')}
                description={t('history.reason', { reason: draft.reject_reason })}
              />
            )}
          </>
        }
        panel={
          <PropertiesPanel
            testId="kb-panel"
            sections={[
              {
                key: 'properties',
                title: t('layout.properties'),
                children: (
                  <PropertyList
                    items={[
                      {
                        key: 'owner',
                        label: t('knowledge.field.owner_id'),
                        content: article.owner_name ?? t('knowledge.someone'),
                        filled: true,
                      },
                      {
                        key: 'type',
                        label: t('knowledge.field.type_code'),
                        content: typeName(type, article.type_code, language, t),
                        filled: true,
                      },
                      {
                        key: 'review',
                        label: t('knowledge.field.review_on'),
                        content:
                          article.review_on === null
                            ? t('knowledge.never')
                            : dt.formatDay(article.review_on.slice(0, 10)),
                        filled: true,
                      },
                      {
                        key: 'expires',
                        label: t('knowledge.field.expires_on'),
                        content:
                          article.expires_on === null
                            ? t('knowledge.never')
                            : dt.formatDay(article.expires_on.slice(0, 10)),
                        filled: true,
                      },
                      {
                        key: 'audience',
                        label: t('knowledge.field.audience'),
                        content: (
                          <AudienceSummary audience={article.audience} testId="kb-audience" />
                        ),
                        filled: true,
                      },
                      {
                        key: 'translations',
                        label: t('knowledge.field.translations'),
                        // Never an empty value (QA10-P4-03): "Not set" until a language is out.
                        content: LANGUAGES.some(
                          (value) => article.published[value] !== undefined,
                        ) ? (
                          <Space size={4} wrap>
                            {LANGUAGES.filter(
                              (value) => article.published[value] !== undefined,
                            ).map((value) => (
                              <span key={value}>{t(`knowledge.language.${value}`)}</span>
                            ))}
                          </Space>
                        ) : (
                          t('reports.not_set')
                        ),
                        filled: true,
                      },
                    ]}
                  />
                ),
              },
            ]}
          />
        }
      >
        <Flex vertical gap={16} style={{ padding: '16px 8px' }}>
          {contents.length > 1 && (
            <nav aria-label={t('knowledge.contents')} data-testid="kb-toc" data-sx-no-print>
              <Typography.Text strong>{t('knowledge.contents')}</Typography.Text>
              <List
                size="small"
                dataSource={contents}
                renderItem={(item) => (
                  <List.Item style={{ paddingInlineStart: (item.level - 2) * 16 }}>
                    <Button
                      type="link"
                      size="small"
                      onClick={() => {
                        jump(item.index);
                      }}
                    >
                      {item.text}
                    </Button>
                  </List.Item>
                )}
              />
            </nav>
          )}
          {shown !== undefined && printedAt !== undefined && (
            <Typography.Text data-sx-print-only data-testid="kb-print-meta">
              {t(
                shown.published_at === null
                  ? 'knowledge.print_updated'
                  : 'knowledge.print_published',
                {
                  number: String(shown.number),
                  date: dt.formatDay(printedAt.slice(0, 10)), // the day alone, as printed before
                },
              )}
            </Typography.Text>
          )}
          <div ref={body} dir={dir} lang={language}>
            <RichTextView html={shown?.body_html ?? null} testId="kb-body" />
          </div>
          {shown?.status === 'published' && (
            <div data-sx-no-print>
              <HelpfulPrompt article={article} version={shown} />
            </div>
          )}
          <Tabs
            data-testid="kb-tabs"
            data-sx-no-print
            items={[
              {
                key: 'versions',
                label: t('knowledge.tab.versions'),
                children: <Versions id={article.id} />,
              },
              {
                key: 'history',
                label: t('knowledge.tab.history'),
                children: work ? (
                  <History id={article.id} />
                ) : (
                  <EmptyText>{t('knowledge.history_for_editors')}</EmptyText>
                ),
              },
              {
                key: 'links',
                label: t('knowledge.tab.links'),
                children: <ArticleLinks article={article} />,
              },
              {
                key: 'comments',
                label: t('knowledge.tab.comments'),
                children: <EmptyText>{t('knowledge.comments_later')}</EmptyText>,
              },
              {
                key: 'feedback',
                label: t('knowledge.tab.feedback'),
                children: <FeedbackPanel article={article} />,
              },
            ]}
          />
        </Flex>
      </RecordPage>
      {settings && (
        <ArticleSettings
          article={article}
          language={language}
          onClose={() => {
            setSettings(false);
          }}
        />
      )}
    </div>
  );
}

function Versions({ id }: { id: string }) {
  const t = useLabel();
  const versions = useKbVersions(id);
  const dt = useDateTime();
  return (
    <List
      size="small"
      data-testid="kb-versions"
      dataSource={versions.data ?? []}
      locale={{ emptyText: <EmptyText>{t('knowledge.no_versions')}</EmptyText> }}
      renderItem={(version) => (
        <List.Item>
          <Space wrap>
            <span>{t('knowledge.version_number', { number: String(version.number) })}</span>
            <span>{t(`knowledge.language.${version.language}`)}</span>
            <VersionStatusTag status={version.status} />
            {version.published_at !== null && (
              <Typography.Text type="secondary">{dt.format(version.published_at)}</Typography.Text>
            )}
            {version.change_note !== null && (
              <Typography.Text type="secondary" dir="auto">
                {version.change_note}
              </Typography.Text>
            )}
          </Space>
        </List.Item>
      )}
    />
  );
}

function History({ id }: { id: string }) {
  const t = useLabel();
  const history = useKbHistory(id);
  const dt = useDateTime();
  const listFormat = useListFormat();
  const list = (items: string[]) => listFormat(items, 'conjunction');
  const links = useKbArticleLinks(id);
  const shown = new Map((links.data?.items ?? []).map((item) => [item.record_id, item.display_id]));
  // A record still linked and visible to you by its ID (INC-89); otherwise only its kind.
  const recordName = (recordType: string, recordId: string) =>
    shown.get(recordId) ?? t(`work_item_type.${recordType}`);
  const entries = history.data?.pages.flatMap((page) => page.items) ?? [];
  if (entries.length === 0) return <EmptyText>{t('knowledge.no_history')}</EmptyText>;
  return (
    <Space direction="vertical" style={{ width: '100%' }}>
      <Timeline
        data-testid="kb-history"
        items={entries.map((entry, index) => ({
          key: String(index),
          children: (
            <Space direction="vertical" size={0}>
              <Typography.Text strong>{t(`change_kind.${entry.kind}`)}</Typography.Text>
              <Typography.Text>
                {t('knowledge.history.by', {
                  name: entry.actor_name ?? t(`change_source.${entry.source}`),
                  when: dt.format(entry.occurred_at),
                })}
              </Typography.Text>
              {entry.changes.map((change) => {
                const text = historyLine(entry.kind, change, t, dt.formatDay, list, recordName);
                return (
                  text !== null && (
                    <Typography.Text key={change.field} type="secondary" dir="auto">
                      {text}
                    </Typography.Text>
                  )
                );
              })}
              {entry.reason !== null && (
                <Typography.Text type="secondary" dir="auto">
                  {t('history.reason', { reason: entry.reason })}
                </Typography.Text>
              )}
            </Space>
          ),
        }))}
      />
      {history.hasNextPage && (
        <Button onClick={() => void history.fetchNextPage()}>{t('knowledge.show_more')}</Button>
      )}
    </Space>
  );
}
