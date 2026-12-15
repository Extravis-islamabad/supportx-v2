### 2026-12-14 — WP-047b S2f: item form follow-ups (lane A)

Lane C's #659 notes, frontend only, no API or migration change:
- **Table cell errors:** the server names a table's cell in its error (`answers.<table>.<row>.<column>`);
  the form now shows each under its own cell instead of one message for the whole table.
- **Column titles in every language:** a table column's title is set in English, Arabic and Urdu
  in the item editor (the shared `PerLanguage` boxes), as a question's own text is.
- **Quantity as a condition:** an item that asks how many offers the quantity as a form-rule
  condition in the editor (the server already took it).

Still open from S2: a rule setting an option's price waits for S4.

**Tests:** ui (the cell error under its cell), console catalogue admin (column titles in three
languages, the quantity condition; 22), portal (122); tsc and eslint clean.
