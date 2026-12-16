import {
  App as AntApp,
  Alert,
  Button,
  Card,
  Flex,
  InputNumber,
  List,
  Result,
  Skeleton,
  Typography,
} from 'antd';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router';

import {
  ApiError,
  isCartChanged,
  useCart,
  useCartOffered,
  useCatalogItem,
  useEmptyCart,
  useSaveCart,
  useSubmitCart,
  type CartLine,
} from '@supportx/api-client';
import {
  markHandled,
  reportError,
  textIn,
  useAppearance,
  useDateTime,
  useLabel,
} from '@supportx/ui';

import { PreviewLocked } from '../../preview/PreviewLocked';

/** The problems of each line from one refused order: `body.lines.<i>.…` → line i. */
function byLine(error: ApiError, t: ReturnType<typeof useLabel>): Map<number, string[]> {
  const found = new Map<number, string[]>();
  for (const f of error.fieldErrors) {
    const at = /^body\.lines\.(\d+)\./.exec(f.field);
    const index = at === null ? -1 : Number(at[1]);
    found.set(index, [...(found.get(index) ?? []), t(f.message_key, f.params ?? {})]);
  }
  return found;
}

function CartRow({
  line,
  index,
  offered,
  problems,
  busy,
  onQuantity,
  onRemove,
}: {
  line: CartLine;
  index: number;
  offered: boolean;
  problems: string[];
  busy: boolean;
  onQuantity: (quantity: number) => void;
  onRemove: () => void;
}) {
  const t = useLabel();
  const { locale } = useAppearance();
  const navigate = useNavigate();
  const item = useCatalogItem(line.catalog_item_id).data;
  const name = item === undefined ? (line.subject ?? '') : textIn(item.names, locale);
  return (
    <List.Item
      data-testid="portal-cart-line"
      actions={[
        ...(offered
          ? [
              <Button
                key="edit"
                type="link"
                onClick={() =>
                  void navigate(`/catalog/items/${line.catalog_item_id}?cart=${String(index)}`)
                }
                data-testid="portal-cart-edit"
              >
                {t('portal.cart.edit')}
              </Button>,
            ]
          : []),
        <Button
          key="remove"
          type="link"
          danger
          disabled={busy}
          onClick={onRemove}
          data-testid="portal-cart-remove"
        >
          {t('portal.cart.remove')}
        </Button>,
      ]}
    >
      <Flex vertical gap={4} style={{ minWidth: 0 }}>
        <Typography.Text strong>
          <bdi>{name}</bdi>
        </Typography.Text>
        {line.subject != null && line.subject !== '' && line.subject !== name && (
          <Typography.Text type="secondary">
            <bdi>{line.subject}</bdi>
          </Typography.Text>
        )}
        {offered && item?.max_quantity != null && (
          <Flex align="center" gap={8}>
            <Typography.Text type="secondary">{t('portal.cart.quantity')}</Typography.Text>
            <InputNumber
              min={1}
              max={item.max_quantity}
              value={line.quantity ?? 1}
              disabled={busy}
              aria-label={t('portal.cart.quantity')}
              onChange={(value) => {
                if (typeof value === 'number' && value !== (line.quantity ?? 1)) onQuantity(value);
              }}
              data-testid="portal-cart-quantity"
            />
          </Flex>
        )}
        {!offered && (
          <Alert
            type="warning"
            showIcon
            message={t('portal.cart.not_offered')}
            data-testid="portal-cart-not-offered"
          />
        )}
        {problems.map((p) => (
          <Typography.Text key={p} type="danger" data-testid="portal-cart-line-problem">
            {p}
          </Typography.Text>
        ))}
      </Flex>
    </List.Item>
  );
}

/**
 * The portal cart (WP-047b S4b-2; REQ-SR-013 AC4): the items chosen so far, each a request of its
 * own once sent. Quantity, edit and remove per line; an item retired since stays, marked, and
 * holds the order back until removed. "Submit all" sends one order (one Idempotency-Key per page
 * visit); the server empties the cart with it, and refuses a cart changed in another tab.
 */
export function CartPage() {
  const t = useLabel();
  const { message } = AntApp.useApp();
  const navigate = useNavigate();
  const { format } = useDateTime();
  const cart = useCart();
  const offered = useCartOffered().data;
  const save = useSaveCart();
  const submit = useSubmitCart();
  const empty = useEmptyCart();
  const [key] = useState(() => crypto.randomUUID());
  const [problems, setProblems] = useState<Map<number, string[]>>(new Map());
  if (cart.isLoading) return <Skeleton active />;
  if (cart.data === undefined) return null;
  const { lines, version, unreadable, expiresAt } = cart.data;
  const keep = (next: CartLine[]) => {
    setProblems(new Map());
    save.mutate(
      { lines: next, version },
      {
        onError: (error) => {
          if (error instanceof ApiError && error.status === 409) {
            markHandled(error);
            void message.warning(t('errors.cart_changed'));
            return;
          }
          reportError(error);
        },
      },
    );
  };
  if (unreadable) {
    return (
      <Flex vertical gap={16} data-testid="portal-cart">
        <Typography.Title level={1}>{t('portal.cart.title')}</Typography.Title>
        <Alert
          type="warning"
          showIcon
          message={t('portal.cart.unreadable')}
          action={
            <Button
              onClick={() => {
                empty.mutate();
              }}
              loading={empty.isPending}
              data-testid="portal-cart-empty-it"
            >
              {t('portal.cart.empty_it')}
            </Button>
          }
        />
      </Flex>
    );
  }
  if (lines.length === 0) {
    return (
      <Result
        title={t('portal.cart.empty')}
        extra={<Link to="/catalog">{t('portal.cart.browse')}</Link>}
        data-testid="portal-cart-empty"
      />
    );
  }
  const stopped = offered?.some((ok) => !ok) ?? false;
  const busy = save.isPending || submit.isPending;
  return (
    <Flex vertical gap={16} data-testid="portal-cart">
      <Link to="/catalog">{t('portal.cart.browse')}</Link>
      <Typography.Title level={1} style={{ margin: 0 }}>
        {t('portal.cart.title')}
      </Typography.Title>
      {expiresAt !== null && (
        <Typography.Text type="secondary" data-testid="portal-cart-expires">
          {t('portal.cart.expires', { date: format(expiresAt) })}
        </Typography.Text>
      )}
      {(problems.get(-1) ?? []).map((p) => (
        <Alert key={p} type="error" showIcon message={p} />
      ))}
      <Card>
        <List
          dataSource={lines.map((line, index) => ({ line, index }))}
          renderItem={({ line, index }) => (
            <CartRow
              key={index}
              line={line}
              index={index}
              offered={offered?.[index] ?? true}
              problems={problems.get(index) ?? []}
              busy={busy}
              onQuantity={(quantity) => {
                keep(lines.map((l, i) => (i === index ? { ...l, quantity } : l)));
              }}
              onRemove={() => {
                keep(lines.filter((_, i) => i !== index));
              }}
            />
          )}
        />
      </Card>
      <Flex justify="end">
        <PreviewLocked>
          <Button
            type="primary"
            size="large"
            disabled={stopped || busy}
            loading={submit.isPending}
            data-testid="portal-cart-submit"
            onClick={() => {
              setProblems(new Map());
              submit.mutate(
                { key, lines, version },
                {
                  onSuccess: (order) => {
                    void navigate(`/service-requests/orders/${order.id}?submitted=1`, {
                      replace: true,
                    });
                  },
                  onError: (error) => {
                    if (isCartChanged(error)) {
                      markHandled(error);
                      void message.warning(t('errors.cart_changed'));
                      return;
                    }
                    if (error instanceof ApiError && error.status === 422) {
                      markHandled(error);
                      setProblems(byLine(error, t));
                      return;
                    }
                    reportError(error);
                  },
                },
              );
            }}
          >
            {t('portal.cart.submit')}
          </Button>
        </PreviewLocked>
      </Flex>
    </Flex>
  );
}
