### 2026-12-21 — WP-065 item 24, licence agreements and terms (lane A)

DIBPL Annexure B item 24 ("upload licence agreements and/or licence terms and conditions"), a named 30 January item under D-240.

**Built.**
- **Migration 0279:** `file_links.owner_type` admits `software_licence`. The downgrade is refused while any tenant has a file on a licence.
- **`assets.service.licence_files`:** the files port's access for licences.
  - Viewing needs `software.view` and a live licence, read in the tenant's session, so RLS keeps other tenants' licences out.
  - Attaching and removing need `software.manage`. Someone who sees the licence but may not manage it gets a 403; someone who can't read software gets a 404 (never "it exists").
  - Scanning, quarantine and short-lived download links are the shared files service's, as for every owner.
- **Live:** a `software_licence` record channel (`software.view` and a live licence, RLS-checked) carries `files.changed` as each scan finishes.
- **Console:** an "Agreement and terms" section in an existing licence's dialog, reusing the shared Attachments component, with labels in en/ar/ur.

**Tests.**
- DB:
  - a manager attaches and a technician sees and opens it once clean;
  - view without manage is refused (403), no software right gets a 404;
  - another tenant's licence is unreachable, and no link lands in the wrong tenant;
  - an infected upload is blocked and never opens.
- The 0279 migration: the check across up, down and up.
- Vitest: the section with its file.
