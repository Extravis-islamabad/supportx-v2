# ADR-060: Approvals for other records

- **Status:** Accepted by Haider through the coordinator (2026-12-15); lane B builds; lane A,
  the approval engine's owner, blocks the PR (its review of #963 is in §1, §2, §3, §5 to §7)
- **Deciders:** Haider (Product Owner), through the coordinator (2026-12-15)
- **Related:** D-228 (PO approvals with limits), D-232 (disposal approval), D-216 / D-223
  (self-approval), REQ-SR-021..028 (the engine), CLAUDE.md rules 5b, 5c and 5e

## Context

- The approval engine lives in `work_items`. Its rows (`work_item_approvals`) carry a foreign key
  to a work item, and its services (stages, rules any/all/majority, the inbox, mail replies,
  delegation, reminders, the tie chair, self-approval, audit) take a work item.
- WP-065 needs approvals on records that aren't work items: purchase orders (procurement, with
  limits by amount) and asset disposals (assets). A second engine per module would split the
  approvers' inbox, the mail replies and the audit, and drift.
- Modules never import each other's internals (rule 5e), so the other modules need a public port.

## Decision

1. **One engine, more subjects.** `work_items` keeps the engine and offers a public port:
   - `approvals.request(session, by, subject: ApprovalSubject, stages: list[StageSpec]) -> id`,
     where `ApprovalSubject(kind, id, title, display_id, requester_id, for_id)` (the own side:
     who raised it and, where the kind has one, whom it is for; both stored on every row, as the
     engine needs them to enforce D-216 and §5; lane A's review) and
     `StageSpec(approvers: named people or a role/group, rule any/all/majority)`;
   - `approvals.cancel(session, by, subject)` (the subject was withdrawn or deleted);
   - `approvals.state_of(session, subjects) -> state per subject` (pending, approved, rejected).
   The owning module decides who must approve (procurement turns an amount into stages by its
   limits; assets uses the disposal settings); the engine runs the stages.
2. **Rows.** `work_item_approvals` gains `subject_kind` (default `work_item`) and `subject_id`;
   `work_item_id` becomes nullable, with a check that a `work_item` row has it and any other kind
   doesn't. Expand only: existing rows are `work_item` with `subject_id = work_item_id` (a data
   step per tenant with `app.tenant_id`, migration 0259), with an index on
   (tenant_id, subject_kind, subject_id). Contract (dropping nothing) later.
   Kinds are codes (`purchase_order`, `asset_disposal`), each registered by its module.
3. **Decisions return by event.** When a subject's approval completes (approved, rejected,
   cancelled), the engine writes `work_items.approval.decided` (subject kind and ID, the outcome,
   the round, `decided_by`: the person whose vote completed it, null when no vote did, e.g. a
   cancel; and its own event ID for idempotent consumers) to the outbox in the deciding
   transaction; the owning module consumes it
   idempotently and moves its record. No call back into another module's internals.
4. **The same for every kind:** the approvals inbox and its counts, mail replies (D-128 links),
   delegation, reminders and expiry, the tie chair, no self-approval (D-216/D-223: the requester
   or anyone acting for them can't approve; for money kinds always, see 5), comments, history and audit. What is NOT offered
   for other kinds: workflow-driven approvals, change boards, re-approval on edit and approver
   changes mid-stage (work-item features; a later ADR may extend them).
5. **A policy per subject kind** (Haider, 2026-12-15). Each kind registers its policy with the
   engine. Money kinds (`purchase_order`, `asset_disposal`) **never allow self-approval**: the
   requester, or anyone deciding for them, can't approve, directly or as a member of an approver
   group, whatever any "self-approval allowed" setting says (D-223's flag is for catalogue items
   only). The engine refuses such a decision (audited like D-216), leaves the step open for the
   others, and a step whose only approver is the requester escalates by D-223's team lead /
   admin fallback (the lead is not the own side). A money approval is never approved
   automatically. **The engine enforces this, never the caller** (lane A's review):
   - money-kind rows are created with `self_approval = false`, whatever is passed;
   - `approvals.decide` reads the kind's policy **before** its `blocked_for_self` check and
     refuses an own-side decider, whatever the row's `self_approval` says, with a per-kind
     refusal audit action;
   - the own-group refusal applies both when a stage opens and at the decision;
   - "anyone deciding for them" is the **actual decider**, delegates included, and the mail reply
     and the approval link get the same check as the inbox (a test per path);
   - deciding is always the one `approvals.decide`, for every kind: only opening and
     progressing stages take the narrow path, and `request_stages` never handles
     non-work-item rows.
   The tie chair is unchanged (by rule, stage and branch).
6. **An approval summary per subject kind** (the coordinator, 2026-12-15, for the approvals inbox
   lane C is rebuilding). Each module registers a summary port for its kinds:
   `summaries(session, viewer, subject_ids) -> ApprovalSummary(title, icon, amount, link,
   lines)`, with at most two type-specific lines (a PO: its vendor and delivery date). The
   `amount` is what the approver decides on: shown to the approver of that pending row (D-184:
   an approver sees the estimate they approve) and otherwise only to those with the kind's cost
   right (D-164); never to anyone else. An approver keeps seeing the amount on the rows they
   decided. The inbox stays one generic endpoint that calls the ports;
   without a registered port it falls back to the title and display ID stored on the row.
7. **No bulk approve for money kinds in V1.** Bulk approve (and reject) skips money kinds with a
   per-item code saying why; each PO or disposal is decided on its own, with its amount in view.
8. **Visibility stays with the subject's module.** The inbox lists an approver's pending rows of
   every kind; for a non-work-item row it shows the subject's title and display ID stored on the
   row at request time and links to the subject's own page, where that module checks who may see
   it. Deciding needs only being the approver (as today); reading the full subject needs the
   module's own right.
9. **Realtime:** the inbox and counts update live for every kind (the existing approvals
   channel); the subject's page updates from its own module's event (rule 5c).

## Wiring note (2026-12-21, WP-065 B2; the coordinator's approval)

§1 has the owning module call `work_items`' port. Procurement can't import `work_items`: it would
be a cycle at import (`work_items` → `assets` → `procurement`). So the direction is inverted; the
decision itself is unchanged:

- procurement defines its own neutral shapes and an `ApprovalEngine` (request, cancel,
  approvers_of, register_kind) in `procurement/service/approvals_port.py`;
- `work_items` registers ONE engine with procurement at import
  (`work_items/service/procurement_port.py` maps the shapes to its ApprovalSubject, StageSpec,
  SubjectPolicy and ApprovalSummary), and procurement then registers its `purchase_order` kind
  through it;
- decisions still come back by `work_items.approval.decided`, consumed by its type string
  (§3), so procurement never imports `work_items`.

**No engine registered fails closed:** a submit that needs approval is refused
(`approvals_unavailable`), and receiving's separation check refuses too (`receiving_unavailable`).
Nothing is approved because the engine wasn't there. A fresh-interpreter test checks the API app
has the engine and the kind registered. A module that later needs the engine and is imported
by `work_items` follows the same pattern.

## Consequences

- Positive: one inbox, one set of rules and one audit for every approval; procurement and assets
  stay thin; the existing work-item paths are untouched except for the new columns.
- Negative: a second, narrower code path inside `work_items` for non-work-item subjects, kept in
  step with the shared parts by tests that run each shared rule (self-approval, delegation, mail
  reply, reminder, tie) for both a work item and a test subject kind.
- Fallback (the coordinator): if the port isn't on main by about 30 Dec, B2 ships PO approval as
  one stage first and moves onto the port after.
