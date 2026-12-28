### 2026-12-29 — Notifications: a date variable, and day counts in words (lane B)

**Scope.** Lane B's notes of 12-24, OK'd by the coordinator after B6: notification variables had
no date type (a calendar date passed as a datetime or text could show another day after a zone
shift, and never followed the reader's date format), and day counts read "1 days" and wrong in
Arabic 3–10. Lane A asked for their licence-expiry reminder to switch in the same PR (rule 8);
lane C reviews the Arabic and Urdu plurals.

**Built.**
- `VariableValue` takes a `date`: never zone-shifted; written out in the reader's language in
  e-mail (D-155: everything shared uses the unambiguous form), the reader's own numeric form
  in-app when they chose one (`users.date_format`, through `NotifiablePerson.date_format`).
- `LabelRef.count`: the engine passes it to `label()`, so plural forms are chosen
  (`notification.days_count`: en one/other, ar zero…other, ur one/other).
- Each `*.days_left` stays exactly as before (a tenant's own template keeps working); a new
  `*.days_left_text` is the count-aware wording, which the shipped templates use, listed in the
  template editor's variables. Contract `ends_on`, invoice `due_on` and licence `expires_on` are
  dates now; notification types and keys are unchanged, and old text payloads still render.

**Tests.** Unit: the same calendar day for Karachi and New York near midnight UTC in en/ar/ur;
1/2/3/11 days in each language; a tenant template on `days_left` reads as before; an old text
payload renders. DB: contract renewals, licence expiry, invoices and the notification suites.
