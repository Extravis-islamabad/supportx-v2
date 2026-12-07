### 2026-12-06 — WP-014b PR 1: the backend gauges the alert rules need (lane B)

**Built (no dependency, no migration; branch `feat/wp-014b-gauges`).** The gauges the monitoring
chart's first alert rules will read, each with its reason and alert in a comment:

- `supportx_ready_degraded{dependency}` (0/1), set where /ready's report is built
  (`system/service/readiness.py`), one series per informational check (ADR-051: `keycloak`, the
  three event workers, ClamAV's signatures, the sign-in key count).
- `supportx_bff_backchannel_breaker_open` (0/1), set when the BFF's breaker to Keycloak opens and
  closes (`identity_access/infra/breaker.py`).
- `supportx_sign_in_addresses_failing_tenants`, observed by the consumer worker
  (`workers/consumers/address_job_health.py`) from identity_access's new public
  `sign_in_address_job_health`: counted tenant by tenant under RLS, at most every 60 s, only when
  metrics are exported. Failed Job runs come from Kubernetes' Job status (kube-state-metrics, A5)
  in the chart PR; the job's run table stays its own role's alone (D-190).
- Consumers bind the event's `correlation_id` as `request_id`, with `event_id` and `tenant_id`, in
  the log context while handling it (engineering-practices audit, worker logging).

Also recorded D-167 (error tracking) and D-173 (vendor support access) after the fact, and the
WP-014b monitoring plan in PROGRESS.md, with a follow-up: global-meter counters are no-ops until
a meter provider is set globally. DB tests for the health read written in
tests/db/test_client_addresses.py, not run here (shared slot).
