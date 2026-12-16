### 2026-12-16 — WP-065 L2, software licences with sealed keys (lane A)

**Built.**
- **Migration 0254:** licence types and licences. RLS is forced and keys are same-tenant. A check keeps stored keys in the cipher's text form, never plain. The downgrade is refused while any tenant holds a licence.
- **Licence types:** Appendix A's 11 built-in types are seeded on first use; admins add their own. A built-in type, or one in use, is never removed (REQ-SAM-009 AC3).
- **Licences:** LIC-n, standard or upgrade (an upgrade names the licence it upgrades). Quantity, renewal, dates and the purchase cost (D-164).
- **Links, each checked through its owner's port:** vendor, site, department, owner, purchase order line and contract. A software line must be for this title, and must name a title at all, and it fills the purchase order. A title change re-checks the line kept (lane B's review).
- **Keys (REQ-SAM-011):** sealed with the tenant's data keys (ADR-050). They are returned only by the reveal, which needs `software.reveal_keys` and a recent sign-in, is audited (refusals and stale attempts too) and is never cached.
- **Locks:** every write locks its row, and what it names is read FOR SHARE.
- **The console:** the licences tab as the design target, with only the cards and columns L2 fills truthfully. The list names the title, vendor and order through the ports, so it needs no request per row. The licence dialog has a server-searched title and PO picker; the reveal shows the keys once.

**Tests.**
- Domain: 6. Live routes: 3.
- DB API: 8 (types, keys sealed and count-only and never in events or history, reveal with right, recent sign-in and audit, upgrades, PO lines through the port, D-164, concurrency, RLS on both tables).
- The migration: up, down, up, refused. The models-match guard.
- Vitest: 3 for licences, plus L1's 5 adjusted for the new first tab.
- The e2e journey `software-licences.spec.ts`: add with a key, masked in the list, revealed once.

**Not in this slice.**
- The licence types admin screen (the API is there; the built-in types cover the demo).
- The cost centre's default from the PO, after lane B's 0271 (the licence's own cost centre is settable through organisation's port, and a cost centre a licence names can't be removed).
- Installed counts and compliance (L4, L5).
