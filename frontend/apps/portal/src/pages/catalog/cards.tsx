import { LeftOutlined, RightOutlined } from '@ant-design/icons';
import { Card, Flex, Typography } from 'antd';
import { Link } from 'react-router';

import type { CatalogCategory, CatalogItem } from '@supportx/api-client';
import { CatalogIcon, textIn, useAppearance, useLabel } from '@supportx/ui';

import { entryPath } from './entries';
import { deliveryText } from './delivery';
import { priceText } from './price';

/**
 * One item as a card: its icon, name, summary, price (when shown) and how long it usually takes.
 * Haider's portal review (12-15): the delivery time, not a "Needs approval" tag on nearly every
 * card; whether it needs approval is on the item's page.
 */
export function ItemCard({ item }: { item: CatalogItem }) {
  const t = useLabel();
  const { locale, direction, intlLocale } = useAppearance();
  const price = priceText(t, item, intlLocale); // D-184: only when the tenant shows prices
  const delivery = deliveryText(t, item.expected_delivery, { short: true }); // null: no SLA
  const fullDelivery = deliveryText(t, item.expected_delivery);
  return (
    <Link
      to={entryPath(item)}
      data-testid={`portal-cat-item-${item.id}`}
      style={{ display: 'block' }}
    >
      <Card size="small" hoverable style={{ height: '100%' }}>
        <Flex align="center" gap={12}>
          <CatalogIcon code={item.icon} />
          <Flex vertical gap={2} style={{ minWidth: 0, flex: 1 }}>
            {/* QA-1221-3: tenant-written text reads in its own direction (an English summary on
                an Arabic page ends with its full stop, not starts with it); <bdi>, so the block
                keeps the page's alignment. */}
            <Typography.Text strong>
              <bdi dir="auto">{textIn(item.names, locale)}</bdi>
            </Typography.Text>
            {/* G7 (the coordinator's portal review): two lines, not one. A CSS clamp keeps the
                whole text in the page (screen readers read it all) and needs no hover tooltip,
                which touch screens never show. Our own clamp, not antd's `ellipsis`: antd picks
                its CSS clamp or a measured fallback (which cuts the text) by timing, so the
                result flipped under load (#1006's queue run, 12-18). */}
            <Typography.Paragraph
              type="secondary"
              style={{
                marginBottom: 0,
                display: '-webkit-box',
                // -webkit-line-clamp works only with this (legacy) box orient in every engine;
                // the standard `line-clamp` has not shipped, so the deprecation can't be heeded yet.
                // eslint-disable-next-line @typescript-eslint/no-deprecated
                WebkitBoxOrient: 'vertical',
                WebkitLineClamp: 2,
                overflow: 'hidden',
              }}
              data-testid={`portal-cat-summary-${item.id}`}
            >
              <bdi dir="auto">{textIn(item.summaries, locale)}</bdi>
            </Typography.Paragraph>
            {price !== null && (
              <Typography.Text data-testid={`portal-cat-price-${item.id}`}>{price}</Typography.Text>
            )}
            {delivery !== null && (
              <Typography.Text
                type="secondary"
                ellipsis={{ tooltip: fullDelivery }}
                aria-label={fullDelivery ?? undefined}
                data-testid={`portal-cat-delivery-${item.id}`}
              >
                {delivery}
              </Typography.Text>
            )}
          </Flex>
          {direction === 'rtl' ? <LeftOutlined aria-hidden /> : <RightOutlined aria-hidden />}
        </Flex>
      </Card>
    </Link>
  );
}

export function Grid({ items }: { items: CatalogItem[] }) {
  return (
    <div
      style={{
        display: 'grid',
        gridTemplateColumns: 'repeat(auto-fill, minmax(260px, 1fr))',
        gap: 12,
      }}
    >
      {items.map((item) => (
        <ItemCard key={item.id} item={item} />
      ))}
    </div>
  );
}

/**
 * A category as a tile (QA6-PRT-01): its icon, name, description and how many items it holds
 * (its subcategories' included). Opens the category.
 */
export function CategoryTile({
  category,
  count,
  onOpen,
}: {
  category: CatalogCategory;
  count: number;
  onOpen: () => void;
}) {
  const t = useLabel();
  const { locale } = useAppearance();
  const description = textIn(category.descriptions, locale);
  return (
    <Card
      size="small"
      hoverable
      role="link"
      tabIndex={0}
      onClick={onOpen}
      onKeyDown={(event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          onOpen();
        }
      }}
      style={{ height: '100%' }}
      data-testid={`portal-cat-category-${category.id}`}
    >
      <Flex align="flex-start" gap={12}>
        <CatalogIcon code={category.icon} />
        <Flex vertical gap={2} style={{ minWidth: 0 }}>
          <Typography.Text strong>
            <bdi dir="auto">{textIn(category.names, locale)}</bdi>
          </Typography.Text>
          {description !== '' && (
            <Typography.Paragraph
              type="secondary"
              ellipsis={{ rows: 2 }}
              style={{ marginBottom: 0 }}
            >
              <bdi dir="auto">{description}</bdi>
            </Typography.Paragraph>
          )}
          <Typography.Text type="secondary" data-testid={`portal-cat-count-${category.id}`}>
            {t('portal.catalog.items', { count })}
          </Typography.Text>
        </Flex>
      </Flex>
    </Card>
  );
}
