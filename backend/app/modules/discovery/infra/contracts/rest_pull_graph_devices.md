# Contract: REST pull on the documented Graph device-list shape (WP-065 I3)

**Status: documented shape, not a recording** (D-243). The bank has not named its
endpoint-management product (D-233), so the generic REST pull is built and tested on a public,
documented API shape: Microsoft Graph's Intune device list. Fixtures:
`app/modules/discovery/tests/fixtures/rest_pull/` (our own data). REQ-INT-074 and REQ-DSC-013
stay partly done (`plans/unverified-integrations.txt`) until real scrubbed samples pass this
contract test as `recorded_*.json`.

Public sources (read for the shape; nothing copied):
- the device list: learn.microsoft.com/graph/api/intune-devices-manageddevice-list
- paging: learn.microsoft.com/graph/paging
- throttling and Retry-After: learn.microsoft.com/graph/throttling
- the token: OAuth 2.0 client credentials, RFC 6749 §4.4

## What the pull relies on

| Part | Shape relied on | If different |
|---|---|---|
| Token | `POST token_url`, form body `grant_type=client_credentials`, `client_id`, `client_secret`, `scope`; answer JSON with `access_token` (string), `token_type` "Bearer" (case-insensitive, default Bearer) | `import_rest_token_invalid`; 400/401 → `import_rest_token_refused` |
| Page | a JSON object; records at `items_path` (default `["value"]`), a list of objects | `import_rest_not_json`, `import_rest_items_missing` |
| Paging | the next page's full address at `next_link_path` (default `["@odata.nextLink"]`), same origin; absent on the last page | `import_rest_next_link_invalid` / `_origin` / `_loop` |
| Auth | `Authorization: Bearer <token>` (or `X-API-Key` for a key) | a 401 → one token refresh (OAuth only), then `import_rest_unauthorized` |
| Throttling | 429 or 503 with `Retry-After` in seconds (or an HTTP date) | waits ≤ 30 s, 3 times a page, then `import_rest_rate_limited` |
| Records | flat fields read by name; nested objects as `a.b`, lists as JSON text | unknown fields ignored; a field the mapping needs and the page lacks is empty |

Fields the demo mapping reads (by name, from the documented resource): `id`, `deviceName`,
`serialNumber`, `manufacturer`, `model`, `operatingSystem`, `osVersion`, `wiFiMacAddress`,
`ethernetMacAddress`, `userPrincipalName`, `lastSyncDateTime`, `complianceState`.

## Bounds (lane B's I3 review)

4 MiB a page, 25 MiB a run, 200 pages, 10 minutes with waits, JSON depth 32, 200 columns of at
most 200 characters, `core.MAX_ROWS` rows. Query options in the stored address: `$select`,
`$filter`, `$top` (1–1000), `$orderby`, `$count` only.
