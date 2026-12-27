### 2026-12-28 — WP-065 B9: disposal approval (lane B)

**Scope.** D-232 (BID-053, REQ-AST-064): where the tenant asks for it, disposing of an asset is
request → approve or reject → dispose, on the shared approval engine (ADR-060). Lane A owns the
assets module and approved the plan before any code, with eight conditions (all met below).
Draft only: nothing is marked ready or queued before 9 Jan (the 3–8 Jan freeze).

**Built.**
- The setting on `asset_settings`: off (default: today's one step), all assets, or listed
  product types with their subtypes (the type tree, resolved at request time); stages of people,
  groups and roles (any/all/majority, up to 5); the cost-centre owner as an optional first stage.
- `asset_disposal_requests` (placeholder migration 0299, RLS forced, one open request per asset)
  and `service/disposal_requests.py`: raise (`assets.manage` only; the disposal's own checks and
  guards now), withdraw (pending or approved), decided by the engine's event, complete (a person
  presses Dispose; values locked; guards re-checked; an approval stands if the setting changed
  since, audited), void when the asset is disposed another way, trashed or restored.
- Money policy (kind `asset_disposal`): the requester never approves, directly, through a group or
  a delegate; a stage only they could decide goes to the approval administrators (D-223).
- One check on every way into a disposed state: `move_asset` (the move endpoint, bulk, audit
  fixes, set_holder, dispose and its components: one approval covers them), the overdue rule
  (skipped, `approval_required`) and `move_quietly`. A PATCH can't set a state (422).
- The asset page: "Request disposal" from the start where approval applies (`approval_required`
  on the card's GET), the request card with the stages and Approve/Reject, Withdraw and Dispose,
  live on every vote; Admin › Assets › Disposal approval; the approvals inbox row with its icon.
  The PO approval stepper and stage editor were extracted to share them.
- Labels in en/ar/ur; audit actions; events on the asset's channel (IDs, status, version).

**Tests.** DB: RLS, outbox, the setting off and per type (a child type inherits), a refusal on
every route, self-approval refused directly and through a group, the administrator fallback,
locked values, withdraw (audited when approved), guards, components, void, the card before any
request; the migration up/down/up and its refused downgrade; the existing asset and PO approval
suites. Unit: the domain (26). Vitest: the dialog, the card, the setting, the inbox row.

**Open.** Haider's three questions (who approves; approval disposes by itself or not; an amount
threshold): built as recommended (lane A agreed). Follow-ups in work_items: the engine to carry
the final decider in its decided event, and to write the kind's own refusal audit action.
Lane C: the history wording; a native check of the Arabic and Urdu.
