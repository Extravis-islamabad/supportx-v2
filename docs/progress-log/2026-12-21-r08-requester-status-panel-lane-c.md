### 2026-12-21 — R-08: where a request stands, for its requester (D-241, lane C)

Haider's 12-17 UI ticket R-08 and his answers (D-241).

- **Server:**
  - `work_items/service/portal_panel.py` computes "Where it stands" from the record:
    - priority, the due time, and `late` (past due and still open);
    - the technician's and on-behalf person's names via `user_names` (masked where the session
      masks names);
    - the group's and the site's names via organization's read-only lookups;
    - when it was raised.
  - `PortalPanelOut` is added as `panel` on the portal incident and service-request detail
    responses only, never on the list's cards.
  - D-241: `_shape` always sends the due time (it used to depend on the tenant's portal switch).
- **Portal:**
  - Both record pages take the console's two columns: the request, and a `StatusPanel` beside
    it (first on a phone), with every row shown and names only.
  - Past due while open, it reads "Taking longer than expected" with the original date, never an
    overdue duration.
  - The header's own "Expected by" line goes (the panel says it, including late).
- **Decision:** `docs/decisions/D-241.md`. Whether the two now-ineffective portal switches leave
  the settings page is Haider's call: a separate commit, droppable.
- **Tests:**
  - DB: due time always (switch off and on), the incident panel (names, no contact, late), the
    service request's panel with "raised for", no panel on the lists;
  - Vitest: the panel's rows, past-due wording, "Not assigned yet";
  - labels en/ar/ur.
