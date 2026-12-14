### 2026-12-13 — secrets.sh: no secret value on a command line (lane B)

- **Built:** `deploy/scripts/secrets.sh` no longer passes generated values to kubectl as
  `--from-literal=…` or `-p '{…}'`. Every process's argv is readable by every user on the server
  (`ps`, `/proc/<pid>/cmdline`), so those leaked each password while kubectl ran.
  - The values come from shell builtins and command substitutions. They reach kubectl on stdin:
    a whole Secret manifest (`create -f -`) for a new one, or a one-key merge patch
    (`patch --patch-file /dev/stdin`) for a key a later release adds.
  - The trace is switched off first, so even `bash -x secrets.sh` prints no value.
  - Nothing else changed: the same Secrets, keys, types and lengths; existing values are never
    changed; the sign-in key steps are untouched.
- **Tests:** `tests/test_secrets_script.py` (7) runs the script against stand-ins: a fake kubectl
  that keeps its stdin, a fake `openssl rand` with known values, and every other tool the script
  runs wrapped to log its argv. In a fresh and in an existing namespace, plain and under `bash -x`,
  no value is in any argv or in the output, and every value reaches kubectl on stdin. The new
  Secrets are complete manifests, an existing one only gets merge patches, and a complete one is
  left alone. Run against main's script, the 6 leak and manifest tests fail. installer-test 167
  pass.
- **Not in Monday's POC bundle:** that bundle is built from f8c41af9a. The POC server's install
  keeps the old behaviour until the next release.
- **Next:** the rest of lane B's after-Monday list.
