### 2026-12-08 — WP-056 S1: a tenant's own notification templates (lane A)

**Built** (migration 0239; WP-023's second session, moved to lane A by D-175):
- Tables `notification_templates` (the live edit per event and language, with the shipped
  default's hash), `notification_template_versions` (append only) and `notification_layouts`
  (header and footer), tenant-first with RLS.
- `domain/template_checks.py`: a save refuses what could reach beyond the event's variables
  (the coordinator's condition 2), on top of the unknown-variable check; rendering keeps its
  sandbox.
- `service/templates.py`: list, save, versions, restore, reset, layout; locked security notices
  keep their shipped text; `TemplateChanged` in the outbox, broadcast for the admin screen.
- `notify()` looks the tenant's texts up once per language and passes them to `compose()` (lane
  B's rule 8 answer); with none the message is exactly as before.
- Console: Admin › Notification templates (list, editor, picker, versions, compare, restore,
  header and footer), English, Arabic and Urdu, live.

**Tests:** domain (28 sandbox, 4 compose); DB `test_notification_templates_api.py` (RLS, versions
and restore with who, reset, refusals, sealed field, upgrade marker, locked, rights, layout);
console `templates.test.tsx` (5).
