### 2026-12-14 — Realtime: a refused channel stops asking (lane C)

QA 12-14 R4-1 and R5-1b: a channel the API refuses was retried for ever, 30 seconds apart, under
a permanent "Some live updates are paused. Retrying…" banner. Seen on an approver opening a portal
request (before lane A's #927 let approvers follow it) and on a CI address that isn't a UUID.

- `@supportx/realtime`: a refusal (unsubscribe code 1) is retried quietly only three times
  (`DENIED_RETRY_DELAYS_MS`: 2, 5 and 10 seconds, enough for a stale access cache after a
  permission change, QA BUG-02), then left alone with one `console.warn`. It never sets the
  "limited" status, so there's no banner. If a retry succeeds, the screen catches up as before.
  A channel the server ends, a network drop or a 5xx keeps the backoff and the banner.
- `docs/architecture/realtime.md`: the two cases.

**Tests:** realtime 39/39 (new: quiet retries then stop with no banner; a refusal that clears
catches up; a server-ended channel still shows "limited" and retries). tsc and eslint clean.
