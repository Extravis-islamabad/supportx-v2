import { BookOutlined, FolderOutlined, SearchOutlined } from '@ant-design/icons';
import { Button, Card, Flex, Input, Skeleton, Typography } from 'antd';
import { useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router';

import {
  usePortalArticleSearch,
  usePortalKbHome,
  usePortalKbTopics,
  type KbPortalArticleRow,
} from '@supportx/api-client';
import { EmptyState, useAppearance, useLabel } from '@supportx/ui';

import { useDebounced } from '../../useDebounced';
import { isKnowledgeOff, readingLanguage, topicName, useKnowledgeLists } from './model';
import { ArticleList, KnowledgeUnavailable } from './shared';
import { useRememberSearch } from './visit';

/** One titled list of the area (featured, recent, popular); hidden while it has nothing. */
function Section({
  id,
  title,
  rows,
}: {
  id: string;
  title: string;
  rows: KbPortalArticleRow[] | undefined;
}) {
  const t = useLabel();
  if (rows === undefined || rows.length === 0) return null;
  return (
    <section aria-labelledby={`portal-kb-${id}-title`}>
      <Typography.Title level={2} id={`portal-kb-${id}-title`} style={{ fontSize: 18 }}>
        {title}
      </Typography.Title>
      <ArticleList
        rows={rows}
        loading={false}
        empty={t('knowledge.portal.empty')}
        testId={`portal-kb-${id}`}
      />
    </section>
  );
}

/**
 * The portal's knowledge area (WP-060 S2, REQ-KB-081, 082): search, the topics the requester has
 * something to read in (AC1), and the featured, recently updated and popular articles. Every list
 * is the server's answer for this reader; it refetches live on "knowledge changed" (AC3).
 */
export function KnowledgeHomePage() {
  const t = useLabel();
  const navigate = useNavigate();
  const { locale } = useAppearance();
  const language = readingLanguage(locale);
  const [params, setParams] = useSearchParams();
  const [text, setText] = useState(params.get('q') ?? '');
  const q = useDebounced(text.trim());
  const topics = usePortalKbTopics();
  const home = usePortalKbHome(language);
  const found = usePortalArticleSearch(q, locale);
  useRememberSearch(q); // for "Still need help?" (REQ-KB-083)
  useKnowledgeLists();

  const failed = topics.error ?? home.error;
  if (failed !== null && (isKnowledgeOff(failed) || topics.data === undefined)) {
    return <KnowledgeUnavailable error={failed} />;
  }
  const lists = home.data;
  const nothing =
    topics.isSuccess &&
    topics.data.length === 0 &&
    lists !== undefined &&
    lists.featured.length + lists.recent.length + lists.popular.length === 0;

  return (
    <Flex vertical gap={24} data-testid="portal-kb-home">
      <Flex vertical gap={4}>
        <Typography.Title level={1} style={{ margin: 0 }}>
          {t('nav.knowledge')}
        </Typography.Title>
        <Typography.Text type="secondary">{t('knowledge.portal.intro')}</Typography.Text>
      </Flex>
      <Input.Search
        size="large"
        allowClear
        placeholder={t('knowledge.portal.search_placeholder')}
        aria-label={t('knowledge.portal.search_label')}
        value={text}
        onChange={(event) => {
          setText(event.target.value);
        }}
        onSearch={(value) => {
          setParams(value.trim() === '' ? {} : { q: value.trim() }, { replace: true });
        }}
        data-testid="portal-kb-search"
      />
      {q !== '' ? (
        <section aria-labelledby="portal-kb-results-title">
          <Typography.Title level={2} id="portal-kb-results-title" style={{ fontSize: 18 }}>
            {t('knowledge.portal.results')}
          </Typography.Title>
          <ArticleList
            rows={found.data}
            loading={found.isLoading}
            empty={
              <EmptyState
                icon={<SearchOutlined />}
                title={t('knowledge.portal.no_results')}
                hint={t('knowledge.portal.no_results_hint')}
                action={
                  <Button
                    onClick={() => void navigate('/requests/new')}
                    data-testid="portal-kb-ask"
                  >
                    {t('portal.report.open')}
                  </Button>
                }
                testId="portal-kb-no-results"
              />
            }
            testId="portal-kb-results"
          />
        </section>
      ) : topics.isLoading || home.isLoading ? (
        <Skeleton active />
      ) : nothing ? (
        <EmptyState
          icon={<BookOutlined />}
          title={t('knowledge.portal.empty')}
          hint={t('knowledge.portal.empty_hint')}
          testId="portal-kb-empty"
        />
      ) : (
        <>
          <Section id="featured" title={t('knowledge.portal.featured')} rows={lists?.featured} />
          {(topics.data ?? []).length > 0 && (
            <section aria-labelledby="portal-kb-topics-title">
              <Typography.Title level={2} id="portal-kb-topics-title" style={{ fontSize: 18 }}>
                {t('knowledge.portal.topics')}
              </Typography.Title>
              <div
                data-testid="portal-kb-topics"
                style={{
                  display: 'grid',
                  gap: 12,
                  gridTemplateColumns: 'repeat(auto-fill, minmax(220px, 1fr))',
                }}
              >
                {(topics.data ?? []).map((topic) => (
                  <Link
                    key={topic.id}
                    to={`/knowledge/topics/${topic.id}`}
                    data-testid={`portal-kb-topic-${topic.id}`}
                  >
                    <Card size="small" hoverable style={{ height: '100%' }}>
                      <Flex gap={12} align="center">
                        <FolderOutlined aria-hidden style={{ fontSize: 20 }} />
                        <Flex vertical style={{ minWidth: 0 }}>
                          <Typography.Text strong ellipsis>
                            <bdi dir="auto">{topicName(topic.names, language)}</bdi>
                          </Typography.Text>
                          <Typography.Text type="secondary">
                            {t('knowledge.portal.articles', { count: topic.articles })}
                          </Typography.Text>
                        </Flex>
                      </Flex>
                    </Card>
                  </Link>
                ))}
              </div>
            </section>
          )}
          <Section id="recent" title={t('knowledge.portal.recent')} rows={lists?.recent} />
          <Section id="popular" title={t('knowledge.portal.popular')} rows={lists?.popular} />
        </>
      )}
    </Flex>
  );
}
