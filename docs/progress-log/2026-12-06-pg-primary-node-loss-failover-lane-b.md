### 2026-12-06 — PG primary node-loss failover fixes (Release 1, lane B)

**Built, not yet proven on a cluster (branch `fix/pg-failover-ha`, no migration).** The HA
smoke's PostgreSQL node-loss step failed in nightlies 45407944540 and 47020531675. Fixes: the
API's start-up waits for a database that is failing over (`wait_for_database` in
`app/core/database.py`, capped exponential back-off, `db_startup_wait_seconds` default 300, the
API startupProbe 400 s; RemovedKeysInUse and other non-transient errors still end the start);
Keycloak waits for the primary in an init container (`tooling/wait_for_db.py`, the backend
image) with a 6-minute startupProbe; the Pooler gets `server_login_retry 2` and TCP keepalives
(5/2/3); the Barman Cloud plugin is installed with preferred anti-affinity to database
primaries (its lease is not configurable; residual about 10 s when its leader shares the lost
node, docs/deployment.md). Tests: node-loss.sh waits for the whole release to settle and keeps
the Valkey master off the stopped node; failover writes get 20 s per request; the new
combined-node-loss.sh stops one node with both the primary and the Valkey master and reports the
measured time-to-write (budget 150 s until measured). The proof is three green HA dispatches in
a row (docs/PROGRESS.md, WP-014b).
