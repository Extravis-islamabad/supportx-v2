### 2026-12-06 — Automation never names a sealed field (option A; lane A, lane B blocks)

**Finding** (lane A, confirmed by lane B by reading): business rules, triggers, routing rules and
transition settings could name a sealed (ADR-050) or sensitive custom field, keeping its value in
clear in the definition's JSONB. The automation read routes returned those values, and those of
fields a reader's role withholds (ADR-047), to every `automation.view` holder.

**Fixed (option A, the coordinator):**
- At save, all four refuse a sealed or sensitive field in conditions and actions with
  `automation_field_sealed` `{field}`. The rule editor no longer offers such fields.
- A field still named by a live definition is never switched to sensitive: metadata asks its
  registered field users and refuses with `custom_field_in_automation` `{total, names}`.
- On read, values on sealed fields and on fields the reader cannot see in clear are masked;
  the field and operator stay, and the stored definition is unchanged.
- `python -m tooling.sealed_automation_report` lists existing definitions naming a sealed field
  by tenant, kind, ID and field names only, with totals. It never prints or edits a value.

**Post-R1 (option B):** blind-index `eq` and `in` on sealed fields, if a tenant needs them.
