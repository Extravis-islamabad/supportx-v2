import {
  ArrowDownOutlined,
  ArrowUpOutlined,
  DeleteOutlined,
  PlusOutlined,
} from '@ant-design/icons';
import {
  Button,
  Card,
  Checkbox,
  Flex,
  Form,
  Input,
  InputNumber,
  Select,
  Switch,
  Typography,
} from 'antd';
import { useState } from 'react';

import type {
  CatalogFormSection,
  CatalogQuestion,
  CatalogQuestionKind,
} from '@supportx/api-client';
import { lengthLimit, textIn, useAppearance, useLabel } from '@supportx/ui';

import { keyFrom } from './keys';
import { TableColumnsEditor } from './TableColumnsEditor';
import { useTextIn } from './textHints';

const KINDS: CatalogQuestionKind[] = [
  'text',
  'long_text',
  'choice',
  'multi_choice',
  'yes_no',
  'number',
  'decimal',
  'currency',
  'date',
  'datetime',
  'email',
  'phone',
  'url',
  'person',
  'attachment',
  'table',
  // WP-047b S2c (REQ-CAT-009, Professional): records the person filling the form may see.
  'asset',
  'ci',
  'site',
  'department',
];
const LOOKUPS = new Set<CatalogQuestionKind>(['asset', 'ci', 'site', 'department']);
const AUDIENCES = ['requester', 'technician', 'approver'] as const;
const LANGUAGES = ['en', 'ar', 'ur'] as const;
const CHOICES = new Set<CatalogQuestionKind>(['choice', 'multi_choice']);

/** Per-language texts in three short inputs, each typed in its own direction. */
function Texts({
  value,
  onChange,
  testId,
  limit,
  required,
  what,
}: {
  value: Record<string, string> | undefined;
  onChange: (next: Record<string, string>) => void;
  testId: string;
  limit: number;
  required?: boolean;
  /** The field the texts are ("Help text in Arabic", QA P4-01). */
  what: string;
}) {
  const hintIn = useTextIn();
  return (
    <Flex gap={8} wrap>
      {LANGUAGES.map((lang) => (
        <Input
          key={lang}
          lang={lang}
          dir={lang === 'en' ? 'ltr' : 'rtl'}
          style={{ flex: '1 1 180px' }}
          placeholder={hintIn(what, lang)}
          aria-label={hintIn(what, lang)}
          aria-required={required === true && lang === 'en'}
          count={lengthLimit(limit)}
          value={value?.[lang] ?? ''}
          onChange={(event) => {
            onChange({ ...(value ?? {}), [lang]: event.target.value });
          }}
          data-testid={`${testId}-${lang}`}
        />
      ))}
    </Flex>
  );
}

/**
 * The item's form (WP-031 plan D6): questions of every kind, each with its label, help and
 * choices per language, a starting value, required or not, and who sees it. Order with the
 * arrow buttons (keyboard), like every ordered list in the admin screens.
 */
let cardSeq = 0;
/** A question card's identity in this editor, never sent anywhere. */
function nextCardId(): string {
  cardSeq += 1;
  return `question-card-${String(cardSeq)}`;
}

export function QuestionsEditor({
  value,
  onChange,
  disabled,
  priced = false,
  sections = [],
}: {
  value: CatalogQuestion[];
  onChange: (next: CatalogQuestion[]) => void;
  disabled: boolean;
  /** Options may carry a price (WP-047b S1; the catalog feature). */
  priced?: boolean;
  /** The form's sections a question may sit in (WP-047b S2a; REQ-CAT-011). */
  sections?: readonly CatalogFormSection[];
}) {
  const t = useLabel();
  const { locale } = useAppearance();
  // Each card's own identity, kept beside the list: keyed by the question's key, a card was
  // remounted on every letter typed in Key and lost focus (QA P4-02). A list replaced from
  // outside (a reload) gets fresh ones.
  const [ids, setIds] = useState<string[]>(() => value.map(nextCardId));
  if (ids.length !== value.length) setIds(value.map(nextCardId));
  const put = (index: number, next: Partial<CatalogQuestion>) => {
    onChange(value.map((q, i) => (i === index ? { ...q, ...next } : q)));
  };
  const move = (index: number, by: number) => {
    const next = [...value];
    const [moved] = next.splice(index, 1);
    if (moved === undefined) return;
    next.splice(index + by, 0, moved);
    const order = [...ids];
    const [card] = order.splice(index, 1);
    if (card !== undefined) order.splice(index + by, 0, card);
    setIds(order);
    onChange(next);
  };
  return (
    <Flex vertical gap={12} data-testid="cat-questions">
      {value.length === 0 && (
        <Typography.Text type="secondary">{t('catalog_admin.form.none')}</Typography.Text>
      )}
      {value.map((question, index) => (
        <Card
          key={ids[index] ?? `${question.key}-${String(index)}`}
          size="small"
          data-testid={`cat-question-${String(index)}`}
          title={
            <Typography.Text>
              {t('catalog_admin.form.question_n', { n: index + 1 })}
              {question.label.en ? ` · ${question.label.en}` : ''}
            </Typography.Text>
          }
          extra={
            <Flex gap={0}>
              <Button
                type="text"
                size="small"
                icon={<ArrowUpOutlined />}
                aria-label={t('catalog_admin.move_up')}
                disabled={disabled || index === 0}
                onClick={() => {
                  move(index, -1);
                }}
              />
              <Button
                type="text"
                size="small"
                icon={<ArrowDownOutlined />}
                aria-label={t('catalog_admin.move_down')}
                disabled={disabled || index === value.length - 1}
                onClick={() => {
                  move(index, 1);
                }}
              />
              <Button
                type="text"
                size="small"
                danger
                icon={<DeleteOutlined />}
                aria-label={t('catalog_admin.form.remove')}
                disabled={disabled}
                onClick={() => {
                  setIds(ids.filter((_, i) => i !== index));
                  onChange(value.filter((_, i) => i !== index));
                }}
                data-testid={`cat-question-${String(index)}-remove`}
              />
            </Flex>
          }
        >
          <Form layout="vertical" disabled={disabled} component="div">
            <Form.Item label={t('catalog_admin.form.label')} required>
              <Texts
                what={t('catalog_admin.form.label')}
                value={question.label}
                onChange={(label) => {
                  put(index, { label });
                }}
                testId={`cat-question-${String(index)}-label`}
                limit={120}
                required
              />
            </Form.Item>
            <Flex gap={12} wrap>
              <Form.Item
                label={t('catalog_admin.form.key')}
                help={t('catalog_admin.form.key_help')}
                style={{ minWidth: 200 }}
              >
                <Input
                  dir="ltr"
                  value={question.key}
                  count={lengthLimit(40)}
                  onChange={(event) => {
                    put(index, {
                      key: event.target.value.toLowerCase().replace(/[^a-z0-9_]/g, '_'),
                    });
                  }}
                  aria-label={t('catalog_admin.form.key')}
                  data-testid={`cat-question-${String(index)}-key`}
                />
              </Form.Item>
              <Form.Item label={t('catalog_admin.form.kind')} style={{ minWidth: 220 }}>
                <Select
                  value={question.kind}
                  onChange={(kind: CatalogQuestionKind) => {
                    put(index, {
                      kind,
                      options: CHOICES.has(kind) ? question.options : [],
                      option_labels: CHOICES.has(kind) ? question.option_labels : {},
                      default: null,
                      // WP-047b S2b: a table starts with one text column and 10 rows.
                      columns:
                        kind === 'table'
                          ? (question.columns?.length ?? 0) > 0
                            ? question.columns
                            : [
                                {
                                  key: 'item',
                                  label: { en: t('catalog_admin.table.first_column') },
                                  kind: 'text',
                                  required: false,
                                  options: [],
                                  option_labels: {},
                                },
                              ]
                          : [],
                      max_rows: kind === 'table' ? (question.max_rows ?? 10) : null,
                      // WP-047b S2c: an asset lookup starts with the requested-for person's own.
                      scope: kind === 'asset' ? (question.scope ?? 'mine') : null,
                      multiple: LOOKUPS.has(kind) ? question.multiple : null,
                    });
                  }}
                  options={KINDS.map((k) => ({ value: k, label: t(`catalog_question_kind.${k}`) }))}
                  aria-label={t('catalog_admin.form.kind')}
                  data-testid={`cat-question-${String(index)}-kind`}
                />
              </Form.Item>
              <Form.Item label={t('catalog_admin.form.required')}>
                <Switch
                  checked={question.required}
                  onChange={(required) => {
                    put(index, { required });
                  }}
                  aria-label={t('catalog_admin.form.required')}
                />
              </Form.Item>
              {sections.length > 0 && (
                <Form.Item label={t('catalog_admin.form.section')}>
                  <Select
                    allowClear
                    value={question.section ?? undefined}
                    placeholder={t('catalog_admin.form.no_section')}
                    onChange={(section?: string) => {
                      put(index, { section: section ?? null });
                    }}
                    options={sections.map((s) => ({
                      value: s.key,
                      label: textIn(s.label, locale) || s.key,
                    }))}
                    aria-label={t('catalog_admin.form.section')}
                    data-testid={`cat-question-${String(index)}-section`}
                    disabled={disabled}
                  />
                </Form.Item>
              )}
              {/* WP-047a S3b (REQ-SR-041, Essentials): a changed answer restarts the approval. */}
              <Form.Item label={t('catalog_admin.form.restarts_approval')}>
                <Switch
                  checked={question.restarts_approval}
                  onChange={(restarts_approval) => {
                    put(index, { restarts_approval });
                  }}
                  aria-label={t('catalog_admin.form.restarts_approval')}
                  data-testid={`cat-question-${String(index)}-restarts`}
                />
              </Form.Item>
              <Form.Item label={t('catalog_admin.form.shown_to')}>
                <Checkbox.Group
                  value={question.shown_to ?? [...AUDIENCES]}
                  onChange={(shown) => {
                    put(index, { shown_to: shown });
                  }}
                  options={AUDIENCES.map((a) => ({
                    value: a,
                    label: t(`catalog_question_audience.${a}`),
                  }))}
                />
              </Form.Item>
            </Flex>
            <Form.Item label={t('catalog_admin.form.help')}>
              <Texts
                what={t('catalog_admin.form.help')}
                value={question.help}
                onChange={(help) => {
                  put(index, { help });
                }}
                testId={`cat-question-${String(index)}-help`}
                limit={500}
              />
            </Form.Item>
            {LOOKUPS.has(question.kind) && (
              <Flex gap={16} wrap>
                {question.kind === 'asset' && (
                  <Form.Item label={t('catalog_admin.form.scope')} style={{ minWidth: 260 }}>
                    <Select
                      value={question.scope ?? 'mine'}
                      onChange={(scope: 'mine' | 'visible') => {
                        put(index, { scope });
                      }}
                      options={(['mine', 'visible'] as const).map((s) => ({
                        value: s,
                        label: t(`catalog_asset_scope.${s}`),
                      }))}
                      aria-label={t('catalog_admin.form.scope')}
                      data-testid={`cat-question-${String(index)}-scope`}
                      disabled={disabled}
                    />
                  </Form.Item>
                )}
                <Form.Item label={t('catalog_admin.form.multiple')}>
                  <Switch
                    checked={question.multiple === true}
                    onChange={(multiple) => {
                      put(index, { multiple });
                    }}
                    aria-label={t('catalog_admin.form.multiple')}
                    data-testid={`cat-question-${String(index)}-multiple`}
                    disabled={disabled}
                  />
                </Form.Item>
              </Flex>
            )}
            {question.kind === 'table' && (
              <TableColumnsEditor
                question={question}
                onChange={(next) => {
                  put(index, next);
                }}
                index={index}
                disabled={disabled}
              />
            )}
            {CHOICES.has(question.kind) && (
              <Form.Item label={t('catalog_admin.form.options')}>
                <OptionsEditor
                  question={question}
                  onChange={(options, option_labels) => {
                    // An option removed takes its price with it (WP-047b S1).
                    const prices = Object.fromEntries(
                      Object.entries(question.option_prices ?? {}).filter(([code]) =>
                        options.includes(code),
                      ),
                    );
                    put(index, { options, option_labels, option_prices: prices });
                  }}
                  priced={priced}
                  onPrices={(option_prices) => {
                    put(index, { option_prices });
                  }}
                  index={index}
                />
              </Form.Item>
            )}
          </Form>
        </Card>
      ))}
      <Button
        icon={<PlusOutlined />}
        disabled={disabled || value.length >= 30}
        onClick={() => {
          setIds([...ids, nextCardId()]);
          onChange([
            ...value,
            {
              key: keyFrom(
                `question ${String(value.length + 1)}`,
                new Set(value.map((q) => q.key)),
              ),
              label: {},
              kind: 'text',
              required: false,
              options: [],
              option_labels: {},
              help: {},
              default: null,
              restarts_approval: false,
              shown_to: [...AUDIENCES],
            },
          ]);
        }}
        data-testid="cat-question-add"
        style={{ alignSelf: 'flex-start' }}
      >
        {t('catalog_admin.form.add')}
      </Button>
    </Flex>
  );
}

/**
 * A choice question's options: each a stable code and its words per language, and (WP-047b
 * S1, REQ-CAT-020; Professional) an extra price, in the base currency.
 */
export function OptionsEditor({
  question,
  onChange,
  priced,
  onPrices,
  index,
}: {
  question: CatalogQuestion;
  onChange: (options: string[], labels: Record<string, Record<string, string>>) => void;
  priced: boolean;
  onPrices: (prices: Record<string, string>) => void;
  index: number;
}) {
  const t = useLabel();
  const options = question.options ?? [];
  const labels = question.option_labels ?? {};
  const prices = question.option_prices ?? {};
  return (
    <Flex vertical gap={8}>
      {options.map((code, i) => (
        <Flex key={code} gap={8} align="center">
          <div style={{ flex: 1 }}>
            <Texts
              value={labels[code]}
              onChange={(words) => {
                onChange(options, { ...labels, [code]: words });
              }}
              testId={`cat-question-${String(index)}-option-${String(i)}`}
              what={t('catalog_admin.form.choice')}
              limit={120}
              required
            />
          </div>
          {(priced || prices[code] !== undefined) && (
            <InputNumber<string>
              stringMode
              min="0"
              step="0.01"
              precision={2}
              style={{ width: 130 }}
              placeholder={t('catalog_admin.price.option_price')}
              aria-label={t('catalog_admin.price.option_price')}
              value={prices[code] ?? null}
              onChange={(value) => {
                // Clearing a price drops the option from the map (an empty amount is no price).
                const rest = Object.fromEntries(
                  Object.entries(prices).filter(([option]) => option !== code),
                );
                onPrices(value === null || value === '' ? rest : { ...rest, [code]: value });
              }}
              data-testid={`cat-question-${String(index)}-option-${String(i)}-price`}
            />
          )}
          <Button
            type="text"
            danger
            icon={<DeleteOutlined />}
            aria-label={t('catalog_admin.form.remove_option')}
            onClick={() => {
              const rest = Object.fromEntries(
                Object.entries(labels).filter(([option]) => option !== code),
              );
              onChange(
                options.filter((o) => o !== code),
                rest,
              );
            }}
          />
        </Flex>
      ))}
      <Button
        size="small"
        icon={<PlusOutlined />}
        style={{ alignSelf: 'flex-start' }}
        disabled={options.length >= 50}
        onClick={() => {
          const code = keyFrom(`option ${String(options.length + 1)}`, new Set(options));
          onChange([...options, code], { ...labels, [code]: {} });
        }}
        data-testid={`cat-question-${String(index)}-option-add`}
      >
        {t('catalog_admin.form.add_option')}
      </Button>
    </Flex>
  );
}
