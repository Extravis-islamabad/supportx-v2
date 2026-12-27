### 2026-12-26 — The report footer line as a tenant setting (VMQA-55 PR B, lane C)

PR A (#1090) gave every PDF report one page with a footer whose first line was the shipped
"Confidential – for internal use". Haider's VMQA-55 scope asked for tenant-set confidentiality
text; this is PR B, with migration 0289.

## What changed
- **0289** (expand only): `report_settings.footer_text`, nullable, varchar(200). The downgrade
  stops while any tenant has written one (rule 5h).
- **API**: `GET/PATCH /reports/settings` carry `footer_text` (If-Match, `config.reports` or
  `settings.manage`, audited as before). The service trims it; empty is null (the shipped line);
  control characters are refused (`report_footer_one_line`), as is a line over 200 characters
  (`report_footer_too_long`). The page still writes it through `_css_string`.
- **PDF**: `exports.report_footer` takes the tenant's line when set, else the shipped one.
- **Console**: Reports › Settings has a "Report footer" field (200 characters, the shipped line
  as its placeholder), en/ar/ur.

## Tests
- DB: 0289's migration test (kept, length enforced, downgrade refused then clean); the settings
  API (saved trimmed, two lines and too long refused, blank clears); migrations and guard 22/22.
- Unit: the footer builder uses the tenant's line, and the page prints it.
- Vitest: the drawer sends the trimmed line with If-Match; the shipped line is the placeholder.
