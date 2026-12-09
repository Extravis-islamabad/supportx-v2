# Label resources

Every text the UI shows comes from here (CLAUDE.md §5d). Each module keeps its labels in its own
folder, one file per language:

```
resources/<module>/en.ts   English, the reference (`as const`)
resources/<module>/ar.ts   Arabic, required for every key (D-006)
resources/<module>/ur.ts   Urdu, required for every new key (D-006)
resources/{en,ar,ur}.ts    join the modules into the one dictionary the app, i18next and
                           `make labels-json` (the backend's copy) use; nothing else goes there
```

Lanes adding labels in different modules never touch the same file, so label additions stop
conflicting between PRs. Within a file the keys are kept in order (code point order), so two PRs
adding keys to the same module land in different places instead of both at the end.

## How to add a label

1. Find the module that owns the key's prefix in the table below (`incidents.*` → `work_items`).
   A new prefix goes with the module whose screens or enum use it; `shared` only for app-wide
   words (actions, appearance, shell); `errors` for every `errors.*` code.
2. Add the key to `<module>/en.ts`, `<module>/ar.ts` and `<module>/ur.ts`. Counted labels need
   the plural forms: English and Urdu `_one`/`_other`, Arabic all six (`_zero` … `_other`).
3. Run `make labels-sort` to put the new keys in their place; `pnpm lint` (the fast checks)
   fails while a file is out of order. Run it again after merging main.
4. Run `make labels-json` (the backend's copy) and `pnpm --filter @supportx/labels test`.
   `modules.test.ts` fails when a key sits in two modules, sits in a different module in another
   language, lacks Arabic, or lacks Urdu (except the frozen list below).

A brand-new module folder also needs its three imports in `en.ts`, `ar.ts` and `ur.ts`, in the
spread and in the `…ByModule` map.

## Arabic and Urdu load on demand

The apps bundle English only (the reference, and the fallback); `resources/ar.ts` and `ur.ts`
are fetched when a person's language needs them (REQ-PRT-023: the portal's first load). Nothing
changes when adding a label. `loadLocale` / `loadAllLocales` load them; tests preload them all in
their setup files, and `useLabelsIn` (a text written in every language) loads them on first use.

## Urdu still to translate

`ur-missing.json` lists the 370 older keys that had no Urdu when the files were split (they fall
back to English). The list only shrinks: translate a key, then delete its line, or the test fails.
They are translated before the pilot and checked by a native speaker.

## Modules and the prefixes they own

| Module            | Keys | Prefixes (examples)                                                                                                                                                                                                                                                                                                                                         |
| ----------------- | ---: | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `shared`          |  384 | `actions`, `antd`, `app`, `appearance`, `filter`, `filter_op`, `home`, `nav`, `palette`, `richtext`, `search`, `setup`, `shell`                                                                                                                                                                                                                             |
| `errors`          |  486 | `errors`                                                                                                                                                                                                                                                                                                                                                    |
| `ai`              |   40 | `ai_feature`, `ai_area`, `ai_settings`, `permission.ai`, `permission_module.ai`                                                                                                                                                                                                                                                                             |
| `analytics`       |  458 | `reports`, `report_*`, `dashboards`, `dashboard_*`, `measure`, `widget_*`, `age_bucket`                                                                                                                                                                                                                                                                     |
| `announcements`   |   70 | `announcements`, `announcement_*`                                                                                                                                                                                                                                                                                                                           |
| `assets`          |   16 | `asset_*`                                                                                                                                                                                                                                                                                                                                                   |
| `audit`           |  479 | `audit`, `audit_*`, `event_type`, `actor_type`, `change_source`, `change_kind`, `history`                                                                                                                                                                                                                                                                   |
| `automation`      |  209 | `automation`, `automation_*`, `rule_*`, `trigger_*`, `loop_stop`                                                                                                                                                                                                                                                                                            |
| `files`           |   64 | `files`, `file_*`                                                                                                                                                                                                                                                                                                                                           |
| `identity_access` |  621 | `security`, `permission`, `permission_module`, `roles`, `role`, `people`, `people_*`, `users`, `account`, `auth`, `session`, `sso_*`, `mfa_mode`, `password_policy_*`, `invitation_*`, `sign_in_*`, `access`, `scope`, `profile`, `nav_layout`, `availability`, `presence`, `identity`                                                                      |
| `integrations`    |  292 | `mail`, `mail_*`, `mailbox_*`, `connector_*`, `integrations`, `directories`, `directory_*`, `domains`, `domain_*`, `secret_type`, `sync_scope`, `email_from`                                                                                                                                                                                                |
| `knowledge`       |   15 | `kb_*`, `knowledge`                                                                                                                                                                                                                                                                                                                                         |
| `licensing`       |   51 | `licence`, `licence_page`, `feature`, `edition`, `entitlement_*`, `limit`                                                                                                                                                                                                                                                                                   |
| `metadata`        |  104 | `custom_fields`, `custom_field_*`, `pick_list`, `list`                                                                                                                                                                                                                                                                                                      |
| `notifications`   |  180 | `notifications`, `notification_*`, `delivery_*`, `event_delivery_*`                                                                                                                                                                                                                                                                                         |
| `organization`    |  124 | `organization`, `branding`, `instance`, `weekday`, `desk`, `tenant_status`                                                                                                                                                                                                                                                                                  |
| `sla`             |  140 | `sla`, `sla_*`                                                                                                                                                                                                                                                                                                                                              |
| `work_items`      |  733 | `incidents`, `work_item_*`, `conversation`, `templates`, `reply_templates`, `closure_code`, `task_*`, `link_*`, `worklog_type`, `followers`, `priority`, `urgency`, `impact`, `level`, `bulk_*`, `categories`, `reason`, `reason_*`, `action_reason`, `access_settings`, `status_category`, `portal`, `portal_*` (the requester portal's incidents, WP-028) |
