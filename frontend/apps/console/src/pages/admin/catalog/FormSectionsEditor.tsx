import {
  ArrowDownOutlined,
  ArrowUpOutlined,
  DeleteOutlined,
  PlusOutlined,
} from '@ant-design/icons';
import { Button, Card, Flex, Form, Input, Typography } from 'antd';

import type { CatalogFormSection } from '@supportx/api-client';
import { lengthLimit, useLabel } from '@supportx/ui';

import { keyFrom } from './keys';

// An item form's sections (WP-047b S2a; REQ-CAT-011): titled parts that group its questions,
// which the item's form rules can show or hide whole. The key is made from the first English
// title and never changes afterwards, so the rules and questions that name it keep working.

const TITLE_MAX = 120;
const LANGUAGES = ['en', 'ar', 'ur'] as const;

export function FormSectionsEditor({
  value,
  onChange,
  disabled,
}: {
  value: CatalogFormSection[];
  onChange: (next: CatalogFormSection[]) => void;
  disabled: boolean;
}) {
  const t = useLabel();
  const put = (index: number, next: Partial<CatalogFormSection>) => {
    onChange(value.map((s, i) => (i === index ? { ...s, ...next } : s)));
  };
  const move = (index: number, by: number) => {
    const next = [...value];
    const [moved] = next.splice(index, 1);
    if (moved === undefined) return;
    next.splice(index + by, 0, moved);
    onChange(next);
  };
  return (
    <Flex vertical gap={12} data-testid="cat-sections">
      <Typography.Title level={3} style={{ margin: 0 }}>
        {t('catalog_admin.sections.title')}
      </Typography.Title>
      <Typography.Paragraph type="secondary" style={{ margin: 0 }}>
        {t('catalog_admin.sections.help')}
      </Typography.Paragraph>
      {value.map((section, index) => (
        <Card
          key={section.key}
          size="small"
          data-testid={`cat-section-${section.key}`}
          title={t('catalog_admin.sections.one', { n: index + 1 })}
          extra={
            <Flex gap={4}>
              <Button
                size="small"
                icon={<ArrowUpOutlined />}
                disabled={disabled || index === 0}
                onClick={() => {
                  move(index, -1);
                }}
                aria-label={t('catalog_admin.move_up')}
              />
              <Button
                size="small"
                icon={<ArrowDownOutlined />}
                disabled={disabled || index === value.length - 1}
                onClick={() => {
                  move(index, 1);
                }}
                aria-label={t('catalog_admin.move_down')}
              />
              <Button
                size="small"
                danger
                icon={<DeleteOutlined />}
                disabled={disabled}
                onClick={() => {
                  onChange(value.filter((_, i) => i !== index));
                }}
                aria-label={t('catalog_admin.sections.remove')}
                data-testid={`cat-section-${section.key}-remove`}
              />
            </Flex>
          }
        >
          <Form layout="vertical" component="div">
            {LANGUAGES.map((lang) => (
              <Form.Item
                key={lang}
                label={t('catalog_admin.sections.label_in', {
                  language: t(`catalog_admin.lang.${lang}`),
                })}
                required={lang === 'en'}
              >
                <Input
                  value={section.label[lang] ?? ''}
                  count={lengthLimit(TITLE_MAX)}
                  disabled={disabled}
                  dir={lang === 'en' ? undefined : 'auto'}
                  onChange={(event) => {
                    put(index, { label: { ...section.label, [lang]: event.target.value } });
                  }}
                  data-testid={`cat-section-${section.key}-label-${lang}`}
                />
              </Form.Item>
            ))}
          </Form>
        </Card>
      ))}
      <Button
        icon={<PlusOutlined />}
        disabled={disabled || value.length >= 10}
        onClick={() => {
          const key = keyFrom(
            `section ${String(value.length + 1)}`,
            new Set(value.map((s) => s.key)),
          );
          onChange([
            ...value,
            {
              key,
              label: { en: t('catalog_admin.sections.new_title', { n: value.length + 1 }) },
              help: {},
            },
          ]);
        }}
        data-testid="cat-section-add"
      >
        {t('catalog_admin.sections.add')}
      </Button>
    </Flex>
  );
}
