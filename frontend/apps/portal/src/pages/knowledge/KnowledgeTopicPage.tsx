import { FolderOpenOutlined } from '@ant-design/icons';
import { Breadcrumb, Flex, Skeleton, Typography } from 'antd';
import { Link, useParams } from 'react-router';

import { usePortalKbTopicArticles, usePortalKbTopics } from '@supportx/api-client';
import { EmptyState, useAppearance, useLabel } from '@supportx/ui';

import { NotFoundPage } from '../NotFoundPage';
import { readingLanguage, topicName, useKnowledgeLists } from './model';
import { ArticleList, KnowledgeUnavailable } from './shared';

/**
 * One topic's articles for a requester (WP-060 S2, REQ-KB-081): the published articles in it that
 * this reader may read, newest first. A topic with nothing to read is not offered (AC1), so an
 * address to one shows the portal's not-found page. Live like the area.
 */
export function KnowledgeTopicPage() {
  const t = useLabel();
  const { id = '' } = useParams();
  const { locale } = useAppearance();
  const language = readingLanguage(locale);
  const topics = usePortalKbTopics();
  const articles = usePortalKbTopicArticles(id, language);
  useKnowledgeLists();

  if (topics.error !== null) return <KnowledgeUnavailable error={topics.error} />;
  if (topics.data === undefined) return <Skeleton active />;
  const topic = topics.data.find((row) => row.id === id);
  if (topic === undefined) return <NotFoundPage />;
  const name = topicName(topic.names, language);
  return (
    <Flex vertical gap={16} data-testid="portal-kb-topic">
      <Breadcrumb
        items={[
          { title: <Link to="/knowledge">{t('nav.knowledge')}</Link> },
          { title: <bdi dir="auto">{name}</bdi> },
        ]}
      />
      <Flex vertical gap={4}>
        <Typography.Title level={1} style={{ margin: 0 }}>
          <bdi dir="auto">{name}</bdi>
        </Typography.Title>
        <Typography.Text type="secondary">
          {t('knowledge.portal.articles', { count: topic.articles })}
        </Typography.Text>
      </Flex>
      <ArticleList
        rows={articles.data}
        loading={articles.isLoading}
        empty={
          <EmptyState
            icon={<FolderOpenOutlined />}
            title={t('knowledge.portal.topic_empty')}
            testId="portal-kb-topic-empty"
          />
        }
        testId="portal-kb-topic-articles"
      />
    </Flex>
  );
}
