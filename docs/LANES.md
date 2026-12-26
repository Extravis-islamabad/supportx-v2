# Lanes

Three lanes work in parallel (product owner, 2026-10-27). Each lane keeps **its own file** in
`docs/lanes/` up to date at every start and finish of a work package. Rules: see "Coordination
rules" below.

## Lanes

Each lane keeps its own file (D-127), so two lanes never edit the same lines:

- [Lane A](lanes/A.md): incidents chain
- [Lane B](lanes/B.md): identity, mail, notifications, CI
- [Lane C](lanes/C.md): reports, dashboards and knowledge

Next free decision on the latest main at commit time; on a clash the later lane renumbers.

## Dev-stack QA lock

Only one lane runs QA against the shared Compose stack, or restarts shared services, at a time.
Take the lock by writing your lane here (and telling the other lanes); release it by clearing it.

| Holder | Since | Purpose |
|---|---|---|
| Lane C (supportx-v2-3c) | 2026-12-09 | Full QA (Haider's 12-step brief, coordinator 2026-12-09); stack on main 482ef4f53 |

The shared stack (API :8100, workers, console :5273, portal :5174; showcase at showcase.localhost) runs from `../supportx-v2-stack`,
a clean detached worktree at origin/main, never from a lane's working branch (2026-10-28). The lock
holder updates it with `git fetch && git -C ../supportx-v2-stack checkout --detach origin/main`; the
API and Vite reload by themselves, the workers need a restart (`make worker-<name>` there). k3d stays
stopped unless the lock holder needs it.

Restarting the workers without leaving a duplicate set (coordinator, 2026-12-25). Stopping a
`make worker-<name>` process does not stop the worker under it: the `uv run` and
`.venv/bin/python -m workers.<name>` processes are re-parented and keep running, so a restart then
leaves two sets reading the same streams.

1. List every worker process:
   `ps -eo pid,ppid,etime,command | grep -E 'make worker-|workers\.' | grep -v grep`. Each worker
   is four processes (`make worker-<name>` → `/bin/sh -c cd backend && uv run …` → `uv run` →
   `.venv/bin/python -m workers.<name>`), so a clean set lists 16 lines. If another worktree also
   runs workers, keep only the shared stack's: its pythons show the absolute
   `supportx-v2-stack/backend/.venv` path, and `lsof -a -d cwd -p <pid>` shows the others' folder.
2. Send SIGTERM (never SIGKILL) to all of them by PID, all four kinds, using a zsh array:
   `pids=(...); kill -TERM "${pids[@]}"`. Never `pkill -f` a pattern.
3. Wait about 10 s and run step 1 again: it must print nothing.
4. Start them from `../supportx-v2-stack`:
   `nohup make worker-<relay|fanout|indexes|consumers> > .worker-logs/<name>.log 2>&1 < /dev/null &`.
5. Count the pythons:
   `ps -eo pid,etime,command | grep 'supportx-v2-stack/backend/.venv/bin/python -m workers\.' | grep -v grep`
   must show exactly four (outbox_relay, realtime_fanout, custom_field_indexes, consumers), each a
   few seconds old. Any older one is a leftover: stop it by PID.

## Coordination rules

1. `docs/lanes/<lane>.md`: each lane's current WP, branch and worktree, claimed migration and
   decisions (only that lane edits it); this file: the index, the QA lock and these rules.
2. Every lane works in its own git worktree from the latest main; only lane A uses the main folder.
3. Migrations: one Alembic head always. Before opening a PR, merge the latest main and renumber
   your migration after the current head.
4. Decision numbers: the next free number on the latest main at commit time; on a conflict,
   renumber yours. Each decision is a new file `docs/decisions/D-NNN.md` and each session-log
   entry a new file in `docs/progress-log/` (D-123); never add rows to `DECISIONS.md` or entries
   to `PROGRESS.md`'s session log.
5. Shared dev stack: one lane at a time runs QA or restarts shared services (the lock above).
   Unit and database tests (Testcontainers) need no lock.
6. Keep k3d stopped unless you hold the lock and need it; stop it afterwards. No heavy test suites
   during another lane's QA. Never start containers you don't need. (MacBook Air M5, 24 GB,
   fanless: mind memory and CPU.)
   A full `make check` is a heavy suite: its `tests/integration/*` log the seeded users into the
   shared dev Keycloak and use the dev database, so two runs at once race (lane A's 6
   `login_failed` failures, 2026-10-27). Tell the other lanes before starting one and never run
   two at once. Testcontainers database tests stay lock-free.
7. Shared files (PROGRESS.md WP sections, labels, CLAUDE.md): small additive edits; on conflicts
   keep both sides. Generated files (OpenAPI, API types, the backend label JSON) are never
   committed and never hand-merged: `make generated` writes them (D-127).
8. Stay in your lane's code; if you must change another lane's module, tell that lane first and
   keep it minimal. Lane C reads incident data through read-only paths lane A provides; it does
   not change incident code.
9. Never stop or change another lane's processes, containers or data without agreement; never
   touch non-SupportX containers.
10. Standing merge approval as before (all required checks green, latest main merged in, no
    force push).
