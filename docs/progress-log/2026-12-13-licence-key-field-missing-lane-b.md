### 2026-12-13 — a deleted key field and a corrupt key read as different codes (lane B)

- **Built:** the keystore read the licence key Secret's field as `bad_answer` both when the field
  was absent and when it held something that is not a key. Activation counted both as "gone", so
  a corrupt key got `rebind_needed`, and the rebind then failed with `key_bad_answer`, because
  `write_key_if_absent` never replaces a field that is there. Lane C's #913 note, item (a).
  - `read_key`: `field_missing` for an absent or empty field (deployment.md's rebind deletes only
    the field); `corrupt` for a field that is not a 32-byte base64 key.
  - `KEY_GONE` is now {`missing`, `field_missing`}. A corrupt key stops `init`, `rebind` and
    `request` with `key_corrupt`, and nothing is written.
  - The installer explains `key_corrupt` in its own line: change nothing, don't rebind, send a
    support bundle. deployment.md's rebind section says the same.
  - `supportx-install activation-request` now names the next step for its refusals too (it used
    to print the bare code): `key_field_missing` points to the rebind, and `key_corrupt` says
    change nothing (lane C's review note).
  - The licence check is unchanged: it uses only whether the key is there.
- **Tests:** test_keystore (both field-missing shapes, three corrupt shapes) and
  test_activation_service (the field-gone rebind as before; a corrupt key stops all three
  commands). Licensing 237 passed; installer-test 170 passed.
- **Not in Monday's POC bundle** (f8c41af9a).
