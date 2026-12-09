### 2026-12-09 — WP-056 S2 follow-ups (lane A)

No migration. Reviews: one review (lane B), per the coordinator.

- REQ-NTF-026 (lane B's #843 note): the group's Notifications section now says a subscription
  does not use the conditions of the organisation's notification rule (by design, AC1), and that
  each person is told only about records they may see. Labels in English, Arabic and Urdu.
- Condition 1 (coordinator, #843): a DB test now shows that a group subscriber who may not see
  the record gets nothing. Their delivery is suppressed `no_access`, through the same
  per-recipient access check every recipient passes.
- `docs/PROGRESS.md`: WP-056 S1 and S2 marked done, with their PRs; the follow-ups listed.
