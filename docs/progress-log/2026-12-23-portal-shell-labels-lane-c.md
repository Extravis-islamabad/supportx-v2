### 2026-12-23 — The portal shell's event-only pieces are in its first load (lane C)

QA-1223-5: the idle warning (shown only after inactivity) had labels outside the portal's
first-load set. Every label the shell's components name now sits in a first-load namespace
(session, nav_layout, user_type, dev_sign_in and feature into shared; stray action_reason into
work_items), and a static scan of the shell's components guards it.
