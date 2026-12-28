### 2026-12-29 — The Add invoice form: the printed total, and the billed lines (lane B)

**Scope.** QA-1223-7 (Medium) and QA-1223-8 (Low), B5's invoice form on a purchase order. Lane
C agreed the overlap first (rule 8): the dialog is outside their VMQA-60 page work.

**Built.**
- "Invoice total (as printed)" starts empty and is required (never prefilled, no copy button:
  the three-way match needs the figure typed from the paper). Beside it, live, "Expected from
  ticked lines" (lines plus tax, the server's own rule, in whole cents), and the difference in
  words: "Under by …", "Over by …" or "Matches" (aria-live), never colour alone.
- The billed lines: "Quantity billed" / "Unit price billed" with an aria-label naming each line,
  grouped thousands (plain numbers sent), a read-only line total; stacked groups at phone width,
  in Arabic and English.

**Limits.** "Matches" means exactly equal; the server still accepts a difference within the
tenant's tolerance, which the form doesn't know. Arabic money shows the amount then the code until
D-251's shared formatter (VMQA-60).

**Tests.** Vitest: the empty required total, the expected figure as lines change, the difference
in words, the aria-labels, grouped display with plain values sent, stacked at phone width, Arabic.
