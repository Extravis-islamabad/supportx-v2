# Alert runbook (WP-014b)

One section per alert rule in `deploy/helm/supportx-monitoring/files/rules/`. Each rule's
`runbook_url` points at its section here, and CI checks that every anchor exists
(`deploy/scripts/check-alert-rules.py`).

**Status:** the rules ship with the monitoring chart as data but are **not evaluated yet**.
vmalert and Alertmanager come once the product owner has answered A1 and A3
([deployment.md, Observability](../deployment.md#observability)). Until then you can run any
expression below by hand in VictoriaMetrics:

```sh
kubectl -n supportx-monitoring port-forward svc/supportx-monitoring-victoria-metrics 8428
# then http://localhost:8428/vmui, or:
curl -s 'http://localhost:8428/api/v1/query' --data-urlencode 'query=up{job="supportx"}'
```

The examples assume the app chart's release is `supportx` in the namespace `supportx`.

## Watchdog

**What it means.** Nothing is wrong: this alert always fires. It proves the alerting pipeline
works from end to end. Once Alertmanager exists it goes to a "dead man's switch" receiver.

**First checks.** If the Watchdog *stops* arriving, the pipeline is broken: check that
VictoriaMetrics, vmalert and Alertmanager are running in `supportx-monitoring`.

**Likely fixes.** Restart the stopped component; check its NetworkPolicy and its logs.

## TargetDown

**What it means.** More than 10% of one scrape job's targets have not answered for 10 minutes.
The pods may be down, or only their metrics may be unreachable.

**First checks.**
- In VictoriaMetrics, open `/targets` and read the error on the failing targets.
- `kubectl -n supportx get pods` (or `cnpg-system` for the `cnpg-operator` job): are the pods
  running and ready?

**Likely fixes.**
- Pods crash-looping: read their logs (`kubectl logs --previous`).
- "connection refused" or a timeout with healthy pods: a NetworkPolicy is blocking the scrape.
  The app chart allows its metrics ports from every namespace; the CloudNativePG namespace may
  need a rule allowing `supportx-monitoring` in on 8080.

## SupportXApiDown

**What it means.** No API pod has answered a scrape for 5 minutes. The console, the portal and
every integration are most likely down.

**First checks.**
- `kubectl -n supportx get pods -l app.kubernetes.io/component=api`
- `kubectl -n supportx describe deploy supportx-api` and the pods' events (image pulls, scheduling,
  failing readiness).
- `kubectl -n supportx logs deploy/supportx-api --tail=200`

**Likely fixes.**
- Pods waiting in `wait-for-migrate`: the migrate Job failed. Read its log and fix the migration.
- Readiness failing: `/api/v1/ready` lists the failing dependency (the database, NATS or Valkey).
  Fix that first.
- Pods running but not scraped: see [TargetDown](#targetdown).

## Api5xxRatio

**What it means.** More than 5% of API requests have returned a server error (5xx) for
10 minutes, with real traffic (more than 0.1 requests a second).

**First checks.**
- The API logs for errors: `kubectl -n supportx logs deploy/supportx-api --tail=500 | grep -i error`.
- Which routes fail: query
  `sum by (http_target, http_status_code) (rate(http_server_duration_milliseconds_count{job="supportx", http_status_code=~"5.."}[5m]))`.
- Whether a dependency is degraded: `/api/v1/ready`.

**Likely fixes.**
- One route failing after an upgrade: a bug; roll back the release (`helm rollback`) and report it.
- Every route failing: the database or PgBouncer is overloaded or down; check
  [PgReplicationLag](#pgreplicationlag) and the CloudNativePG cluster status.

## OutboxBacklog

**What it means.** The oldest event waiting in the outbox is more than 5 minutes old. Live
updates, notifications, automation and the audit trail fall behind.

**First checks.**
- `kubectl -n supportx get pods -l app.kubernetes.io/component=relay`: is the relay running?
- `kubectl -n supportx logs deploy/supportx-relay --tail=200`: publish errors?
- NATS: see [NatsDown](#natsdown).

**Likely fixes.**
- Relay stopped or crash-looping: fix the cause in its log; it resumes from the oldest event.
- NATS down or its stream full: fix NATS first; the relay catches up by itself.
- Rows stuck with a `last_error`: see "Debugging" in
  [events.md](../architecture/events.md#debugging).

## RelayPublishFailures

**What it means.** The outbox relay has failed to publish events to NATS for 10 minutes. The
events are kept in the outbox and nothing is lost, but they are delayed.

**First checks.**
- `kubectl -n supportx logs deploy/supportx-relay --tail=200`
- NATS health: [NatsDown](#natsdown), [JetStreamPending](#jetstreampending).

**Likely fixes.**
- NATS unreachable or out of storage: fix NATS, then the relay publishes the backlog.
- Authentication errors after a secret change: restart the relay so it reads the new NATS password.

## ConsumerLag

**What it means.** An event consumer has had more than 1,000 messages waiting for 15 minutes.
Its work (notifications, SLA timers, search indexing, automation) is delayed.

**First checks.**
- The `consumer` label names the consumer.
- `kubectl -n supportx logs deploy/supportx-consumers --tail=300`: slow handlers, retries, errors?
- `make events-stats` (from a workstation with access) shows each worker's heartbeat and counters.

**Likely fixes.**
- A large import or bulk change: wait, it drains by itself.
- One handler failing and retrying: fix the cause; check [DlqMessages](#dlqmessages).
- The worker is starved of CPU or the database is slow: raise its resources, or check the database.

## DlqMessages

**What it means.** Some events failed every retry and are in the dead-letter queue. Their
effect (a notification, an index update, a rule's action) has not happened.

**First checks.**
- `make dlq-list` shows each dead letter's consumer, event, attempts and error.
- The consumers worker's log around the time of the first failure.

**Likely fixes.**
- Fix the cause (a bug, a missing record, an unreachable outside system) first, then replay:
  `make dlq-replay seq=<n>`, or `make dlq-replay all=1 consumer=<name>`.
- Dead letters are kept for 30 days; replay before then.

## FanoutDropped

**What it means.** The realtime fan-out gave up on some live updates in the last 15 minutes
because a tenant's backlog limit was reached. The affected screens were told to refresh their
lists instead, so nothing is wrong on screen, but it is a sign of overload.

**First checks.**
- `kubectl -n supportx logs deploy/supportx-fanout --tail=200`
- Centrifugo: `kubectl -n supportx get pods -l app.kubernetes.io/component=centrifugo`
- Was there a bulk change (an import, a bulk update) at the time?

**Likely fixes.**
- A one-off burst from a bulk change: nothing to do.
- Repeated: Centrifugo slow or restarting; give it and the fan-out worker more resources.

## NatsDown

**What it means.** A NATS server is down or unreachable for 2 minutes (or NATS isn't scraped at
all). Events stop moving: the outbox fills, live updates and notifications stop.

**First checks.**
- `kubectl -n supportx get pods -l app.kubernetes.io/name=nats`
- `kubectl -n supportx logs supportx-nats-0 -c nats --tail=200`
- Disk: `kubectl -n supportx exec supportx-nats-0 -c nats -- df -h /data`

**Likely fixes.**
- A full volume: grow the PersistentVolumeClaim, or lower the stream limits.
- In HA, one server down: the cluster keeps working; bring the node back.
- After restoring the database, reset the streams as the restore runbook says
  ([restore.md](restore.md)).

## JetStreamPending

**What it means.** A JetStream consumer has had more than 10,000 messages pending for
15 minutes. Usually it shows up with [ConsumerLag](#consumerlag).

**First checks.**
- The `stream_name` and `consumer_name` labels say which one.
- Is the worker that reads it running? (`supportx-consumers`, `supportx-fanout`, `supportx-indexes`)
- `make events-stats`.

**Likely fixes.**
- The worker is stopped or crash-looping: fix it; it catches up by itself.
- A consumer left behind by an old release (no worker reads it): report it so it can be removed.

## PgReplicationLag

**What it means.** A PostgreSQL standby is more than 30 seconds behind the primary. If the
primary failed now, a failover would lose that much. HA installs only.

**First checks.**
- `kubectl -n supportx get clusters.postgresql.cnpg.io supportx-pg`
- The standby's log: `kubectl -n supportx logs <pod> --tail=200`
- Node disk and network load on the standby's node.

**Likely fixes.**
- A large write (an import, a migration): wait, it catches up.
- A slow disk or network on the standby's node: move the standby (delete its pod so it is
  re-created elsewhere) or fix the node.
- A standby that never catches up: CloudNativePG can re-clone it from the primary; see the
  CloudNativePG documentation on recreating an instance.

## PgArchiveFailing

**What it means.** PostgreSQL cannot archive its WAL to the backup store. Point-in-time
recovery stops at the last success, and WAL piles up on the database's disk until it fills.

**First checks.**
- `kubectl -n supportx get clusters.postgresql.cnpg.io supportx-pg -o jsonpath='{.status.conditions[?(@.type=="ContinuousArchiving")]}'`
- The Barman Cloud plugin's log in the instance pod and in `cnpg-system`.
- Can the cluster reach the backup endpoint (egress rules, DNS, certificates)?

**Likely fixes.**
- Expired or wrong credentials: update the backup credentials Secret.
- The bucket is full or gone: fix the object store.
- An egress rule missing for the backup target: add it to `networkPolicies.egress.database`
  in the app chart.

## ValkeyMemory

**What it means.** Valkey is using more than 85% of its memory limit (`maxmemory`). It runs
with `noeviction`, so at 100% every write fails: sign-ins, sessions and rate limits stop.

**First checks.**
- `kubectl -n supportx exec deploy/supportx-valkey -c supportx-valkey -- valkey-cli info memory`
  (with the password from the app Secret); in HA, the pod the alert names, container `valkey`
  (`valkeyHa.maxmemory` is the limit there).
- Has the number of sessions grown (more users, a bot signing in repeatedly)?

**Likely fixes.**
- Raise `maxmemory` in the app chart's values (and the container's memory limit with it).
- A runaway client: find it in the API logs and block it.

## ValkeyDown

**What it means.** Valkey has not answered for 2 minutes, or no Valkey reports at all (no
`redis_up` series). Sessions, sign-ins, rate limits and caches fail. In HA one pod down is
survivable (Sentinel promotes a replica), but find out why.

**First checks.**
- Single-node: `kubectl -n supportx get pods -l app.kubernetes.io/name=valkey` and
  `kubectl -n supportx logs deploy/supportx-valkey -c supportx-valkey --tail=200`
- HA: `kubectl -n supportx get pods -l app.kubernetes.io/component=valkey` and
  `kubectl -n supportx logs supportx-valkey-0 -c valkey --tail=200` (the `metrics` container
  is the exporter: read its log if only the exporter fails)
- No series at all: is the exporter running and scraped (`/targets`, job `valkey`)?

**Likely fixes.**
- Out of memory and killed: see [ValkeyMemory](#valkeymemory).
- A volume problem at start: Valkey refuses to start empty when it should have data; read the log
  and fix the volume.

## KeycloakDegraded

**What it means.** The API has reported Keycloak unreachable for 5 minutes
(`supportx_ready_degraded{dependency="keycloak"}`). People already signed in keep working; new
sign-ins, token refreshes and sign-outs fail.

**First checks.**
- `kubectl -n supportx get pods -l app.kubernetes.io/component=keycloak`
- `kubectl -n supportx logs deploy/supportx-keycloak --tail=200`
- Keycloak's database: Keycloak uses the same PostgreSQL cluster.

**Likely fixes.**
- Keycloak crash-looping or out of memory: raise its resources, restart it.
- The database down: fix PostgreSQL first.
- Keycloak fine but unreachable from the API: a NetworkPolicy or DNS problem.

## BffBreakerOpen

**What it means.** The sign-in layer's circuit breaker to Keycloak is open on an API pod while
that pod also reports Keycloak unreachable. Sign-in calls are refused at once instead of waiting.
It always comes with [KeycloakDegraded](#keycloakdegraded): fix that one.

**First checks.** As for [KeycloakDegraded](#keycloakdegraded).

**Likely fixes.** Once Keycloak answers again, the next sign-in closes the breaker by itself;
nothing else to do.

## SignInAddressesFailing

**What it means.** Some tenants' own sign-in addresses could not be registered in Keycloak for
several runs of the sign-in address job in a row. People signing in through those addresses are
refused by Keycloak.

**First checks.**
- `kubectl -n supportx get jobs -l app.kubernetes.io/component=sign-in-addresses` and the last
  failed Job's log.
- In the console, the tenants' sign-in address screen shows which addresses fail.

**Likely fixes.**
- "not set up": the job's key Secret is missing; create it with `deploy/scripts/secrets.sh`.
- Keycloak unreachable: see [KeycloakDegraded](#keycloakdegraded).
- One address refused: correct it in the tenant's settings.

## AuditVerificationFailure

**What it means.** A scheduled check of an audit chain found an entry that no longer matches the
chain: a tenant's audit log or the platform audit chain (ADR-054). The entries may have been
changed or removed outside SupportX. Treat it as a possible security incident until you know
otherwise.

**First checks.**
- The worker logs for `audit_verification_failed` around the time it fired: the entry names
  the chain (or the run) and the problem found.
- `python -m tooling.platform_audit verify` for the platform chain.
- Who had database access at that time (the database's own logs).

A restarted worker starts its counters again; a new series appears only when a check fails
again, so this alert never fires on a restart alone.

**Likely fixes.**
- Don't delete or "repair" entries. Keep the database as it is and escalate to security.
- A restore from backup that went back in time can break a chain: compare with the restore log.

## ClamavSignaturesStale

**What it means.** The malware scanner's signatures are more than 48 hours old, so new threats in
uploaded files may not be recognised. Uploads keep working.

**First checks.**
- `kubectl -n supportx get pods -l app.kubernetes.io/component=clamav` and the freshclam
  container's log.
- On air-gapped installs: when the signature mirror was last updated.

**Likely fixes.**
- Online: the scanner can't reach its mirror; check the egress policy and DNS.
- Air-gapped: import the newest signature bundle into the internal mirror.
