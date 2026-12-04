### 2026-11-30 — Survey engine SV1: storage and definitions (lane A)

**What landed:** the storage and designer API for the survey engine, in work_items with no ADR,
agreed with lane C on 2026-11-25 and approved by the coordinator on 2026-11-30. Lane C's designer
can now be built on it.

- **Migration 0211:** `survey_definitions`, `survey_versions` (immutable once published),
  `survey_counters`, `survey_invites` (the mail token only as its hash), `survey_responses`,
  `survey_answers` (normalised codes) and `survey_free_text` (never granted to reports). RLS on
  each, with a cross-tenant test.
- **Rules, pure:**
  - texts are `{en, ar, ur}` maps, English required and the fallback;
  - a scale of 2 to 10 levels with stable codes;
  - 1 to 30 questions, exactly one of them a rating;
  - `show_when` reads only earlier answers;
  - sending rules as ADM-073.
- **The API:**
  - list, create, validate, save (If-Match);
  - publish, which makes an immutable version;
  - edit published, a draft copy that answers 409 when one is already open;
  - enable and disable, with one enabled per record type (409);
  - retire, and preview per language.
  - `surveys.manage` is needed for all of it. Every change is audited and raised as
    `work_items.survey_definition.changed`.
- **Labels:** the problem codes, permissions and audit texts in en, ar and ur.

**Still to come:** SV2 (sending and answering) and SV3 (results, the alert, reports, erasure,
anonymous results).
