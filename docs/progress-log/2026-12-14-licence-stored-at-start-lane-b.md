### 2026-12-14 — an imported licence with no file mounted is no longer "refused" at start (lane B)

- **Bug:** an on-prem installation keeps its imported licence (`supportx-install import-licence`)
  in the database and often has no licence file mounted. `LicenceFileProvider` read the absent
  file as `licence_unreadable`, and until the first entitlement `load` swapped in the stored
  licence, every API and worker start:
  - logged `licence_refused` at ERROR;
  - wrote a "licence refused: licence_unreadable" entry to each tenant's system log (the system
    module starts after licensing);
  - showed /ready degraded (informational only; it never made a pod unready).
  All of this while the installation ran on the imported licence. Found during the POC check on
  12-13; not a blocker, cosmetic.
- **Fix:** `LicenceFileProvider.prime()` applies the stored licence before anything reads
  `refusal`. The licensing start (`_startup`, `start_worker_service`) primes, then logs a refusal
  only if one remains. A failed read changes nothing and never stops the start (D-212). With no
  stored licence and no file, the installation is still read-only and says so.
- **Tests:** test_onprem: an imported licence with no file is not refused after prime; nothing
  imported stays `licence_unreadable`; a failed stored read changes nothing; the start logs
  `licence_refused` only when still refused; licensing starts before system (the order the fix
  depends on, lane C's review). Licensing 242 passed, entitlement enforcement passed. No DB test:
  `prime` uses the same `_use_stored` as `load` (lane C).
