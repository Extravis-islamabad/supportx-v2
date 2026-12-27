### 2026-12-14 — WP-047b S3: business and technical catalogue views (lane A)

REQ-CAT-029; migration **0249** (the coordinator's number, re-pointed to main's head at its
turn). Lane B blocks the cmdb and visibility parts, lane C reviews the UI.

- **An item's business service:** `catalog_items.business_service_id`, a CI of cmdb's with no
  cross-module foreign key (§6.1). On save it must be a business service (the built-in type or
  one below it) the editor may see, through cmdb's new public `business_service_ids` (in
  `service/refs.py`, beside `visible_ci_ids`, lane B's shape); a newly set or changed one also
  follows the pickers' end-of-life rule (`can_link`); a saved one stays valid when it later goes
  end of life. A hidden CI, another tenant's, a removed one and another type are one refusal
  (`not_a_business_service`), never named.
- **Technical view (console, staff):** `GET /catalog/technical-view`: every published item,
  technician-only ones too, with its business service as the reader may see it (AC1, AC2);
  `GET /catalog/business-services/{id}/cis`: the service's CIs one level through cmdb's
  `impact_of`, hidden ones counted only, capped at 20. The console's Technical catalogue page
  (`/requests/catalog`, from the requests list) shows both, live on the catalogue broadcast. The
  item editor picks the service from cmdb's picker, filtered to business services, shown by
  name.
- **Business view (portal):** unchanged; the item read clears `business_service_id` for anyone
  but staff, and both new routes are 404 to requesters.

**Tests:** DB (the service saved and named, the portal never sees it, a non-service or another
tenant's or unknown CI refused, a hidden service refused for an editor without CMDB access, an
end-of-life one refused when newly set and kept when saved); console (the technical view, the
catalogue and request suites); labels in English, Arabic and Urdu.
