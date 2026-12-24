### 2026-12-24 — The commit hook lints only the commit's frontend files (lane B)

The coordinator's ask after B6's merge commit stalled in the ESLint hook.

**What happened.** The hook ran `pnpm lint`, which is `eslint .`: every one of about 1,600 frontend files type-checked through one program. On B6's merge commit it ran for over two hours. A clean `origin/main` worktree was just as slow: 86 files in 68 minutes, with four files at about 1,000 s each. Linted alone, the slowest files take about 10 s.

The process used 1 min 40 s of CPU in those 68 minutes (`ps` TIME), so most of the time went to paging. The Mac was at 15.6 of 16 GB swap. `ps`'s %CPU, near 100, is a decaying average, and it misled the first diagnosis.

**Changed.**
- **The `eslint` hook gets the staged files by name** (`pass_filenames`, `require_serial`, `--no-warn-ignored`).
  - pre-commit's repo-root paths are made relative to `frontend/`.
  - The generated-types check and the label-order check from `pnpm lint` still run.
  - A staged file ESLint ignores (`schema.ts`) is not a warning.
- **CI's `pre-commit` job skips only the `eslint` hook.** Given all ~1,600 files by name, it could split into several full type-checked runs past that job's 15-minute limit. The `frontend-lint` job still runs `make frontend-lint`, that is `pnpm lint` and `eslint .`, on every change. So a file that a type change breaks without being staged is still caught before merge.

**Tests.** `tests/test_eslint_hook_staged.py` checks:
- the hook's file passing, its flags and its `$0`;
- that every non-ESLint check in `pnpm lint` is also in the hook;
- that CI's frontend job still runs the whole-tree lint;
- that the `pre-commit` job skips `eslint` and nothing else.

The entry was checked through `shlex`, as pre-commit splits it, and a stubbed run showed the files arrive frontend-relative.
