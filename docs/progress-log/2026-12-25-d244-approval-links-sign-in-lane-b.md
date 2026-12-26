### 2026-12-25 — D-244 approval links ask for sign-in (lane B)

**Scope.** D-244 (Haider, through the coordinator, 12-24 direction and 12-25 rulings): sign-in by
default for every e-mailed approval link; link-only only on a catalogue item an admin marks, and
only when it is low-risk. No migration (the flag sits in the item's approval JSON, next to D-223's
self-approval), so 0288 is free.

**Built.**
- `app/shared/action_links`: `sign_in_required(session, object_id)` decides per link; a link can't
  be issued for longer than 72 hours (`MAX_TTL`, `expiry()` refuses).
- `service_catalog`: `link_only` on the item's approval (kept only when true, survives a version);
  `link_only_refusals` (domain, pure) with one code per reason: not a service item, any fulfilment
  step (an asset handover or a task that may grant access), a workflow, any cost above zero,
  approvers who aren't each one person the requester doesn't choose. The save refuses, never
  silently unmarks. `link_only_allowed(session, item, version)` re-checks the request's version and
  the live item; the item view gives staff `link_only_refusals`.
- `work_items`: `ApprovalLinkHandler.sign_in_required` asks the catalogue for a service request,
  and says sign-in for everything else (POs, disposals, changes, incidents, anything missing).
  The service request approval mail carries `approval_note`, chosen by the same rule; change
  and incident approval mails say "after you sign in".
- Console: the item editor's "Allow link-only approval" switch (disabled with the reasons while the
  server would refuse it); D-132's switches removed from the request and portal settings pages.
- Labels en/ar/ur for the five refusals, the switch and the two mail lines (lane C reviews the
  wording). `docs/decisions/D-244.md` has the exact rule list.

**Lane C's review points (12-25), all taken:** the version and the live item both checked;
approvers one person; bundles refuse (lane C adds it in #981 when it rebases); one message per
reason; the save refuses rather than dropping the flag.

**Tests.** Domain: `test_link_only_domain.py` (4). DB: `tests/db/test_link_only_items.py` (the
refusals, a version round-trip, an edit refused while marked, a link ended by an item change on
the version and on the live row, the mail line), `test_public_links_api.py` now raises its link-only
requests from a marked item (the stand-in fixture is gone), `test_subject_approvals.py` (POs and
disposals always sign-in). Vitest: the editor switch (refused and saved). e2e:
`service-requests.spec.ts`'s link journey uses a marked item.
