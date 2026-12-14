### 2026-12-13 — The release panel on the record pattern, and catalogue cards when raising a request (lane C)

QA 12-12 round 2 (R2-10, R2-7), after the POC freeze; a draft until the release is dispatched.

- **Release panel (R2-10):** the panel follows #914's pattern for incidents, requests and changes.
  - A first card shows the status as a tag (amber while approvals are pending, as the header's chip), the priority tag with the tenant's colours, a decided approval, and the service level ("No service level" is neutral).
  - Path, type and version read as chips with their icon. Risk is a tag with a shield, low green, as on changes (the header's risk chip now uses the same tone). The release manager and engineer get an avatar and their name from the roles view, and the requester an avatar.
  - The association counts read as chips. The Schedule card still shows only when something is planned (D-155).
  - Fields still change only through the Details and Roles tabs (REQ-REL-058 AC2).
- **Releases list:** priority uses the incident list's tag, so a tenant's own priority colours apply (lane A's #918 note).
- **Shared:** the staged status tones move to `staged/labels.ts` (`statusTone`), used by the change and release panels.
- **Catalogue picker (R2-7, lane A's page, OK'd under rule 8):** each category tab shows the items as cards: the item's icon (`CatalogIcon`), name, its summary or else its description's words, and the technicians-only tag, as the portal's cards. A card is one button (Enter or Space opens it). `LibraryPage` and its search are unchanged; a summary word now also finds an item.
- **Labels:** none added.
- **Tests:** a release panel test (tones, priority tag, manager avatar, no empty engineer row) and a catalogue cards test (summary, description fallback, search, keyboard). The release, change and request suites pass (102 + 43, plus the two new tests).
