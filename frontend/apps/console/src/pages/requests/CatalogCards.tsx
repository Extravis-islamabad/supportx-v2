import { LeftOutlined, RightOutlined } from '@ant-design/icons';
import { Card, Flex, Tag, Typography } from 'antd';
import type { ReactNode } from 'react';

import type { CatalogItem } from '@supportx/api-client';
import { CatalogIcon, SPACE, textIn, useAppearance, useLabel } from '@supportx/ui';

import { plainText } from '../incidents/writingText';
import { itemName } from './items';

/** What a card says under the name: the item's summary, else its description's words. */
function cardText(item: CatalogItem, locale: string): string {
  return textIn(item.summaries, locale) || plainText(textIn(item.descriptions, locale));
}

/**
 * The catalogue's items as cards (QA 12-13 R2-7: a plain link list, no icon, one description):
 * each with its icon, name, summary and the technicians-only tag, as the portal's cards. A card
 * is one button: Enter or Space opens the item, as a click does. The library's search filters
 * the same text the rows did.
 */
export function CatalogCards({
  items,
  onPick,
  empty,
}: {
  items: readonly CatalogItem[];
  onPick: (id: string) => void;
  /** Said when nothing is left to show (an empty category, or no match). */
  empty: ReactNode;
}) {
  const t = useLabel();
  const { locale, direction } = useAppearance();
  if (items.length === 0) {
    return (
      <Typography.Text type="secondary" style={{ display: 'block', padding: SPACE.sm }}>
        {empty}
      </Typography.Text>
    );
  }
  return (
    <div
      role="list"
      style={{
        display: 'grid',
        gridTemplateColumns: 'repeat(auto-fill, minmax(260px, 1fr))',
        gap: SPACE.sm,
        padding: SPACE.sm,
      }}
    >
      {items.map((item) => {
        const text = cardText(item, locale);
        return (
          <div role="listitem" key={item.id} data-testid={`sr-row-${item.id}`}>
            <Card
              size="small"
              hoverable
              role="button"
              tabIndex={0}
              aria-label={itemName(item, locale)}
              onClick={() => {
                onPick(item.id);
              }}
              onKeyDown={(event) => {
                if (event.key === 'Enter' || event.key === ' ') {
                  event.preventDefault();
                  onPick(item.id);
                }
              }}
              style={{ height: '100%' }}
              data-testid={`sr-item-${item.id}`}
            >
              <Flex align="center" gap={SPACE.sm}>
                <CatalogIcon code={item.icon} />
                <Flex vertical gap={2} style={{ minWidth: 0, flex: 1 }}>
                  <Typography.Text strong>{itemName(item, locale)}</Typography.Text>
                  {text !== '' && (
                    <Typography.Text
                      type="secondary"
                      ellipsis={{ tooltip: text }}
                      data-testid={`sr-item-text-${item.id}`}
                    >
                      {text}
                    </Typography.Text>
                  )}
                  {item.audience === 'technicians' && (
                    <span>
                      <Tag>{t('catalog_item_audience.technicians')}</Tag>
                    </span>
                  )}
                </Flex>
                {direction === 'rtl' ? <LeftOutlined aria-hidden /> : <RightOutlined aria-hidden />}
              </Flex>
            </Card>
          </div>
        );
      })}
    </div>
  );
}
