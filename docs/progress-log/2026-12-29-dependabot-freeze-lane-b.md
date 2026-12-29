### 2026-12-29 — Dependabot version updates paused for the demo freeze (lane B)

**Scope.** Haider (through the coordinator): no dependency version PRs during the 3–8 Jan freeze.
`open-pull-requests-limit: 0` on every `.github/dependabot.yml` entry (GitHub Actions, uv, npm).

**Security updates stay on.** GitHub's Dependabot options reference: security update PRs have
a separate, fixed limit of 10 open pull requests that `open-pull-requests-limit` cannot
configure. Each security PR during the freeze goes to Haider, who decides it.

**After.** A revert PR restores the limits on 9 Jan.
