### 2026-12-30 — Ticket times behind contract service targets (B8, D-229; lane A)

**Why.** Haider's GO (28 Dec) on contract service targets in calendar hours: lane B measures each
ticket linked to a contract against the contract's targets, or its SLA policy where the contract
sets none (lane B's placeholder 9014). Procurement can't read work items, so lane A answers it
through a port (agreed with lane B, 29 Dec; rule 8). Stacked on #1141 (the contract links); its
PR follows #1141.

**Changed.**
- `ticket_times_for_contracts(session, contract_ids, *, since, until)` (work_items' public
  interface): each asked contract's live-linked tickets created in `[since, until)`, every type,
  with created, first-responded and resolved times, the status category, when it ended and
  whether it ended unresolved, both SLA states and both "ever breached" flags (a ticket met late
  ends as `met`, so the flag decides a miss). A cancel stamps no closed time, so a canceled ticket
  ended at its last status change; closing stamps the resolved time when it was unset, so equal
  resolved and closed times mean closed unresolved (a rejected request is one). Lane B judges an
  unresolved ending at its end time, others at the resolved time. Deleted, merged and converted
  tickets are left out; a ticket under two contracts is under both. Two fixed statements per
  chunk through the link index; tz-aware windows only.
- Procurement's `ticket_times_port.py`: the `TicketTimes` shape, the state codes and how they
  map, `register_ticket_times`, and the fail-closed read (`vendor_scorecard_unavailable`, never
  zero). work_items registers it at import. The error's label en/ar/ur, as #1135 words it.

**Tests.** DB: the shared ticket under both contracts, unlinked, deleted and merged left out, an
unknown contract answered empty, the late-met flag, the half-open window at its edges, a real
cancel, resolve-then-close and a rejected request ending as they should, another tenant reading
nothing, naive and empty windows refused (4); #1141's links 7. Error labels 9.
