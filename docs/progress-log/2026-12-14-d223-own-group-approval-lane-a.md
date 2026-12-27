### 2026-12-14 — D-223: no approving one's own request through one's group (lane A)

Haider's item 90 (D-223), extending D-216; migration **0244** (the coordinator's number); lane B
blocks the review.

- **Requests:** a group approver's members are candidates "via" the group. The requester or the
  person it is for, reached that way, is refused and audited
  (`service_request.approver_refused_own_group`); the group's other members decide. A group left
  with only them asks its lead, else the approval administrators, with the new reason
  `own_request_via_group`. Never approved automatically.
- **Changes and releases:** the same at level open (`own_group_only`, audited
  `<type>.approver_refused_own_group`, next to D-216's refusal), with the same lead step. At
  decision time a row the own side holds only through a group (from before D-223, or someone who
  joined the group while the level waited) is refused: 403 `approval_own_request`, audited by the
  decision route's refusal entry.
- **Self-approval allowed on a catalogue item (Haider's answer, 2026-12-15): the flag wins.**
  With the item's flag on, the own side approves directly or through their own group: a
  request's approvals open with the item's `self_approval` (condition 2 lifted there) and nobody
  is refused through the group. **Catalogue items only** (Haider, later 12-15): change and
  release levels keep the own-group refusal whatever their stage says (the switch is removed,
  the refusal unconditional); POs and disposals allow none (ADR-060). Every decision by the own
  side is audited `<type>.approval_self_approved` in `approvals.decide`, so every path tags it.
- **0244:** widens `work_item_approvals`' reason CHECK; the downgrade refuses while a row uses
  the code. No data step. `docs/decisions/D-223.md`; labels in English, Arabic and Urdu.

- **Follow-up (lane B's #964 note):** a delegate standing in for the requester is checked as
  themselves today; ADR-060's "actual decider" rule extends it when that engine work lands.

**Tests:** domain (7, with the flag keeping the requester), `tests/db/test_own_group_approval_api.py`
(7: refusal and audit, peers decide, lead, administrators, change level and decision time, and
the answer: through the group with the flag, and a direct self-approval, both audited), the approvals suites (102),
migrations and models match (24), work_items unit tests and labels (448), `tests/test_*.py` (1295).
