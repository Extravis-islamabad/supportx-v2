### 2026-12-14 — Inline-editable panel values, P1 and P2 (R5-UX-13, lane A)

Haider's 12-12 ask, approved plan `plans/lanea/r5-ux-13-inline-edit-plan.md` (run before
WP-047b S4a). Frontend only: no API or migration change.

**The repro (stack, INC-80, tenant admin).** The Properties fields were already editable
(`EditableValue`: pointer cursor, a click opens the editor). But the pencil was a 1 px
visually-hidden button, so at rest an editable value looked exactly like a read-only one, and
on touch there was no cue at all.

- **P1, the cue (shared, every panel).** An editable value has a light edge at rest, using the
  theme's secondary border colour; it is not a dotted underline, which means "has a tooltip"
  elsewhere. The edge is stronger on hover. A pencil sits at the value's end: shown on hover
  and while anything in the value has focus, and always on touch screens. Read-only and
  withheld values (ADR-047) show neither.
- **P1, `InlineField` (`@supportx/ui`).** The incident panel's in-place editor, made type-free
  for P3 (SR, Change; Release adopted by lane C). The caller gives the control, the PATCH
  changes and the save. It keeps Save/Cancel, Esc, the tenant's "why", field errors on the
  field, other refusals in the row and the version-conflict dialog. With no `save` (read only)
  it is plain text.
- **P2, Assignment on incidents.**
  - **Technician** edits in place, choosing from the group's members (the assign dialog's
    picker). It saves through the assign action with If-Match, so D-154, history and notices
    follow as from the dialog. A hand-over out of the editor's reach (409
    `would_lose_access`) opens the assign dialog, preset to the choice.
  - **Group** opens the assign dialog, preset, because a group move needs a reason and may
    hand the record over (D-053).
  - Both appear only for whoever may assign.

Tests: `ui/src/record/InlineField.test.tsx` (the cue, read only, save with the version, Esc,
field error) and `console/src/pages/incidents/inlineAssignment.test.tsx` (the technician
through assign with If-Match, the group opening the dialog, no editors without the right).

Next: P3 (SR and Change panels, with the change owner select converted; lane B blocks the
server side of `read_only_fields` and the restriction map) and P4 (an open editor warns when its
field changes live).

**Optimistic concurrency (rule 5g; found while building P4, folded in here at the coordinator's
call).** The shared `InlineField` saved with the record's live version. A live update while an
editor was open moved it on, so a save could replace someone else's change without a word. A
save is now based on the version the editor was opened on, so such a change is a 409 and the
version-conflict dialog. When the edited field itself changes underneath, the editor says so
(en/ar/ur) and keeps the person's input. The incident Properties editor already holds live
refreshes while open. Test: `InlineField.test.tsx` (the notice on a live change; the save sent
with the opened version).
