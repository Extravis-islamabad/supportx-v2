import { Card, Flex, Input, Switch, Tag, Typography } from 'antd';
import { useState } from 'react';

import { QuantityStepper, ScanField, useLabel } from '@supportx/ui';

import { NoRecordsNote } from './NoRecordsNote';
import {
  openQuantity,
  placeSerial,
  type LineState,
  type ReceiptLine,
  type ReceiveFieldError,
} from './receiveDraft';

/**
 * One open line of the order as a card (Annexure B item 22): the item, what is still to come, a
 * thumb-sized stepper (1..open), and for an asset line its serials, typed or scanned (optional:
 * assets are made without them). Its 422 errors show on the card (`lines.N.*`).
 */
export function ReceiveLineCard({
  line,
  state,
  errors,
  onChange,
}: {
  line: ReceiptLine;
  state: LineState;
  errors: readonly ReceiveFieldError[];
  onChange: (next: LineState) => void;
}) {
  const t = useLabel();
  const [note, setNote] = useState<string | null>(null);
  const open = openQuantity(line);
  const slots = state.serials.slice(0, state.quantity);
  const filled = slots.filter((s) => s.trim() !== '').length;
  return (
    <Card size="small" data-testid="receive-line">
      <Flex vertical gap={12}>
        <Flex vertical gap={4}>
          <Flex gap={8} align="center" wrap>
            <Typography.Text strong>
              <bdi>{line.item_text}</bdi>
            </Typography.Text>
            <Tag>{t(`purchase_order_line_kind.${line.kind}`)}</Tag>
          </Flex>
          <Typography.Text type="secondary" data-testid="receive-line-open">
            {t('purchase_order.receive.open', { open, ordered: line.quantity })}
          </Typography.Text>
        </Flex>
        <NoRecordsNote line={line} />
        <Flex align="center" gap={8}>
          <Switch
            checked={state.included}
            aria-label={t('purchase_order.receive_page.in_delivery')}
            onChange={(included) => {
              onChange({ ...state, included });
            }}
            data-testid="receive-line-included"
          />
          <Typography.Text>{t('purchase_order.receive_page.in_delivery')}</Typography.Text>
        </Flex>
        {state.included && (
          <QuantityStepper
            value={state.quantity}
            min={1}
            max={open}
            name={t('purchase_order.receive.quantity')}
            onChange={(quantity) => {
              setNote(null);
              onChange({ ...state, quantity });
            }}
            testId="receive-quantity"
          />
        )}
        {state.included && line.kind === 'asset' && (
          <Flex vertical gap={8}>
            <Typography.Text type="secondary" data-testid="receive-serials-count">
              {t('purchase_order.receive_page.serials_count', {
                filled,
                total: state.quantity,
              })}
            </Typography.Text>
            <ScanField
              label={t('purchase_order.receive_page.serial_scan')}
              testId="receive-serial-scan"
              onScan={(code) => {
                const placed = placeSerial(state, code);
                if ('refused' in placed) {
                  setNote(
                    placed.refused === 'repeated'
                      ? t('purchase_order.receive_page.serial_repeated', { serial: code })
                      : t('purchase_order.receive_page.serials_full'),
                  );
                  return;
                }
                setNote(null);
                onChange({ ...state, serials: placed.serials });
              }}
            />
            {note !== null && (
              <Typography.Text type="warning" data-testid="receive-serial-note">
                {note}
              </Typography.Text>
            )}
            {slots.map((serial, index) => (
              <Input
                // Slots are positions (unit 1, unit 2 …): the index is their identity.
                key={index}
                size="large"
                dir="ltr"
                allowClear
                aria-label={t('purchase_order.receive_page.serial_slot', { n: index + 1 })}
                value={serial}
                onChange={(event) => {
                  const next = [...slots];
                  next[index] = event.target.value;
                  onChange({ ...state, serials: next });
                }}
                data-testid="receive-serial-slot"
              />
            ))}
          </Flex>
        )}
        {errors.map((error) => (
          <Typography.Text
            key={`${error.field}:${error.message_key}`}
            type="danger"
            role="alert"
            data-testid="receive-line-error"
          >
            {t(error.message_key, error.params)}
          </Typography.Text>
        ))}
      </Flex>
    </Card>
  );
}
