import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import { Button, Card, Flex, Form, InputNumber, Select, Switch } from 'antd';

import type { CatalogQuestion, CatalogQuestionKind } from '@supportx/api-client';
import { useLabel } from '@supportx/ui';

import { keyFrom } from './keys';
import { PerLanguage } from './PerLanguage';
import { OptionsEditor } from './QuestionsEditor';

// A table question's columns and row limit (WP-047b S2b; REQ-CAT-010). A column is a simple
// question of its own kind; its key is made from its first English title and then kept, so
// stored answers keep their meaning.

type Column = NonNullable<CatalogQuestion['columns']>[number];

const COLUMN_KINDS: CatalogQuestionKind[] = [
  'text',
  'number',
  'decimal',
  'choice',
  'date',
  'yes_no',
];
const MAX_COLUMNS = 10;
const MAX_ROWS = 50;

export function TableColumnsEditor({
  question,
  onChange,
  index,
  disabled,
}: {
  question: CatalogQuestion;
  onChange: (next: Partial<CatalogQuestion>) => void;
  index: number;
  disabled: boolean;
}) {
  const t = useLabel();
  const columns = question.columns ?? [];
  const at = `cat-question-${String(index)}`;
  const put = (i: number, next: Partial<Column>) => {
    onChange({ columns: columns.map((c, n) => (n === i ? { ...c, ...next } : c)) });
  };
  return (
    <Flex vertical gap={8} data-testid={`${at}-columns`}>
      <Form.Item label={t('catalog_admin.table.max_rows')} style={{ marginBottom: 0 }}>
        <InputNumber
          min={1}
          max={MAX_ROWS}
          precision={0}
          value={question.max_rows ?? 10}
          disabled={disabled}
          onChange={(max_rows) => {
            onChange({ max_rows: max_rows ?? 1 });
          }}
          aria-label={t('catalog_admin.table.max_rows')}
          data-testid={`${at}-max-rows`}
        />
      </Form.Item>
      {columns.map((column, i) => (
        <Card
          key={column.key}
          size="small"
          title={t('catalog_admin.table.column', { n: i + 1 })}
          extra={
            <Button
              size="small"
              danger
              icon={<DeleteOutlined />}
              disabled={disabled || columns.length === 1}
              onClick={() => {
                onChange({ columns: columns.filter((_, n) => n !== i) });
              }}
              aria-label={t('catalog_admin.table.remove_column', { n: i + 1 })}
            />
          }
        >
          <Flex gap={12} wrap>
            {/* The title in each language, as a question's own text (lane C's #659 note 5). */}
            <Form.Item
              label={t('catalog_admin.table.column_title')}
              required
              style={{ minWidth: 220 }}
            >
              <PerLanguage
                value={column.label}
                limit={120}
                what={t('catalog_admin.table.column_title')}
                disabled={disabled}
                onChange={(label) => {
                  put(i, { label });
                }}
                testId={`${at}-column-${String(i)}-label`}
              />
            </Form.Item>
            <Form.Item label={t('catalog_admin.form.kind')} style={{ minWidth: 180 }}>
              <Select
                value={column.kind}
                disabled={disabled}
                onChange={(kind: CatalogQuestionKind) => {
                  put(i, { kind, options: [], option_labels: {} });
                }}
                options={COLUMN_KINDS.map((k) => ({
                  value: k,
                  label: t(`catalog_question_kind.${k}`),
                }))}
                aria-label={t('catalog_admin.form.kind')}
              />
            </Form.Item>
            <Form.Item label={t('catalog_admin.form.required')}>
              <Switch
                checked={column.required}
                disabled={disabled}
                onChange={(required) => {
                  put(i, { required });
                }}
                aria-label={t('catalog_admin.form.required')}
              />
            </Form.Item>
          </Flex>
          {column.kind === 'choice' && (
            <Form.Item label={t('catalog_admin.form.options')}>
              <OptionsEditor
                question={{
                  ...question,
                  key: column.key,
                  kind: 'choice',
                  options: column.options ?? [],
                  option_labels: column.option_labels ?? {},
                  option_prices: {},
                }}
                onChange={(options, option_labels) => {
                  put(i, { options, option_labels });
                }}
                priced={false}
                onPrices={() => undefined}
                index={index * 100 + i}
              />
            </Form.Item>
          )}
        </Card>
      ))}
      <Button
        icon={<PlusOutlined />}
        disabled={disabled || columns.length >= MAX_COLUMNS}
        onClick={() => {
          const label = t('catalog_admin.table.new_column', { n: columns.length + 1 });
          onChange({
            columns: [
              ...columns,
              {
                key: keyFrom(
                  `column ${String(columns.length + 1)}`,
                  new Set(columns.map((c) => c.key)),
                ),
                label: { en: label },
                kind: 'text',
                required: false,
                options: [],
                option_labels: {},
              },
            ],
          });
        }}
        data-testid={`${at}-column-add`}
      >
        {t('catalog_admin.table.add_column')}
      </Button>
    </Flex>
  );
}
