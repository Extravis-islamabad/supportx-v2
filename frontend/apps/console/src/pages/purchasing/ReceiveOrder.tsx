import { ArrowLeftOutlined, ArrowRightOutlined } from '@ant-design/icons';
import { Alert, Button, Flex, Form, Input, Result, Select, Typography, theme } from 'antd';
import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router';

import {
  ApiError,
  useUnits,
  type GoodsReceived,
  type ReceivableOrderDetail,
} from '@supportx/api-client';
import { lengthLimit, reportError, useAppearance, useLabel, usePageCrumbs } from '@supportx/ui';

import { ReceivedLines } from './ReceivedLines';
import { ReceiveLineCard } from './ReceiveLineCard';
import {
  buildReceipt,
  freshLine,
  openQuantity,
  useReceiveDelivery,
  waitingLines,
  type LineState,
  type ReceiveFieldError,
} from './receiveDraft';
import { useReceivableOrder } from './receiving';

interface Notice {
  type: 'error' | 'warning';
  message: string;
  description?: string;
}

/** One order to receive against (Annexure B item 22), or why it can't be shown. */
export function ReceiveOrder({ id }: { id: string }) {
  const t = useLabel();
  const found = useReceivableOrder(id);
  // The receive-only read answers 404 once the order is no longer receivable (filled up,
  // closed or cancelled): after a delivery or a live update that is "nothing left to receive",
  // never "not found", and a delivery's result stays on screen. Any other refusal (403: the
  // receive right was taken away, checked before the lookup) replaces the form, even over a
  // copy already read.
  const closed =
    found.data !== undefined &&
    found.isError &&
    found.error instanceof ApiError &&
    found.error.status === 404;
  if (found.isError && !closed) {
    const error = found.error;
    const gone = !(error instanceof ApiError) || error.status === 404;
    return (
      <Flex vertical gap={12} data-testid="receive-order-missing">
        <BackLink />
        {gone ? (
          <Result status="404" title={t('errors.purchase_order_not_found')} />
        ) : (
          <Alert type="error" showIcon message={t(error.messageKey, error.params)} />
        )}
      </Flex>
    );
  }
  if (found.data === undefined) return null;
  return (
    <ReceiveForm
      order={found.data}
      closed={closed}
      refetch={() => {
        void found.refetch();
      }}
    />
  );
}

function BackLink() {
  const t = useLabel();
  const { direction } = useAppearance();
  return (
    <Link to="/purchasing/receive" data-testid="receive-back">
      <Flex gap={8} align="center" style={{ minBlockSize: 44 }}>
        {direction === 'rtl' ? (
          <ArrowRightOutlined aria-hidden />
        ) : (
          <ArrowLeftOutlined aria-hidden />
        )}
        {t('purchase_order.receive_page.back')}
      </Flex>
    </Link>
  );
}

/**
 * The delivery: one card per open line, the site (the order's delivery site unless changed), a
 * note, and one big "Receive N items". Sent through receiveDraft (the dialog's own body, errors
 * and key): 422 `lines.N.*` show on their card; 403 receive_by_approver and other refusals as a
 * page notice; 409 not receivable refetches the order and says so; a dropped connection keeps
 * everything and the next send reuses the same Idempotency-Key, so nothing is taken in twice.
 */
function ReceiveForm({
  order,
  closed,
  refetch,
}: {
  order: ReceivableOrderDetail;
  /** No longer receivable: nothing is offered (the last copy of the order stays for the result). */
  closed: boolean;
  refetch: () => void;
}) {
  const t = useLabel();
  const navigate = useNavigate();
  const { token } = theme.useToken();
  const sites = useUnits('sites');
  const delivery = useReceiveDelivery(order.id);
  const [choices, setChoices] = useState<Record<string, LineState>>({});
  const [site, setSite] = useState<string | null | undefined>(undefined);
  const [note, setNote] = useState('');
  const [errors, setErrors] = useState<ReceiveFieldError[]>([]);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [done, setDone] = useState<GoodsReceived | null>(null);
  usePageCrumbs([
    { label: t('nav.purchasing_receive'), path: '/purchasing/receive' },
    { label: order.display_id },
  ]);
  const orderLines = order.lines;
  const waiting = useMemo(() => (closed ? [] : waitingLines(orderLines)), [closed, orderLines]);
  // The order is live: a line another delivery filled leaves, and a quantity never passes what
  // is still open now.
  const stateOf = (line: (typeof waiting)[number]): LineState => {
    const chosen = choices[line.id] ?? freshLine(line);
    return { ...chosen, quantity: Math.min(chosen.quantity, openQuantity(line)) };
  };
  const siteId = site === undefined ? order.deliver_site_id : site;
  const total = waiting.reduce((sum, l) => {
    const s = stateOf(l);
    return s.included ? sum + s.quantity : sum;
  }, 0);

  if (done !== null) {
    return (
      <Flex vertical gap={12} data-testid="receive-result">
        <Result
          status="success"
          title={
            <span data-testid="receive-result-title">
              {t('purchase_order.receive.done_title', { receipt: done.receipt.display_id })}
            </span>
          }
          style={{ paddingBlock: 16 }}
        />
        <ReceivedLines received={done} orderLines={orderLines} orderId={order.id} />
        <Button
          type="primary"
          size="large"
          block
          onClick={() => void navigate('/purchasing/receive')}
          data-testid="receive-another"
        >
          {t('purchase_order.receive_page.receive_another')}
        </Button>
      </Flex>
    );
  }

  const submit = () => {
    setNotice(null);
    setErrors([]);
    const receipt = buildReceipt(
      waiting,
      (line) => {
        const s = stateOf(line);
        return s.included ? { quantity: s.quantity, serials: s.serials } : undefined;
      },
      { site_id: siteId, note },
    );
    if (receipt === null) {
      setNotice({ type: 'error', message: t('errors.field.receipt_no_lines') });
      return;
    }
    void delivery.send(receipt).then((outcome) => {
      switch (outcome.kind) {
        case 'received':
          setDone(outcome.received);
          return;
        case 'fields':
          setErrors(outcome.errors);
          return;
        case 'problem': {
          const { error } = outcome;
          if (error.kind === 'network') {
            setNotice({ type: 'warning', message: t('purchase_order.receive_page.offline') });
          } else if (error.code === 'purchase_order_not_receivable') {
            refetch(); // it filled up or changed state meanwhile: show it as it is now
            setNotice({
              type: 'warning',
              message: t(error.messageKey, error.params),
              description: t('purchase_order.receive_page.not_receivable'),
            });
          } else {
            // receive_by_approver (the separation rule) and every other refusal: a page notice.
            setNotice({ type: 'error', message: t(error.messageKey, error.params) });
          }
          return;
        }
        case 'failed':
          reportError(outcome.error);
      }
    });
  };
  const fieldError = (field: 'site_id' | 'note') => {
    const found = errors.find((e) => e.line_id === null && e.field === field);
    return found === undefined ? undefined : t(found.message_key, found.params);
  };

  return (
    <Flex vertical gap={12} data-testid="receive-order">
      <BackLink />
      <Flex vertical gap={0}>
        <Typography.Title level={3} style={{ margin: 0 }}>
          <span dir="ltr">{order.display_id}</span>
        </Typography.Title>
        <Typography.Text type="secondary">
          <bdi>{order.title}</bdi>
        </Typography.Text>
      </Flex>
      {notice !== null && (
        <Alert
          type={notice.type}
          showIcon
          message={notice.message}
          description={notice.description}
          data-testid="receive-notice"
        />
      )}
      {waiting.length === 0 ? (
        <Alert
          type="info"
          showIcon
          message={t('purchase_order.receive_page.nothing_open')}
          data-testid="receive-nothing-open"
        />
      ) : (
        <>
          {waiting.map((line) => (
            <ReceiveLineCard
              key={line.id}
              line={line}
              state={stateOf(line)}
              errors={errors.filter((e) => e.line_id === line.id)}
              onChange={(next) => {
                setChoices((all) => ({ ...all, [line.id]: next }));
              }}
            />
          ))}
          <Form layout="vertical" component="div">
            <Form.Item
              label={t('purchase_order.receive.site')}
              validateStatus={fieldError('site_id') === undefined ? undefined : 'error'}
              help={fieldError('site_id')}
            >
              <Select
                size="large"
                allowClear
                showSearch
                optionFilterProp="label"
                aria-label={t('purchase_order.receive.site')}
                value={siteId ?? undefined}
                onChange={(value: string | undefined) => {
                  setSite(value ?? null);
                }}
                options={(sites.data ?? []).map((s) => ({ value: s.id, label: s.name }))}
                data-testid="receive-site"
              />
            </Form.Item>
            <Form.Item
              label={t('purchase_order.receive.note')}
              validateStatus={fieldError('note') === undefined ? undefined : 'error'}
              help={fieldError('note')}
            >
              <Input.TextArea
                rows={2}
                aria-label={t('purchase_order.receive.note')}
                count={lengthLimit(2000)}
                value={note}
                onChange={(event) => {
                  setNote(event.target.value);
                }}
                data-testid="receive-note"
              />
            </Form.Item>
          </Form>
          {/* Kept in reach of the thumb while scrolling a long delivery. */}
          <div
            style={{
              position: 'sticky',
              insetBlockEnd: 0,
              paddingBlock: 12,
              background: token.colorBgLayout,
            }}
          >
            <Button
              type="primary"
              size="large"
              block
              disabled={total === 0}
              loading={delivery.pending}
              onClick={submit}
              data-testid="receive-submit"
            >
              {t('purchase_order.receive_page.submit', { count: total })}
            </Button>
          </div>
        </>
      )}
    </Flex>
  );
}
