### 2026-12-22 — The portal home's search button stands out from the banner (lane C)

QA-1221-2 said that in Arabic the home banner's search button looked detached from its field.
Measured pixel by pixel (the QA screenshots, and a throwaway page under the real
AppearanceProvider in both directions), the button met the field in both languages. It looked
detached because it was a primary button, the brand colour, on the brand gradient: about 1:1
against what's behind it (WCAG 1.4.11 asks 3:1 for a control's edge), so only its icon showed.
Arabic puts it over the gradient's matching middle.

It's now a plain button that takes the field's own fill (white, or dark in dark mode), named
"Search" (portal.search.title): one field with its search icon, in every language and direction.
A visible design change, so this PR stays draft until Haider has seen the before and after
(24 Dec report).

Tests: `home.test.tsx`: the hero's button is not primary, is named, and searches (6/6).
