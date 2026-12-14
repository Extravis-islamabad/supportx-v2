import { App, Empty, Flex, List, Select, Space, Tag, Typography } from 'antd';
import { useEffect, useState } from 'react';

import {
  useCatalogItemVersions,
  useCompareCatalogItemVersions,
  useRestoreCatalogItemVersion,
  type CatalogItem,
} from '@supportx/api-client';
import { useListFormat } from '@supportx/labels';
import {
  reportError,
  textIn,
  useAppearance,
  useDateTime,
  useLabel,
  WriteButton,
} from '@supportx/ui';

type Diff = NonNullable<ReturnType<typeof useCompareCatalogItemVersions>['data']>;
type Part = Diff['questions'][number];

/**
 * An item's published versions (WP-047b S4a; REQ-CAT-025): the list, newest first, which one is
 * live, a comparison of two (AC2), and restoring one as unpublished changes (AC3: nothing is
 * live until it is published). Live: a publish elsewhere refreshes the list (catalogue events).
 */
export function ItemVersions({
  item,
  dirty,
  onRestored,
}: {
  item: CatalogItem;
  /** The form holds unsaved edits: restoring would replace them, so it waits (lane C, #949). */
  dirty: boolean;
  onRestored: (restored: CatalogItem) => void;
}) {
  const t = useLabel();
  const dates = useDateTime();
  const { modal, message } = App.useApp();
  const versions = useCatalogItemVersions(item.id);
  const restore = useRestoreCatalogItemVersion();
  const rows = versions.data ?? [];
  const live = rows.find((v) => v.live)?.number ?? null;
  const [from, setFrom] = useState<number | null>(null);
  const [to, setTo] = useState<number | null>(live);
  const compared = useCompareCatalogItemVersions(item.id, from, to ?? live);
  // The row being restored (only its button spins).
  const [restoring, setRestoring] = useState<number | null>(null);
  useEffect(() => {
    if (versions.error) reportError(versions.error);
  }, [versions.error]);

  const run = (number: number) => {
    setRestoring(number);
    restore.mutate(
      { id: item.id, version: item.version, number },
      {
        onSuccess: (restored) => {
          void message.success(t('catalog_versions.restored', { number }));
          onRestored(restored);
        },
        onError: reportError,
        onSettled: () => {
          setRestoring(null);
        },
      },
    );
  };
  const ask = (number: number) => {
    if (!item.unpublished) {
      run(number);
      return;
    }
    // Restoring replaces the unpublished changes: said before it happens.
    modal.confirm({
      title: t('catalog_versions.restore_over_title', { number }),
      content: t('catalog_versions.restore_over_body'),
      okText: t('catalog_versions.restore'),
      onOk: () => {
        run(number);
      },
    });
  };
  const options = rows.map((v) => ({
    value: v.number,
    label: t('catalog_versions.version', { number: v.number }),
  }));
  return (
    <Flex vertical gap={16} data-testid="cat-versions">
      <List
        size="small"
        loading={versions.isPending}
        dataSource={rows}
        locale={{ emptyText: t('catalog_versions.none') }}
        renderItem={(v) => (
          <List.Item
            data-testid={`cat-version-${String(v.number)}`}
            actions={
              v.live
                ? []
                : [
                    <WriteButton
                      key="restore"
                      size="small"
                      loading={restoring === v.number}
                      disabled={dirty || (restoring !== null && restoring !== v.number)}
                      whyDisabled={dirty ? t('catalog_versions.save_first') : undefined}
                      onClick={() => {
                        ask(v.number);
                      }}
                      data-testid={`cat-version-restore-${String(v.number)}`}
                    >
                      {t('catalog_versions.restore')}
                    </WriteButton>,
                  ]
            }
          >
            <Space>
              <Typography.Text strong>
                {t('catalog_versions.version', { number: v.number })}
              </Typography.Text>
              {v.live && <Tag color="green">{t('catalog_versions.live')}</Tag>}
              <Typography.Text type="secondary">{dates.format(v.published_at)}</Typography.Text>
            </Space>
          </List.Item>
        )}
      />
      {rows.length > 1 && (
        <Flex vertical gap={8}>
          <Typography.Text strong>{t('catalog_versions.compare')}</Typography.Text>
          <Space wrap>
            <Select
              style={{ minWidth: 140 }}
              aria-label={t('catalog_versions.compare_from')}
              placeholder={t('catalog_versions.compare_from')}
              value={from ?? undefined}
              onChange={(value: number) => {
                setFrom(value);
              }}
              options={options}
              data-testid="cat-versions-from"
            />
            <Select
              style={{ minWidth: 140 }}
              aria-label={t('catalog_versions.compare_to')}
              value={to ?? live ?? undefined}
              onChange={(value: number) => {
                setTo(value);
              }}
              options={options}
              data-testid="cat-versions-to"
            />
          </Space>
          {compared.data !== undefined && <DiffView diff={compared.data} item={item} />}
        </Flex>
      )}
    </Flex>
  );
}

function DiffView({ diff, item }: { diff: Diff; item: CatalogItem }) {
  const t = useLabel();
  const { locale } = useAppearance();
  const list = useListFormat();
  // A part by its name, never its key (rule 5d): from the item as edited now; one that is not
  // there any more is said generically.
  const nameOf = (section: 'questions' | 'tasks', key: string): string => {
    if (section === 'questions') {
      const q = item.questions.find((x) => x.key === key);
      const name = q === undefined ? '' : textIn(q.label, locale);
      return name !== '' ? name : t('catalog_versions.question_gone');
    }
    const step = (item.plan as { key?: string; title?: Record<string, string> }[]).find(
      (x) => x.key === key,
    );
    const name = step?.title === undefined ? '' : textIn(step.title, locale);
    return name !== '' ? name : t('catalog_versions.task_gone');
  };
  const sections = [
    ['questions', diff.questions],
    ['stages', diff.stages],
    ['tasks', diff.tasks],
  ] as const;
  const same = sections.every(([, parts]) => parts.length === 0) && diff.fields.length === 0;
  if (same) {
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('catalog_versions.same')} />;
  }
  return (
    <Flex vertical gap={8} data-testid="cat-versions-diff">
      {sections.map(([name, parts]) =>
        parts.length === 0 ? null : (
          <div key={name}>
            <Typography.Text type="secondary">{t(`catalog_versions.part.${name}`)}</Typography.Text>
            <List
              size="small"
              dataSource={[...parts] as Part[]}
              renderItem={(p) => (
                <List.Item>
                  <Space wrap>
                    <Tag>{t(`catalog_version_diff.${p.kind}`)}</Tag>
                    <bdi dir="auto">
                      {name === 'stages'
                        ? t('catalog_versions.stage', { number: p.key })
                        : p.names
                          ? textIn(p.names, locale) || nameOf(name, p.key)
                          : nameOf(name, p.key)}
                    </bdi>
                  </Space>
                </List.Item>
              )}
            />
          </div>
        ),
      )}
      {diff.fields.length > 0 && (
        // Named, never as their codes (rule 5d; lane C's #949 note).
        <Typography.Text type="secondary" data-testid="cat-versions-fields">
          {t('catalog_versions.other_fields_named', {
            fields: list(diff.fields.map((f) => t(`catalog_admin.field.${f}`))),
          })}
        </Typography.Text>
      )}
    </Flex>
  );
}
