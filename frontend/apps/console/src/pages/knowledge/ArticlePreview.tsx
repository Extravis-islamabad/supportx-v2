import { Alert, Button, Flex, Form, Skeleton, Typography } from 'antd';
import { useState } from 'react';

import {
  ApiError,
  useKbPreview,
  useStructure,
  useUnits,
  type KbLanguage,
  type KbPreviewAudience,
} from '@supportx/api-client';
import { useJoinParts } from '@supportx/labels';
import { Drawer, RichTextView, useLabel } from '@supportx/ui';

import { DepartmentPicker, GroupPicker, SitePicker } from '../incidents/pickers';

const NOBODY: KbPreviewAudience = { site: null, group: null, department: null };

/**
 * "Preview as…" (WP-060 S6, REQ-KB-047): pick a site, group and department and read the article
 * as requesters there would, read-only. The server decides who may and audits every preview;
 * nobody is signed in as anyone. A snapshot: no live updates, "Show" takes a new one.
 */
export function ArticlePreview({
  articleId,
  language,
  opened,
  onClose,
}: {
  articleId: string;
  language: KbLanguage;
  /** Opened from elsewhere (the header's More menu, QA 12-09 P6-08): no button of its own. */
  opened?: boolean;
  onClose?: () => void;
}) {
  const t = useLabel();
  const [own, setOwn] = useState(false);
  const controlled = opened !== undefined;
  const open = controlled ? opened : own;
  return (
    <>
      {!controlled && (
        <Button
          onClick={() => {
            setOwn(true);
          }}
          data-testid="kb-preview"
        >
          {t('knowledge.preview.open')}
        </Button>
      )}
      {open && (
        <PreviewDrawer
          articleId={articleId}
          language={language}
          onClose={() => {
            setOwn(false);
            onClose?.();
          }}
        />
      )}
    </>
  );
}

export function PreviewDrawer({
  articleId,
  language,
  onClose,
}: {
  articleId: string;
  language: KbLanguage;
  onClose: () => void;
}) {
  const t = useLabel();
  const [chosen, setChosen] = useState<KbPreviewAudience>(NOBODY);
  const [shown, setShown] = useState<KbPreviewAudience | null>(null);
  return (
    <Drawer
      open
      onClose={onClose}
      title={t('knowledge.preview.title')}
      width={640}
      data-testid="kb-preview-drawer"
    >
      <Flex vertical gap={16}>
        <Typography.Text type="secondary">{t('knowledge.preview.intro')}</Typography.Text>
        <Form layout="vertical" component="div">
          <Form.Item label={t('knowledge.preview.site')} htmlFor="kb-preview-site">
            <SitePicker
              id="kb-preview-site"
              value={chosen.site}
              onChange={(site) => {
                setChosen({ ...chosen, site });
              }}
              placeholder={t('knowledge.preview.any_site')}
              testId="kb-preview-site"
              ariaLabel={t('knowledge.preview.site')}
            />
          </Form.Item>
          <Form.Item label={t('knowledge.preview.group')} htmlFor="kb-preview-group">
            <GroupPicker
              id="kb-preview-group"
              value={chosen.group}
              onChange={(group) => {
                setChosen({ ...chosen, group });
              }}
              testId="kb-preview-group"
              ariaLabel={t('knowledge.preview.group')}
            />
          </Form.Item>
          <Form.Item label={t('knowledge.preview.department')} htmlFor="kb-preview-department">
            <DepartmentPicker
              id="kb-preview-department"
              value={chosen.department}
              onChange={(department) => {
                setChosen({ ...chosen, department });
              }}
              testId="kb-preview-department"
              ariaLabel={t('knowledge.preview.department')}
            />
          </Form.Item>
          <Button
            type="primary"
            onClick={() => {
              setShown(chosen);
            }}
            data-testid="kb-preview-show"
          >
            {t('knowledge.preview.show')}
          </Button>
        </Form>
        {shown !== null && (
          <PreviewResult articleId={articleId} language={language} audience={shown} />
        )}
      </Flex>
    </Drawer>
  );
}

/** "Requesters at Riyadh / Network / Finance" in words, from the picked units' names. */
function useAudienceWords(audience: KbPreviewAudience): string {
  const t = useLabel();
  const joinParts = useJoinParts();
  const sites = useUnits('sites');
  const groups = useUnits('groups');
  const departments = useStructure('departments');
  const name = (rows: { id: string; name: string }[] | undefined, id: string | null) =>
    id === null ? null : (rows?.find((row) => row.id === id)?.name ?? null);
  const parts = [
    name(sites.data, audience.site),
    name(groups.data, audience.group),
    name(departments.data, audience.department),
  ].filter((part): part is string => part !== null);
  if (parts.length === 0) return t('knowledge.preview.everyone');
  return t('knowledge.preview.requesters_at', { where: joinParts(parts, ' / ') });
}

export function PreviewResult({
  articleId,
  language,
  audience,
}: {
  articleId: string;
  language: KbLanguage;
  audience: KbPreviewAudience;
}) {
  const t = useLabel();
  const preview = useKbPreview(articleId, audience);
  const who = useAudienceWords(audience);
  const banner = (
    <Alert
      type="info"
      showIcon
      message={t('knowledge.preview.banner', { audience: who })}
      data-testid="kb-preview-banner"
    />
  );
  if (preview.isPending) return <Skeleton active />;
  if (preview.error !== null) {
    const code = preview.error instanceof ApiError ? preview.error.code : null;
    let message = 'knowledge.preview.failed';
    if (code === 'kb_article_not_found') message = 'knowledge.preview.hidden';
    else if (code === 'kb_requesters_off') message = 'knowledge.preview.requesters_off';
    else if (code === 'permission_denied') message = 'knowledge.preview.not_allowed';
    return (
      <Flex vertical gap={12}>
        {banner}
        <Alert type="warning" showIcon message={t(message)} data-testid="kb-preview-hidden" />
      </Flex>
    );
  }
  const article = preview.data;
  const version =
    article.published[language] ??
    article.published[article.default_language] ??
    Object.values(article.published)[0];
  const dir = version?.language === 'ar' ? 'rtl' : 'ltr';
  return (
    <Flex vertical gap={12} data-testid="kb-preview-article">
      {banner}
      {version !== undefined && (
        <div dir={dir} lang={version.language}>
          <Typography.Title level={4} data-testid="kb-preview-title">
            {version.title}
          </Typography.Title>
          <RichTextView html={version.body_html} testId="kb-preview-body" />
        </div>
      )}
    </Flex>
  );
}
