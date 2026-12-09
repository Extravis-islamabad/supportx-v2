### 2026-12-09 — openapi_diff: a map's values follow the usual rules (lane B)

- **Why:** the coordinator asked (CI tooling, post-R1 list, built early). #855 needed 30
  accepted-break lines for one optional flag. A `dict[str, Model]` went to the diff's map branch
  only when it had `propertyNames` (code-keyed maps), so a plain one was compared by its whole
  shape, and any new optional property read as "changed type".
- **Change:**
  - `_is_map` sends a map with a value schema to `_map`, so its values are compared like any
    schema, two maps deep included.
  - A map that becomes an object, or the reverse, is now "changed type". Before, the object
    branch checked only the old side's properties, so such a change passed unseen.
  - Keys gaining or losing their code list change the type.
- **Tests:** 10 new tests in `tests/test_openapi_diff.py`:
  - an added optional property in a response or request is fine, one or two maps deep;
  - an added required field in a request breaks;
  - a removed property breaks;
  - a type change in the value breaks;
  - map ↔ object breaks;
  - gaining key codes breaks;
  - `additionalProperties: true` still counts as a change.
  Both mutations failed the tests.
- **Against real contracts** (main ee7ff38a9; its last merge; 20 merges back; #855's head):
  - main against its last merge: unchanged (0 and 0, both ways);
  - #855: its 30 false positives are gone, and nothing new appears;
  - 20 merges back to main: one false positive gone (`/ready` `checks`, a map value gaining an
    enum code);
  - main back to 20 merges ago: 61 and 61, 60 identical, the 61st now named exactly
    (`checks{}.reason lost enum values`).
- #855's 30 accepted lines are left alone; they can be pruned in a later docs touch.
