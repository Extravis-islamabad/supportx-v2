### 2026-12-29 — PO-PRODUCT-CHECK: a purchase order line's product checked at save (lane B)

**Scope.** The coordinator's PO-PRODUCT-CHECK (12-25, merged by 30 Jan): a PO line accepted any
product_id at save, so a wrong one surfaced only at receiving, when the line could no longer be
received. Procurement half here; lane A registers the assets and software checks in their own PR
(shape agreed 12-29, rule 8), and until then the port is a no-op.

**Built.**
- `register_product_check(kind, check)` beside the receivers (asset, consumable, software): a
  check returns which of the given IDs exist, are visible to the reader and usable on a PO.
- Creating an order, adding a line and changing one check only the products that are new or
  changed on the line (an unchanged one still saves after it is hidden or retired), once per kind
  per save, batched; an unknown one is a 422 on that line (`purchase_order_product_unknown`). A
  service line can't name a product (`purchase_order_service_no_product`). No check registered:
  saves as before.

**Tests.** Unit: which products a save checks. DB: an unknown product refused on its line with
nothing saved; an unchanged one kept; each kind's check called once with only new or changed IDs;
no check registered; a service line.
