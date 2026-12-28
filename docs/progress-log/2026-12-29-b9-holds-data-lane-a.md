### 2026-12-29 — Product types say whether their devices store data (B9 data-wipe, D-257; lane A)

**Why.** Haider's condition on disposal approval (B9): a device that stores data needs a
data-wipe record before it is disposed of. Lane B builds the record (their half); lane A's half
says which devices store data. Agreed with lane B and approved to build on 29 Dec. **Migration
9058 is a placeholder**, booked at its turn (after #1134, before lane B's wipe-record PR).

**Changed.**
- `asset_product_types.holds_data` (nullable): stores data / doesn't / as its parent (null; a
  top-level type with none doesn't). 9058 adds it; the downgrade refuses while any type has set
  it (rule 5h).
- `type_holds_data(session, product_type_id) -> bool` (assets' public interface): the nearest
  answer up the tree, read now, for lane B's disposal check at completion.
- The type API takes and returns it; a PATCH sending null puts it back to "as its parent" (the
  type's nullable fields). History records each change.
- Admin › Assets › Product types: "Stores data" (as its parent, with what that means / stores
  data / doesn't), with help saying a disposal then needs a wipe record. Labels en/ar/ur.

**Tests.** DB: three levels resolve to the nearest answer, a child's own answer wins, null puts
it back, history kept; another tenant never reads it; 9058 up/down and its guard; the catalogue
API and the migration guard green. Vitest: a child shows what it inherits; a change sends
only holds_data with If-Match.
