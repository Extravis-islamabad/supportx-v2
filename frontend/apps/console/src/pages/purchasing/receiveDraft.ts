import { useState } from 'react';

import {
  ApiError,
  useReceiveGoods,
  type FieldError,
  type GoodsReceiptInput,
  type GoodsReceived,
  type PurchaseOrderLine,
} from '@supportx/api-client';

/**
 * One delivery's draft, shared by the order's Receive goods dialog (WP-065 B3-2) and the
 * phone-first receiving page (Annexure B item 22), so both send the same body, read the same
 * errors back onto the same lines and keep one Idempotency-Key per delivery. No screen here: the
 * dialog keeps its antd form, the page its steppers and scan slots (lane B 12-21: factor the
 * draft, never change the dialog's behaviour).
 */

export type ReceiptLineInput = GoodsReceiptInput['lines'][number];

/** What one line of the delivery holds: how many came, and the serials read off the boxes. */
export interface LineChoice {
  quantity: number | null;
  serials: readonly string[];
}

/** The rest of the delivery: where it came in, and a note. */
export interface ReceiptExtras {
  site_id: string | null;
  note: string;
}

/** A built delivery: the lines sent, in the order the server numbers them (`lines.N`), and the body. */
export interface BuiltReceipt {
  sent: ReceiptLineInput[];
  body: GoodsReceiptInput;
}

/**
 * What receiving needs of an order's line: the purchase order's own line (the dialog) and the
 * receive-only read's line (the phone page, WP-065 B3-3) both have it.
 */
export type ReceiptLine = Pick<
  PurchaseOrderLine,
  'id' | 'kind' | 'item_text' | 'quantity' | 'received_quantity' | 'makes_records'
>;

/** Still to come on a line (open = quantity − received; never below 0, as the server says). */
export const openQuantity = (line: ReceiptLine): number =>
  Math.max(line.quantity - line.received_quantity, 0);

/** The order's lines that still have something to come, in their order. */
export const waitingLines = <L extends ReceiptLine>(lines: readonly L[]): L[] =>
  lines.filter((l) => openQuantity(l) > 0);

/** Serials typed one per row (the dialog's text box), trimmed, blank rows dropped. */
export const splitSerials = (text: string | undefined): string[] =>
  cleanSerials((text ?? '').split('\n'));

/** Serials as sent: trimmed, blank ones dropped (an unfilled scan slot is no serial). */
export const cleanSerials = (serials: readonly string[]): string[] =>
  serials.map((s) => s.trim()).filter(Boolean);

/**
 * The POST body for a delivery: every waiting line with a quantity above 0, its serials, the
 * site (null lets the server use the order's delivery site) and the note (blank is none). Null
 * when no line has anything: the screen says `errors.field.receipt_no_lines` without sending.
 */
export function buildReceipt<L extends ReceiptLine>(
  waiting: readonly L[],
  choiceOf: (line: L) => LineChoice | undefined,
  extras: ReceiptExtras,
): BuiltReceipt | null {
  const sent = waiting
    .map((line) => ({ line, value: choiceOf(line) }))
    .filter(({ value }) => value !== undefined && (value.quantity ?? 0) > 0)
    .map(({ line, value }) => ({
      line_id: line.id,
      quantity: value?.quantity ?? 0,
      serials: cleanSerials(value?.serials ?? []),
    }));
  if (sent.length === 0) return null;
  return {
    sent,
    body: { lines: sent, site_id: extras.site_id ?? null, note: extras.note.trim() || null },
  };
}

/** What the person chose for one line of this delivery. */
export interface LineState {
  included: boolean;
  quantity: number;
  /** Serial slots in unit order; '' is a slot left empty (cleared, or not yet scanned). */
  serials: readonly string[];
}

/** A line's state before anyone touched it: in the delivery, everything still to come, no serials. */
export const freshLine = (line: ReceiptLine): LineState => ({
  included: true,
  quantity: openQuantity(line),
  serials: [],
});

/**
 * Put a scanned serial in the next empty slot, up to the chosen quantity ("scan next", Annexure
 * B item 22): a run of scans fills the units in order. A serial already on the line is refused
 * (the server would refuse it too: receipt_serial_repeated, case-insensitive), as is one more
 * than the units received (receipt_serials_more_than_units).
 */
export function placeSerial(
  state: LineState,
  code: string,
): { serials: string[] } | { refused: 'repeated' | 'full' } {
  const slots = state.serials.slice(0, state.quantity);
  const lower = code.toLocaleLowerCase();
  if (slots.some((s) => s.trim().toLocaleLowerCase() === lower)) return { refused: 'repeated' };
  const hole = slots.findIndex((s) => s.trim() === '');
  const at = hole === -1 ? slots.length : hole;
  if (at >= state.quantity) return { refused: 'full' };
  const next = [...slots];
  next[at] = code;
  return { serials: next };
}

/** A 422 field error placed on the screen: on a line (its quantity or serials), or the site/note. */
export type ReceiveFieldError = {
  message_key: string;
  params: FieldError['params'];
} & (
  { line_id: string; field: 'quantity' | 'serials' } | { line_id: null; field: 'site_id' | 'note' }
);

/**
 * Where each 422 error goes: `lines.N.<field>` → the N-th line sent (serials, else its
 * quantity); `site_id` and `note` to themselves; anything else to the note, so it is never lost.
 */
export function receiveFieldErrors(
  errors: readonly FieldError[],
  sent: readonly ReceiptLineInput[],
): ReceiveFieldError[] {
  return errors.map((f) => {
    const match = /^(?:body\.)?lines\.(\d+)\.(\w+)$/.exec(f.field);
    const row = match ? sent[Number(match[1])] : undefined;
    const base = { message_key: f.message_key, params: f.params };
    if (row === undefined) {
      const name = f.field.replace(/^body\./, '');
      return {
        ...base,
        line_id: null,
        field: name === 'site_id' || name === 'note' ? name : 'note',
      };
    }
    return {
      ...base,
      line_id: row.line_id,
      field: match?.[2] === 'serials' ? 'serials' : 'quantity',
    };
  });
}

/** How a send ended: received, errors for the fields, a refusal for the page, or a fault. */
export type ReceiveOutcome =
  | { kind: 'received'; received: GoodsReceived }
  | { kind: 'fields'; errors: ReceiveFieldError[] }
  | { kind: 'problem'; error: ApiError }
  | { kind: 'failed'; error: unknown };

/**
 * Send deliveries for one order. One Idempotency-Key per delivery the person means: every send
 * until one succeeds reuses it (a double tap, a retry after the network dropped or after fixing a
 * line), so the goods are never taken in twice; a received delivery starts a fresh key for the
 * next (API: Idempotency-Key required, one per delivery).
 */
export function useReceiveDelivery(orderId: string) {
  const receive = useReceiveGoods(orderId);
  const [key, setKey] = useState(() => crypto.randomUUID());
  const send = async ({ sent, body }: BuiltReceipt): Promise<ReceiveOutcome> => {
    try {
      const received = await receive.mutateAsync({ key, body });
      setKey(crypto.randomUUID());
      return { kind: 'received', received };
    } catch (error: unknown) {
      if (error instanceof ApiError && error.fieldErrors.length > 0) {
        return { kind: 'fields', errors: receiveFieldErrors(error.fieldErrors, sent) };
      }
      if (error instanceof ApiError) return { kind: 'problem', error };
      return { kind: 'failed', error };
    }
  };
  return { send, key, pending: receive.isPending };
}
