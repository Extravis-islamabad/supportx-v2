# REST pull fixtures: documented shape, not a recording

Our own made-up data written to the publicly documented shape of Microsoft Graph's Intune device
list (`GET /deviceManagement/managedDevices`), its paging (`@odata.nextLink`), its error body and
the OAuth 2.0 client-credentials token answer (RFC 6749 §4.4). No response here was recorded from
a real tenant (D-243): the hosts are `*.example.test`, the tokens say "for-tests", the MAC addresses
are from the documentation range 00-00-5E-00-53-xx (RFC 7042) and the serials start "FAKE-".

When the bank sends real (scrubbed) samples, they go beside these as `recorded_*.json` and the
contract test runs on them too; until then REQ-INT-074 and REQ-DSC-013 stay partly done.
The contract: `app/modules/discovery/infra/contracts/rest_pull_graph_devices.md`.
