import { Alert, Button, Flex, Select, Table, Tag, Typography } from 'antd';

import type { AssetImportMapping, AssetImportPreview } from '@supportx/api-client';
import { useAppearance, useLabel, WriteButton } from '@supportx/ui';

import { localized } from '../customFields/values';
import { chooseField, columnText, missingRequired } from './batch';

// The import wizard's "match columns" step (REQ-AST-053 field mapping): each heading of the
// person's file, a few of its values, and the SupportX field it fills (prefilled from the
// suggestion; "Don't import" skips it). Required fields with no column block the check. The
// server checks the mapping again before reading any row.

const CUSTOM = 'custom.';

interface Row {
  index: number;
  heading: string; // the file's own, '' when blank
  samples: string[];
}

export function ImportMatchStep({
  preview,
  mapping,
  onChange,
  onBack,
  onCheck,
  checking,
}: {
  preview: AssetImportPreview;
  mapping: AssetImportMapping;
  onChange: (mapping: AssetImportMapping) => void;
  onBack: () => void;
  onCheck: () => void;
  checking: boolean;
}) {
  const t = useLabel();
  const { locale } = useAppearance();
  const required = new Set(preview.required);
  const customName = (key: string) =>
    localized(preview.custom_fields.find((f) => f.key === key)?.labels, locale);
  const fieldName = (field: string) =>
    field.startsWith(CUSTOM) ? customName(field.slice(CUSTOM.length)) : columnText(t, field);
  const option = (field: string) => ({
    value: field,
    title: fieldName(field),
    label: required.has(field) ? (
      <Flex gap={8} align="center" wrap>
        <span>{fieldName(field)}</span>
        <Tag bordered={false}>{t('assets.import.required')}</Tag>
      </Flex>
    ) : (
      <bdi dir="auto">{fieldName(field)}</bdi>
    ),
  });
  const options = [
    { value: '', title: t('assets.import.dont_import'), label: t('assets.import.dont_import') },
    { label: t('assets.import.fields'), options: preview.fields.map(option) },
    ...(preview.custom_fields.length === 0
      ? []
      : [
          {
            label: t('assets.import.custom_fields'),
            options: preview.custom_fields.map((f) => option(`${CUSTOM}${f.key}`)),
          },
        ]),
  ];
  const missing = missingRequired(preview, mapping);
  const rows: Row[] = preview.headings.map((heading, index) => ({
    index,
    heading,
    samples: preview.samples[index] ?? [],
  }));
  // A blank heading is named by its position, in the UI's language.
  const columnName = (row: Row) =>
    row.heading === '' ? t('assets.import.column_n', { n: row.index + 1 }) : row.heading;
  return (
    <Flex vertical gap={12} data-testid="asset-import-match-step">
      <Typography.Paragraph style={{ marginBottom: 0 }}>
        {t('assets.import.match_intro')}
      </Typography.Paragraph>
      <Table<Row>
        size="small"
        rowKey="index"
        pagination={false}
        dataSource={rows}
        scroll={{ x: 'max-content' }}
        data-testid="asset-import-columns"
        columns={[
          {
            key: 'heading',
            title: t('assets.import.file_column'),
            render: (_, row) => (
              <Typography.Text strong type={row.heading === '' ? 'secondary' : undefined}>
                <bdi dir="auto">{columnName(row)}</bdi>
              </Typography.Text>
            ),
          },
          {
            key: 'samples',
            title: t('assets.import.samples'),
            render: (_, row) =>
              row.samples.length === 0 ? (
                <Typography.Text type="secondary">{t('assets.import.no_samples')}</Typography.Text>
              ) : (
                <Flex vertical>
                  {row.samples.slice(0, 3).map((value, i) => (
                    <Typography.Text
                      key={`${String(i)}-${value}`}
                      type="secondary"
                      ellipsis={{ tooltip: value }}
                      style={{ maxWidth: 160 }}
                    >
                      <bdi dir="auto">{value}</bdi>
                    </Typography.Text>
                  ))}
                </Flex>
              ),
          },
          {
            key: 'field',
            title: t('assets.import.field'),
            render: (_, row) => (
              <Select
                value={mapping[row.index] ?? ''}
                onChange={(field: string) => {
                  onChange(chooseField(mapping, row.index, field));
                }}
                options={options}
                optionLabelProp="title"
                showSearch
                optionFilterProp="title"
                style={{ minWidth: 180 }}
                aria-label={t('assets.import.field_for', { heading: columnName(row) })}
                data-testid={`asset-import-field-${String(row.index)}`}
              />
            ),
          },
        ]}
      />
      {missing.length > 0 && (
        <Alert
          type="warning"
          showIcon
          data-testid="asset-import-required-missing"
          message={t('assets.import.required_missing')}
          description={
            <ul style={{ margin: 0, paddingInlineStart: 20 }}>
              {missing.map((field) => (
                <li key={field}>{fieldName(field)}</li>
              ))}
            </ul>
          }
        />
      )}
      <Flex gap={8} wrap>
        <Button onClick={onBack} data-testid="asset-import-back">
          {t('assets.import.back')}
        </Button>
        <WriteButton
          type="primary"
          disabled={missing.length > 0}
          whyDisabled={missing.length > 0 ? t('errors.asset_import_mapping_required') : undefined}
          loading={checking}
          onClick={onCheck}
          data-testid="asset-import-check"
        >
          {t('assets.import.check')}
        </WriteButton>
      </Flex>
    </Flex>
  );
}
