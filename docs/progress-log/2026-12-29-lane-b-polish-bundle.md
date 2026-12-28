### 2026-12-29 — Lane B polish bundle (after 9 Jan)

**Scope.** Small fixes from reviews, none of them on the 8 Jan demo's path (checked with the
coordinator: the demo order has no consumable line, and the demo sign-in page reads the same).

**Built.**
- Receive goods dialog (#1104, lane C's note): "Received at" is required only when this delivery
  takes a consumable in (its quantity above 0), as on the server; an asset-only delivery from a
  mixed order no longer asks for a site.
- Demo sign-in page (#1128, lanes A and C): the grey line's key is `dev_sign_in.note` (it is no
  longer a warning); "not available" says "Demo sign-in" and no longer shows a developer command
  (en/ar/ur).
- B5: the invoice-matching right's description says "entered or last changed", as the rule is
  (en/ar/ur).
- D-244 Arabic (lane C, #1083): "تُسلِّم أصلًا" (hands over an asset), not "تسلّم" (receives).
- CI (#864, lane C's note): the Playwright container's tenant-address check requires 127.0.0.1,
  where the dev servers listen since #1130; any other answer fails before the tests start.

**Tests.** Vitest: an asset-only delivery from a mixed order sends with no site. The rest is
labels (the labels package's tests) and a shell check (syntax; IPv4 accepted, IPv6 rejected).
