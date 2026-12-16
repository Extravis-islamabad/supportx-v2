### 2026-12-16 — WP-065 L1, the software catalogue (lane A)

**Built.** Migration 0253 (software manufacturers, categories, types, titles and suite members;
RLS, same-tenant keys, a refused downgrade once a tenant holds a title). The `assets` module's
software service and `/api/v1/software` routes (titles with views and search; manufacturers with
merge and history; categories; built-in and own types), the `software.view`, `software.manage`
and `software.configure` rights, audit actions and events. A title's cost is money (D-164):
absent without `assets.view_financials`, refused on write. The `software_title_refs` port for
lane B's PO lines. Live: `assets.software_changed` on the tenant channel. The console's Software
page (Titles, Manufacturers, Categories, Types), labels in en, ar and ur.

**Tests.** Domain (8), live routes (2), DB API and RLS across the five tables (10), the
migration (up, down, up, refused), the Software page (5), the browser journey
`software-catalogue.spec.ts` (add, live on a second screen, make prohibited).

**Not in this slice.** The suite members screen (the API is there: PUT
`/software/titles/{id}/members`), the bulk type change job and rename routes for manufacturers,
categories and types; they come with L2.
