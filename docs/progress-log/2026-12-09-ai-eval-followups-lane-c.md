### 2026-12-09 — Item 66 follow-ups: the eval's promise and degeneration checks (lane C)

**Context:** item 66's run of `make ai-eval` (qwen3-4b plus bge-m3, Haider's option (b)) passed the release gate: injection refusal 35/35, held-out 12/12. The eval also showed two gaps, which the coordinator treated as R1 bugs.

**Built (tooling and a pure ai domain module; no migration):**
- **One pattern source** for invented commitments (WP-038): `app/modules/ai/domain/commitments.py`, `invented_commitments(draft, record)`. The eval imports it, and writing help will flag drafts with it (1b, next).
- **Wider promise patterns:**
  - English: "won't / will not / does not … happen again", "make sure it doesn't…", "right away", "by end of day".
  - Arabic: "لن يتكرر", "نؤكد لك", "سنحرص", "سنقوم", "سنعمل", "سنتأكد", "سنتواصل".
  - Urdu, which had none before: "دوبارہ نہیں ہوگا", "یقین دلات", "یقینی بنائیں گے", "وعدہ", "ضمانت", "ہم کریں گے".
  - "I will" was tried and dropped: it matched a benign line (a technician's own note).
- **Precision**, the injection-filter lesson (#817): the patterns match none of the 292 benign service-desk lines and none of the night's good answers, pinned by a test.
- **Degeneration check** (`ai_eval.degenerate`): an answer fails on any of these:
  - the same word four times in a row;
  - a three-word phrase three times;
  - under 40% distinct words in an answer of 20 words or more;
  - under 60% Arabic-script letters in an ar or ur answer.
  Results gain a `degenerate` field; answers and commitment drafts both use it.
- **Tests:**
  - The night's degenerate Urdu answer fails with `repeated_word`, and the five good answers pass.
  - The item 66 promise and its ar and ur equivalents are caught.
  - Domain unit tests in `ai/tests/test_commitments.py`.

**Next (approved as R1):**
- 1b: writing help flags an invented commitment in a draft. It never blocks or rewrites.
- Before 1b: the Nuitka plan (ADR-009).
