### 2026-12-09 — Arabic and Urdu labels on demand: the portal's first load -38% (lane C)

**Built** (no migration; review: lane A; coordinator's plan approval with three conditions):
- `packages/labels`: `createI18n` registers English only. `loadLocale(locale)` fetches
  `resources/ar.ts` or `ur.ts` once (a failure is never cached) and adds it to every instance.
  `loadAllLocales()` is for tests and for screens writing a text in each language (`useLabelsIn`
  loads them on first use).
- `LabelsProvider` renders nothing until the person's language is in the first time, so there's no
  English flash. A later switch keeps the current text until the new language arrives. If the
  chunk cannot load, English shows and `useLocaleStatus()` reports it, with `retry`.
- `packages/ui`: `presetDocumentLocale()` sets `<html lang dir>` from the stored preference and
  starts the download before `createRoot`, in both apps' `main.tsx` (condition 1: no LTR or
  English first screen). `LocaleNotice`, in both shells, says the language could not be loaded
  (labelled en/ar/ur) and retries on the next navigation (condition 2). The console gets the
  same (condition 3).
- `tooling/bundle_budget.py`: the portal budget goes from 1,400,000 to 900,000, and the check
  fails when Arabic or Urdu label text reaches the first load (a marker label per language,
  tested against the real label files).

**Measured** (a real `vite build`): the portal's first load went from about 1,400,685 to 869,004
bytes gzip.

**Tests:**
- labels: 68, including blank-then-Arabic and failure → English with the notice → retry;
- ui: 296; portal: 122; console: 1392 of 1394 (the 2 load flakes pass alone);
- `tests/test_bundle_budget.py`: 5.

**Post-R1:** part 2, the portal dictionary (PROGRESS, under WP-032).
