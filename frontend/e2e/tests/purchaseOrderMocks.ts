import type { Page, Route } from '@playwright/test';

// VMQA-61/62 screens of the visual matrix: a purchase order answered in the browser, made-up
// data only (the showcase seeds no orders; lane C, 12-25). Nothing is created, approved or
// received on any server. Shaped as the API's schema (PurchaseOrderOut, OrderApprovalOut,
// OrderInvoicesOut); a field the page doesn't read is left at its plain value.

export const PO = {
  order: '0190e2e0-0000-7000-8000-00000000b501',
  vendor: '0190e2e0-0000-7000-8000-00000000b502',
  requester: '0190e2e0-0000-7000-8000-00000000b503',
  approver: '0190e2e0-0000-7000-8000-00000000b504',
  product: '0190e2e0-0000-7000-8000-00000000b505',
  title: '0190e2e0-0000-7000-8000-00000000b506',
  lineFree: '0190e2e0-0000-7000-8000-00000000b511',
  lineAsset: '0190e2e0-0000-7000-8000-00000000b512',
  lineSoftware: '0190e2e0-0000-7000-8000-00000000b513',
} as const;

export const PO_PATH = `/purchasing/orders/${PO.order}`;

type Status = 'draft' | 'approved' | 'ordered';

const ACTIONS = ['submit', 'withdraw', 'reopen', 'mark_ordered', 'close', 'cancel'] as const;
const ALLOWED: Record<Status, readonly string[]> = {
  draft: ['submit', 'cancel'],
  approved: ['mark_ordered', 'cancel'],
  ordered: ['close', 'cancel'],
};

const ref = (label: string) => ({ label, restricted: false, gone: false });

function order(status: Status) {
  const created = '2026-12-22T09:30:00Z';
  return {
    id: PO.order,
    display_id: 'PO-2026-0142',
    title: 'Branch laptops and Office licences',
    status,
    vendor_id: PO.vendor,
    contract_id: null,
    requester_id: PO.requester,
    cost_centre: null,
    cost_centre_id: null,
    deliver_site_id: null,
    deliver_note: null,
    needed_by: '2027-01-06',
    currency: 'USD',
    tax_rate: null,
    notes: null,
    status_changed_at: created,
    created_at: created,
    created_by: PO.requester,
    updated_at: created,
    deleted_at: null,
    version: 3,
    line_count: 3,
    subtotal: '4560',
    tax_amount: '0',
    total: '4560',
    names: { [PO.vendor]: ref('Dell Technologies'), [PO.requester]: ref('Sana Malik') },
    actions: ACTIONS.map((action) => ({
      action,
      allowed: ALLOWED[status].includes(action),
      reason: null,
    })),
    lines: [
      {
        id: PO.lineFree,
        position: 1,
        kind: 'asset',
        item_text: 'Latitude 7440 laptop, 16 GB, 512 GB SSD',
        product_id: null, // free text: receiving makes no asset (VMQA-62)
        quantity: 2,
        received_quantity: 0,
        unit_cost: '1150',
        line_total: '2300',
        makes_records: false,
      },
      {
        id: PO.lineAsset,
        position: 2,
        kind: 'asset',
        item_text: 'Latitude 5450 laptop',
        product_id: PO.product,
        quantity: 1,
        received_quantity: 0,
        unit_cost: '1000',
        line_total: '1000',
        makes_records: true,
      },
      {
        id: PO.lineSoftware,
        position: 3,
        kind: 'software',
        item_text: 'Office 2024 Standard',
        product_id: PO.title,
        quantity: 3,
        received_quantity: 0,
        unit_cost: '420',
        line_total: '1260',
        makes_records: true,
      },
    ],
  };
}

const APPROVAL = {
  round: 1,
  stages: [
    {
      number: 1,
      rule: 'any',
      state: 'approved',
      approvers: [
        {
          person_id: PO.approver,
          on_behalf_of_id: null,
          state: 'approved',
          decided_at: '2026-12-22T11:05:00Z',
        },
      ],
    },
  ],
  mine: null,
  names: { [PO.approver]: 'Omar Farooq' }, // OrderApprovalOut: plain names by person ID
};

const INVOICES = { invoices: [], invoiced_total: '0', outstanding: '4560', currency: 'USD' };

// The catalogue products the line dialog's picker lists (VMQA-62 A): made-up, as AssetProductOut.
const PRODUCTS = {
  items: [
    {
      id: PO.product,
      name: 'Latitude 5450 laptop',
      manufacturer: 'Dell',
      hide_from_purchase_orders: false,
    },
    {
      id: '0190e2e0-0000-7000-8000-00000000b507',
      name: 'Latitude 7440 laptop',
      manufacturer: 'Dell',
      hide_from_purchase_orders: false,
    },
    {
      id: '0190e2e0-0000-7000-8000-00000000b508',
      name: 'UltraSharp U2724D monitor',
      manufacturer: 'Dell',
      hide_from_purchase_orders: false,
    },
  ],
  next_cursor: null,
  has_more: false,
  estimated_total: 3,
};

/** Answer the order's reads in the browser, in `status`; everything else goes to the server. */
export async function mockPurchaseOrder(page: Page, status: Status): Promise<void> {
  const base = `**/api/v1/procurement/purchase-orders/${PO.order}`;
  const json = (body: unknown) => (route: Route) =>
    route.request().method() === 'GET' ? route.fulfill({ json: body }) : route.continue();
  await page.route(base, json(order(status)));
  await page.route(`${base}/approval`, json(APPROVAL));
  await page.route(`${base}/receipts`, json([]));
  await page.route(`${base}/invoices`, json(INVOICES));
  await page.route('**/api/v1/assets/products**', json(PRODUCTS));
}
