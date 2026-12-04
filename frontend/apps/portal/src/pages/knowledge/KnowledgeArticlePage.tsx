import { PrinterOutlined } from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import { Breadcrumb, Button, Flex, Segmented, Skeleton, Typography } from 'antd';
import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router';

import {
  ApiError,
  queryKeys,
  usePortalKbArticle,
  usePortalKbTopics,
  useRecordFiles,
  type KbPortalArticle,
  type KbLanguage,
} from '@supportx/api-client';
import { refreshQueries, useRecordEvents } from '@supportx/realtime';
import {
  Attachments,
  RichTextView,
  useAppearance,
  useDateTime,
  useLabel,
  useLicence,
} from '@supportx/ui';

import { NotFoundPage } from '../NotFoundPage';
import { HelpfulVote } from './HelpfulVote';
import { readingLanguage, topicName } from './model';
import { KnowledgeUnavailable } from './shared';
import { rememberRead } from './visit';
import { usePreviewMode } from '../../preview/previewMode';

const LANGUAGES: readonly KbLanguage[] = ['en', 'ar'];
const FILES_OF = 'kb_article';
const SUBJECT_MAX = 250; // the report form's subject limit

/**
 * The version to show: the reading language's, else the article's own default, else any. The
 * API returns every published version this reader may read; the screen picks (D-108).
 */
function shownLanguage(article: KbPortalArticle, wanted: KbLanguage): KbLanguage | null {
  const has = (language: string) => article.published[language] !== undefined;
  if (has(wanted)) return wanted;
  if (has(article.default_language)) return article.default_language as KbLanguage;
  return LANGUAGES.find(has) ?? null;
}

/**
 * One article for a requester (WP-060 S2, REQ-KB-081): its published text in the reader's
 * language, its files, when it was last updated, and "did this help". Live on the article's own
 * channel (`kb`, joined only by those who may read it): an update shows at once, and a withdrawn
 * or no-longer-shared article turns into the portal's not-found page with no refresh.
 */
export function KnowledgeArticlePage() {
  const { id = '' } = useParams();
  const queryClient = useQueryClient();
  const article = usePortalKbArticle(id);
  const readable = article.error === null && article.data !== undefined;
  const files = useRecordFiles(FILES_OF, readable ? id : undefined);
  const covers = [queryKeys.knowledge.detail(id), queryKeys.files.record(FILES_OF, id)];
  // Read on this visit (REQ-KB-083): linked to the issue if the requester reports one next.
  useEffect(() => {
    if (readable) rememberRead(id);
  }, [readable, id]);
  useRecordEvents(
    'kb',
    id,
    (message) => {
      if (message.covered === true) return; // the hook refetched both
      for (const key of covers) refreshQueries(queryClient, key);
    },
    { covers },
  );

  // A failed refetch keeps the old data: the error decides first, so a withdrawn article goes.
  if (article.error !== null) {
    return article.error instanceof ApiError &&
      article.error.status === 404 &&
      article.error.code !== 'kb_requesters_off' ? (
      <NotFoundPage />
    ) : (
      <KnowledgeUnavailable error={article.error} />
    );
  }
  if (article.data === undefined) return <Skeleton active />;
  return (
    <ArticleView
      article={article.data}
      files={(files.data ?? []).filter((f) => f.owner_type === FILES_OF && !f.inline)}
    />
  );
}

function ArticleView({
  article,
  files,
}: {
  article: KbPortalArticle;
  files: NonNullable<ReturnType<typeof useRecordFiles>['data']>;
}) {
  const t = useLabel();
  const preview = usePreviewMode(); // PRT-032: files stay closed in a preview
  const { locale } = useAppearance();
  const { format } = useDateTime();
  const [wanted, setWanted] = useState<KbLanguage>(readingLanguage(locale));
  const topics = usePortalKbTopics();
  const language = shownLanguage(article, wanted);
  const shown = language === null ? undefined : article.published[language];
  if (language === null || shown === undefined) return <NotFoundPage />;
  const topic = (topics.data ?? []).find((row) => row.id === article.topic_id);
  const offered = LANGUAGES.filter((code) => article.published[code] !== undefined);
  const updated = shown.published_at ?? shown.updated_at;
  const dir = language === 'ar' ? 'rtl' : 'ltr';

  // Printing (WP-060 S8, REQ-KB-068): the browser's own print, which also saves as PDF. The
  // page's print rules (AppearanceProvider) keep only this article: the shell and everything
  // marked not for print are left out, and the copy says which version it is and when (AC2).
  return (
    <Flex vertical gap={16} data-testid="portal-kb-article" data-sx-print-article>
      <div data-sx-no-print>
        <Breadcrumb
          items={[
            { title: <Link to="/knowledge">{t('nav.knowledge')}</Link> },
            ...(topic === undefined
              ? []
              : [
                  {
                    title: (
                      <Link to={`/knowledge/topics/${topic.id}`}>
                        <bdi dir="auto">{topicName(topic.names, readingLanguage(locale))}</bdi>
                      </Link>
                    ),
                  },
                ]),
          ]}
        />
      </div>
      <Flex vertical gap={4}>
        <Typography.Title level={1} style={{ margin: 0 }} data-testid="portal-kb-title">
          <span dir={dir} lang={language}>
            {shown.title}
          </span>
        </Typography.Title>
        <Flex gap={12} align="center" wrap>
          <Typography.Text type="secondary">
            <span dir="ltr">{article.display_id}</span>
            <span data-sx-no-print>
              {' · '}
              {t('knowledge.portal.updated')}{' '}
              <time dateTime={updated} data-testid="portal-kb-updated">
                {format(updated)}
              </time>
            </span>
            <span data-sx-print-only data-testid="portal-kb-print-meta">
              {' · '}
              {t(
                shown.published_at === null
                  ? 'knowledge.print_updated'
                  : 'knowledge.print_published',
                { number: String(shown.number), date: format(updated) },
              )}
            </span>
          </Typography.Text>
          <Button
            icon={<PrinterOutlined aria-hidden />}
            onClick={() => {
              window.print();
            }}
            data-sx-no-print
            data-testid="portal-kb-print"
          >
            {t('knowledge.print_action')}
          </Button>
          {offered.length > 1 && (
            <Segmented<KbLanguage>
              aria-label={t('knowledge.portal.read_in')}
              value={language}
              onChange={setWanted}
              options={offered.map((code) => ({
                value: code,
                label: t(`knowledge.language.${code}`),
              }))}
              data-testid="portal-kb-language"
              data-sx-no-print
            />
          )}
        </Flex>
      </Flex>
      <div dir={dir} lang={language}>
        <RichTextView html={shown.body_html} testId="portal-kb-body" />
      </div>
      {files.length > 0 && (
        <section aria-labelledby="portal-kb-files">
          <Typography.Title level={2} id="portal-kb-files" style={{ fontSize: 18 }}>
            {t('files.title')}
          </Typography.Title>
          <Attachments
            files={files}
            lockedReason={preview === null ? undefined : t('portal.preview.not_available')}
            testId="portal-kb-attachments"
          />
        </section>
      )}
      <div data-sx-no-print>
        <Flex vertical gap={16}>
          <HelpfulVote article={article} version={shown} />
          <StillNeedHelp articleId={article.id} title={shown.title} />
          <Link to="/knowledge">{t('knowledge.back')}</Link>
        </Flex>
      </div>
    </Flex>
  );
}

/**
 * "Still need help?" (REQ-KB-083): opens the portal's report form with the article's title as
 * the subject; the form fills the description with the last search, and once the issue is
 * raised links the articles read on this visit. Only where incidents are licensed.
 */
function StillNeedHelp({ articleId, title }: { articleId: string; title: string }) {
  const t = useLabel();
  const licence = useLicence();
  if (!licence.has('incident')) return null;
  const to = `/requests/new?${new URLSearchParams({ subject: title.slice(0, SUBJECT_MAX), from_article: articleId }).toString()}`;
  return (
    <section aria-labelledby="portal-kb-still-need-help" data-testid="portal-kb-still-need-help">
      <Typography.Title level={2} id="portal-kb-still-need-help" style={{ fontSize: 18 }}>
        {t('knowledge.portal.still_need_help')}
      </Typography.Title>
      <Flex vertical gap={8} align="start">
        <Typography.Text>{t('knowledge.portal.still_need_help_body')}</Typography.Text>
        <Link to={to} data-testid="portal-kb-report">
          {t('knowledge.portal.still_need_help_action')}
        </Link>
      </Flex>
    </section>
  );
}
