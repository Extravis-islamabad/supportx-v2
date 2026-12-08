### 2026-12-09 — WP-056 S2b: template preview and test e-mail (lane A)

**Built** (no migration; review: lane B, blocking):
- REQ-NTF-012: Admin › Notification templates › an event's drawer has a Preview. The admin
  types a record's ID or display ID ("INC-12"). The template, or the texts being edited before
  they are saved, renders in the drawer's language and direction (AC1). Every variable with no
  value on that record is highlighted by its label (AC3).
- Condition 1 (lane B): the preview renders under the admin's **own** access. Their
  `RecordAccess` picks the full or public values, and their RecipientVariables apply, exactly as
  a real send builds one reader's message (`engine.message_for`). The UI says "as you would see
  it". A record they may not see answers like one that does not exist
  (`notification_record_not_found` both ways), so a display ID never tells whether it exists.
- A new optional port `PreviewContext.preview_context(session, ref)` on record sources. The
  incident, service request and problem sources build the values `context` builds, from the
  record as it is now (`record_for_preview`). Event-only values are absent and marked missing.
- Unsaved texts pass a save's checks first (`templates.check_texts`), so an unsafe draft is
  refused with the same 422.
- AC2, condition 3: "Send me a test e-mail" sends one e-mail through the one mail sender's queue
  (`queue_mail`, kind `notification_test`; `app/shared/mail` unchanged). It goes only to the
  admin's own address as their account has it: the request has no address field, and any extra
  field is refused. Its subject starts with "[Test]" in the language. There is no in-app entry
  and no delivery row. It is limited to 5 per admin per 10 minutes and audited
  (`notification.template_test_sent`).
- `engine.email_parts` is shared by a real send and the test e-mail, so they look the same.
  `compose(missing=...)` marks empty values for previews only; a real send is unchanged.
- Labels in English, Arabic (all plural forms) and Urdu.

**Tests:**
- `tests/db/test_notification_preview_api.py`:
  - Arabic preview by display ID, right to left (AC1);
  - an empty value marked, and nothing saved (AC3);
  - an unsafe draft refused;
  - the requester's preview shows the portal's status while staff see the record's own, and a
    stranger gets the same "not found" as a missing record (condition 1);
  - the test e-mail goes to the admin only, marked, with no delivery row, and audited (AC2);
  - an address in the request is refused.
- Console Vitest: the preview with a highlighted missing value, the draft sent, and the test
  send.

**Lane B's review (#842):** the test e-mail goes without the record's reply token
(`email_parts(token=False)`), so a reply to a test never threads onto the real record (test).
A preview or test of an approval event mints no action link (test). The test budget stays open
when Valkey is down; it only ever mails the admin's own address (said in its docstring). No
custom mail header: the test is marked by its subject and its mail kind.
