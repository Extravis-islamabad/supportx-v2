import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import { Button, Card, Flex, Form, Table, Typography } from 'antd';

import type { CatalogQuestion } from '@supportx/api-client';

import { useLabel } from '../appearance';
import { QuestionField } from './QuestionField';
import { textIn, type QuestionValue, type TableRow } from './answers';
import { columnQuestion, tableRows } from './table';
import { useAnswerWords } from './useAnswerWords';

// Repeating rows (WP-047b S2b; REQ-CAT-010): a table question's input on the request form and
// its answer as a table on the record (AC2). Each column is checked by its own kind, so a cell
// is entered and shown exactly as a question of that kind would be.

export function TableInput({
  question,
  value,
  onChange,
  locale,
  disabled = false,
  problems = {},
}: {
  question: CatalogQuestion;
  value: QuestionValue;
  onChange: (value: QuestionValue) => void;
  locale: string;
  disabled?: boolean;
  /** Each cell's problem by "row.column", shown under that cell (lane C's #659 note). */
  problems?: Record<string, string>;
}) {
  const t = useLabel();
  const rows = tableRows(value);
  const max = question.max_rows ?? 1;
  const columns = question.columns ?? [];
  const put = (index: number, key: string, cell: QuestionValue) => {
    onChange(rows.map((r, i) => (i === index ? { ...r, [key]: cell } : r)));
  };
  return (
    <Flex vertical gap={8} data-testid={`sr-q-${question.key}`}>
      {rows.map((row, index) => (
        <Card
          key={index}
          size="small"
          title={t('catalog.table.row', { n: index + 1 })}
          extra={
            <Button
              size="small"
              danger
              icon={<DeleteOutlined />}
              disabled={disabled}
              onClick={() => {
                onChange(rows.filter((_, i) => i !== index));
              }}
              aria-label={t('catalog.table.remove_row', { n: index + 1 })}
              data-testid={`sr-q-${question.key}-remove-${String(index)}`}
            />
          }
        >
          {columns.map((column) => {
            const cellQuestion = {
              ...columnQuestion(column),
              key: `${question.key}-${String(index)}-${column.key}`,
            };
            return (
              <Form.Item
                key={column.key}
                label={textIn(column.label, locale) || column.key}
                required={column.required}
                htmlFor={`sr-q-${cellQuestion.key}`}
                style={{ marginBottom: 8 }}
                validateStatus={
                  problems[`${String(index)}.${column.key}`] === undefined ? undefined : 'error'
                }
                help={problems[`${String(index)}.${column.key}`]}
              >
                <QuestionField
                  question={cellQuestion}
                  value={(row[column.key] ?? null) as QuestionValue}
                  onChange={(cell) => {
                    put(index, column.key, cell);
                  }}
                  locale={locale}
                  disabled={disabled}
                />
              </Form.Item>
            );
          })}
        </Card>
      ))}
      <Flex align="center" gap={12}>
        <Button
          icon={<PlusOutlined />}
          disabled={disabled || rows.length >= max}
          onClick={() => {
            onChange([...rows, {}]);
          }}
          data-testid={`sr-q-${question.key}-add`}
        >
          {t('catalog.table.add_row')}
        </Button>
        <Typography.Text type="secondary">{t('catalog.table.rows_max', { max })}</Typography.Text>
      </Flex>
    </Flex>
  );
}

/** A table answer on the record (REQ-CAT-010 AC2): one row per answered row, words per cell. */
export function TableAnswer({
  question,
  value,
  locale,
  testId,
}: {
  question: CatalogQuestion;
  value: unknown;
  locale: string;
  testId?: string;
}) {
  const words = useAnswerWords();
  const rows = tableRows(value);
  if (rows.length === 0) return null;
  const columns = question.columns ?? [];
  return (
    <Table<TableRow & { _row: number }>
      size="small"
      pagination={false}
      data-testid={testId ?? `sr-answer-${question.key}`}
      rowKey="_row"
      dataSource={rows.map((r, i) => ({ ...r, _row: i }))}
      columns={columns.map((column) => ({
        key: column.key,
        title: textIn(column.label, locale) || column.key,
        render: (_: unknown, row: TableRow) => (
          <bdi dir="auto">{words(columnQuestion(column), row[column.key])}</bdi>
        ),
      }))}
      scroll={{ x: 'max-content' }}
    />
  );
}
