# Deployment on Kubernetes (WP-014)

How SupportX runs on Kubernetes: the Helm chart, the local k3d cluster, the images and CI.
Decisions: ADR-025, D-037, D-038. Still to come: HA and backups (WP-014b), signed release bundles
and the air-gapped installer (WP-014c), SaaS cells (WP-014d).

> **Images are INTERNAL/DEV builds.** Plain CPython with source included, labelled
> `com.extravis.supportx.distribution=internal-dev-only`. They must never be given to a customer
> and are pushed only to private registries (D-038). Customer bundles need the Nuitka build
> (ADR-009, WP-013).

## Run it locally (k3d)

Prerequisites on the Mac: Docker Desktop with at least 12 GB memory (check: `docker info`),
k3d 5.9, kubectl 1.37, Helm 4.3 (all via Homebrew). The Compose dev stack may keep running; the
cluster uses its own ports.

```bash
make cluster-up      # k3d cluster "supportx" (k3s v1.36.5) + CloudNativePG operator  (~2 min)
make deploy-dev      # build both images, import them, create secrets, install, helm test (~6 min first time)
open http://supportx.localhost:8080            # console (sign in: admin@demo.test / Admin-Demo-2026!)
open http://supportx.localhost:8080/portal/    # portal  (user@demo.test / User-Demo-2026!)
make cluster-test    # helm test again: every internal route answers, Valkey enforces auth
make cluster-tls-check  # Traefik's HTTPS entry point: TLS 1.1 refused, TLS 1.2 accepted (REQ-SEC-039)
make cluster-e2e     # all Playwright journeys against the cluster (ARGS="tests/login.spec.ts" for one)
make chart-lint      # lint + render + kubeconform for every profile, golden-file check
make cluster-down    # deletes the cluster and its data (asks for "yes")
```

`make deploy-dev` is also the upgrade: run it again after any change; it rebuilds the images and
rolls the pods. The demo users are the ones of the dev realm (docs/dev-setup.md). Keycloak's admin
console is at <http://supportx.localhost:8080/auth/admin> in the dev profile only; its password is
in the `supportx-app` Secret (`keycloak-admin-password`).

## What runs where

| Pod | Image | Copies (dev / single-node) | Ports | Probes |
|---|---|---|---|---|
| `supportx-api` (API + BFF) | supportx-backend | 1 / 1 (scales out) | 8000 http, 9464 metrics | `/api/v1/health`, `/api/v1/ready` |
| `supportx-relay` (outbox → NATS) | supportx-backend | 1 / 1 (several allowed) | 9464 | `/healthz`, `/readyz` |
| `supportx-consumers` | supportx-backend | 1 / 1 (several allowed) | 9464 | `/healthz`, `/readyz` |
| `supportx-fanout` (events → Centrifugo) | supportx-backend | **always 1** (ADR-023) | 9464 | `/healthz`, `/readyz` |
| `supportx-migrate-<revision>` (Job) | supportx-backend | once per revision | — | — |
| `supportx-web` (console `/`, portal `/portal/`) | supportx-web | 1 / 1 | 8080 | `/healthz` |
| `supportx-centrifugo` | centrifugo v6.10.1 | 1 / 1 | 8000 | `/health` |
| `supportx-keycloak` | keycloak 26.8.1 | 1 / 1 | 8080, 9000 management | `/health/*` |
| `supportx-pg-1` (PostgreSQL 16 + pgvector) | CloudNativePG | 1 / 1 | 5432 | operator |
| `supportx-pg-pooler` (PgBouncer, transaction mode) | CloudNativePG | 1 / 1 | 5432 | operator |
| `supportx-nats-0` (JetStream) | NATS chart 2.15.1 | 1 / 1 | 4222, 7777 metrics | chart |
| `supportx-valkey` (sessions, caches, rate limits; no persistence) | Valkey chart 0.12.0 | 1 / 1 | 6379, 9121 metrics | chart |

**Readiness (`/api/v1/ready`).** PostgreSQL, Valkey and NATS are required: when one does not
answer, the API pod is taken out of service (503). Keycloak is reported, not required (ADR-051):
people already signed in never need it per request, so when it does not answer `/ready` stays 200
and lists `keycloak` under `degraded`; only new sign-ins, sign-in admin changes and the
back-channel end of a sign-out wait for it (a sign-out still ends the SupportX session at once
and Keycloak's own session is ended in the background). Alert on `degraded` containing
`keycloak`. The event workers and the malware signatures are reported the same way.

Public routes (one host, D-038): `/api` → API, `/connection` + `/emulation` → Centrifugo,
`/auth` → Keycloak (`/auth/admin` only in dev), `/portal/` and `/` → web. Gateway API (Traefik on
k3s) by default; `routing.mode=ingress` for a plain Ingress.

**Start order.** The migrate Job of each Helm revision creates the roles and database
(`tooling/sql`), lets the pooler authenticate them, then runs Alembic. The API and workers of that
revision wait for it in an init container. Rolling back an upgrade (`helm rollback`) moves only the
images; the schema is never downgraded.

**Reporting role (WP-035, ADR-033).** `tooling/sql/roles.sql` also creates `supportx_report`
(NOLOGIN, NOBYPASSRLS) and grants it to `supportx_app`; reports switch to it with `SET LOCAL ROLE`
so they can only read. A DBA-managed database without the admin URL must run that part of
`roles.sql` by hand before migration 0027. On HA profiles, point `SUPPORTX_REPORTING_DATABASE_URL`
at the read replica (CloudNativePG's `-ro` service) so reports never load the primary; unset,
reports use the main database through their own small pool (single node).

## Secrets

The chart only references Secrets. `deploy/scripts/secrets.sh <namespace>` creates them with random
hex values and never overwrites an existing one (its passwords are already inside the databases).

**Upgrading to a release that adds a secret key: re-run `deploy/scripts/secrets.sh <namespace>`
before `helm upgrade`.** It only adds the missing keys. Since the security bundle B1 (#451) the
API needs `api-key-secret` (the API keys' own HMAC key) in production and refuses to start without
it, with a message saying so; keys made before keep working (re-hashed on first use, while
`session-secret` stays set). The coordinator's decision (2026-11-12): hard from the start, as
there are no customer installs yet. Once one exists, a change like this ships with a release-note
announcement and a migration path that removes nothing silently (Haider's rule).

| Secret | Keys |
|---|---|
| `supportx-app` | `app-db-password`, `migrator-db-password`, `relay-db-password`, `session-secret`, `api-key-secret` (the API keys' own HMAC key, required in production; [API keys](api/keys.md)), any `session-key-*` listed in `secrets.sessionKeys` (the sign-in key ring, D-162; [rotating it](guides/rotating-the-sign-in-key.md)), `centrifugo-token-secret`, `centrifugo-api-key`, `oidc-console-secret`, `oidc-portal-secret`, `keycloak-admin-password`, `nats-password`, `valkey-password`, `s3-access-key`, `s3-secret-key`, `seaweedfs-s3-config` (SeaweedFS's s3.json for that key pair), `audit-signing-key` (`<key id>:<base64 Ed25519 seed>`, consumers worker only; ADR-027), `temporal-db-password` (the bundled Temporal's `temporal` role, with `temporal.bundled.enabled`) |
| `supportx-db-keycloak` (basic-auth) | `username` = `keycloak`, `password` |
| `supportx-db-seaweedfs-filer` (basic-auth) | `username` = `seaweedfs_filer`, `password`: the HA SeaweedFS filers' database role (`objectStorage.seaweedfs.ha`, D-166); CloudNativePG sets the role's password from it |
| `supportx-pg-superuser` | created by CloudNativePG; used only by the migrate Job |

## Profiles

- `values-dev.yaml`: k3d, plain http on `supportx.localhost:8080`, the dev realm with demo users,
  demo tenants seeded, Keycloak admin API public, a NodePort to PostgreSQL on the host's loopback
  (127.0.0.1:25433) for the e2e suite's tools. **Never** use it anywhere else. Its fixed
  NodePorts (PostgreSQL 30032, the mail catcher 30025) sit in Kubernetes' static band
  (30000-30085), where no randomly assigned NodePort can take them first; a k3d cluster made
  before 2026-12-11 maps the old ports, so recreate it once (`make cluster-down cluster-up`).
- `values-single-node.yaml`: one k3s VM (8 vCPU / 32 GB / 500 GB), production profile, HTTPS on
  Traefik's websecure listener with your certificate Secret (plain HTTP redirected to it), the
  base realm (no users). **Internal evaluation only** until backups (WP-014b) and Nuitka images
  exist.
- `values-staging.yaml` (D-169): on top of `values-single-node.yaml`, the staging laptop: its
  LAN name, its own CA's certificate, locally built images, demo data, laptop sizes. Only with
  [the staging laptop runbook](runbooks/staging-laptop.md).
- `values-poc.yaml` (D-214): on top of `values-single-node.yaml`, the on-prem POC: one server
  with 8 vCPU / 32 GB / **200 GB SSD** (the installer's pre-flight floor; ask the customer for
  250 GB), fully offline, local AI off.
  - **Disk:** PostgreSQL 60 + 15 GiB WAL, uploads 30 GiB, NATS 10 GiB. With the OS, k3s, images
    and the kept bundle, that's about 190 GB.
  - **Backups are on:** WAL archived continuously plus a daily base backup, restorable to any
    moment within 30 days.
  - **The backup target must be the bank's own S3-compatible storage, off the server.**
    `supportx-install init` asks for it and refuses to finish without one; the file leaves it
    empty on purpose, because empty means the server's own SeaweedFS, which doesn't survive losing
    the server.
  - Uploaded files are copied to the same target nightly (WP-014c).
  - The images are today's (not Nuitka-compiled), allowed for the POC only, under a signed POC
    agreement and a time-limited licence (D-214).
- `values-ha.yaml` (WP-014b, ADR-038): three or more nodes. Two or three copies of every stateless
  component, PostgreSQL with one primary and two standbys, two PgBouncer copies, a three-server
  NATS cluster and Valkey with Sentinel. Copies sit on different nodes, each with a
  PodDisruptionBudget. **Install the CloudNativePG operator with two copies on different nodes**
  (`replicaCount=2`, a hostname spread; `deploy/k3d/prereqs.sh` shows how). With one copy,
  losing its node stops the database failover until Kubernetes moves the operator pod, about
  five minutes later.

  **What runs how many copies in the HA profile.** "Spread" means required pod anti-affinity on
  `kubernetes.io/hostname` (`ha.antiAffinity: hard`): two copies never share a node, so a lost
  node takes at most one. `deploy/k3s/ha-preflight.sh` checks the rows marked *(preflight)*.

  | Component | Copies | How it survives a lost node |
  |---|---|---|
  | API | 3 to 6 (HPA, minimum 3), spread | the others serve; PodDisruptionBudget |
  | Web | 2, spread | the other serves |
  | Outbox relay | 2, spread | both share the outbox (`FOR UPDATE SKIP LOCKED`) |
  | Event consumers | 2, spread | both share each durable consumer |
  | SLA timers (Temporal worker) | 2, spread | both share the task queue; a repeated task is a no-op |
  | Workflow timers (Temporal worker) | 2, spread | the same |
  | Keycloak | 2, spread | Infinispan shares sessions between the copies |
  | Centrifugo | 3, spread | the Valkey engine (through Sentinel) links the copies |
  | Temporal (bundled) | 2, spread | the server pods share the shards (membership) |
  | Valkey + Sentinel | 3, spread | Sentinel promotes a replica (below) |
  | PostgreSQL (CloudNativePG cluster) | 3 instances, required anti-affinity *(preflight)* | CloudNativePG promotes a standby |
  | PgBouncer pooler | 2, spread | the other copy; dead server links dropped in 10 s (11 s when idle, keepalives); a failed login to the server retried after 2 s (below) |
  | NATS | 3 servers, required anti-affinity *(preflight)* | JetStream keeps quorum (2 of 3); streams keep 3 replicas |
  | ClamAV | 2, spread | the Service balances scans over both; their signature pulls are staggered |
  | CoreDNS (k3s) | 2, spread *(preflight)* | `deploy/k3s/cluster-dns-ha.sh` (below) |
  | Traefik (k3s) | 2, spread *(preflight)* | `deploy/k3s/traefik-ha.yaml` (below) |
  | NodeLocal DNSCache | 1 per node *(preflight)* | `deploy/k3s/node-local-dns.sh` (below); each node's pods use their own node's cache |
  | CloudNativePG operator | 2, hostname spread *(preflight)* | `deploy/k3d/prereqs.sh` shows how |
  | Barman Cloud plugin | 2, hostname spread, preferably off any database primary's node | the same; the operator blocks a cluster's changes, failover included, while its plugin is unreachable (residual cost below) |
  | SeaweedFS masters (bundled object storage) | 3 (one raft group), required anti-affinity *(preflight)* | raft elects a new leader among the other two (2 of 3); PodDisruptionBudget keeps 2 |
  | SeaweedFS volume servers | 3, required anti-affinity *(preflight)* | every file has **2 copies** on two servers on two nodes (replication `001`, *preflight*); the leader re-makes missing copies (`volume.fix.replication`, every 17 minutes) |
  | SeaweedFS filers with the S3 gateway | 2, required anti-affinity | the other filer serves through the same `supportx-seaweedfs` Service; their metadata is in the PostgreSQL cluster above (own database and role) |
  | **Single copy, and why that is acceptable** | | |
  | Realtime fan-out | 1 (ADR-023: merge windows and per-tenant rate limits are in memory) | fast eviction *(preflight)*: evicted 30 s after its node goes NotReady (`ha.fastEvictionSeconds`), so it runs again elsewhere about 50 s after the loss instead of five minutes. Meanwhile live updates pause; screens reconcile by refetch when their realtime connection returns (architecture.md §8.3). The node-loss test checks that it moves and that events reach it again. |
  | Custom field index worker | 1 (D-088: one builder, behind an advisory lock) | background work only; fast eviction as the fan-out *(preflight)* |
  | local-path-provisioner (k3s) | 1 | only creates new volumes; local volumes are bound to their node anyway |
  | metrics-server (k3s) | 1 | only feeds the HPA, which keeps its current count meanwhile |
  | cert-manager | 1 | renewals start days before expiry; its webhook matters only while certificate resources are applied |

  **Object storage: the bundled SeaweedFS, replicated (D-166).** With `values-ha.yaml` the
  bundled SeaweedFS (`objectStorage.mode: seaweedfs`) runs SeaweedFS's own replication
  (`objectStorage.seaweedfs.ha`) instead of the single pod of the single-node profile: three
  masters, three volume servers and two filers running the S3 gateway, each on its own node,
  behind the same `supportx-seaweedfs:8333` Service, so the app's settings do not change. Every
  file is written to two volume servers (replication `001`; `002` keeps three copies and needs
  every volume server up to write), so a lost node loses no file, and uploads and downloads go on
  within a minute (the object-storage node-loss test below). The filers keep the file tree in the
  release's CloudNativePG cluster: its own database (`seaweedfs_filer`) and role
  (`seaweedfs_filer`), which may sign in to that database only (pg_hba) and has no other rights.
  Because it is the same cluster, the file tree is in the same database backups and comes back
  with the same restore (the restore drill checks it). While the database fails over, file
  reads and writes pause with the rest of SupportX.

  **Sizing:** plan the volume servers' disks for twice the stored files with `001` (three times
  with `002`), plus room to re-make the copies of one lost server on the others. Set
  `objectStorage.seaweedfs.ha.volume.storage.size` per server accordingly.

  **Your own S3-compatible store stays supported.** An HA install may instead point the chart
  at its own highly available S3-compatible store (a MinIO cluster, NetApp StorageGRID or ONTAP
  S3, Ceph RGW, or a cloud S3); then no SeaweedFS is installed at all:

  ```yaml
  objectStorage:
    mode: external                  # no bundled SeaweedFS is installed
    bucket: supportx                # created beforehand
    region: us-east-1
    external:
      endpoint: https://s3.internal.example.com
  ```

  with the access keys in the app Secret (keys `s3-access-key`, `s3-secret-key`). With backups
  on, the database backups then go to that store too (`postgresql.cnpg.backup`, a separate bucket
  and credentials recommended), and it must encrypt at rest: `postgresql.cnpg.backup.encryption`
  (`auto`, the default, asks for AES256) or `encryptionByBucketPolicy: true`; the chart refuses a
  target left unencrypted on purpose (Backups).

  **Replication is not a backup.** Two copies mean a lost server or disk loses nothing. A file
  deleted or overwritten (by a person, a bug or an attacker) is deleted or overwritten in every
  copy at once, though. The file-store backup (the offsite rclone copy, audit gap #1) is still
  needed, as it is with an external store.

  **Upgrade note for existing HA installs.** `values-ha.yaml` now turns the replicated store
  on, so an HA release upgraded with it starts the new store **empty**: follow the steps below in
  a maintenance window. To upgrade the rest first, keep the old store with
  `--set objectStorage.seaweedfs.ha.enabled=false`. The preflight then warns that the
  single-copy store runs under HA, and `HA_PREFLIGHT_STRICT=1` fails, until the move is done.

  **Moving an existing single-copy install to HA.** The chart does not move files from the
  single SeaweedFS pod to the replicated topology: the two are different stores (the filers'
  metadata moves into PostgreSQL), and switching `objectStorage.seaweedfs.ha.enabled` on an
  installed release starts the replicated one empty. Move the files by hand, in a maintenance
  window, with rclone (approved, D-038), not automated:

  1. Before the upgrade, stop uploads (scale the API and the consumers worker to 0) and copy the
     bucket out of the old store, through a port-forward to its S3 port
     (`kubectl -n supportx port-forward svc/supportx-seaweedfs 8333:8333`), to a disk or another
     S3 bucket with room for it: `rclone copy old:supportx /backup/supportx`, with an rclone
     remote `old` of type `s3`, provider `SeaweedFS`, endpoint `http://127.0.0.1:8333` and the
     app Secret's `s3-access-key` / `s3-secret-key`. Keep the old pod's volume until the end.
  2. Upgrade with `values-ha.yaml`; wait until `deploy/k3s/ha-preflight.sh` passes.
  3. Copy the bucket into the new store through the same Service name (now the filers):
     `rclone copy /backup/supportx new:supportx`.
  4. Verify every object, size and checksum: `rclone check /backup/supportx new:supportx`
     (and `rclone check old:supportx new:supportx` while the old store can still be reached). It
     must report 0 differences before the API is scaled back up.
  5. Only then delete the old pod's volume (`data-supportx-seaweedfs-0`), with the product
     owner's confirmation (CLAUDE.md rule h).

  The database backups (`backups/postgres` in the same bucket, in dev) are files like any
  other: copy them too, or start a fresh backup chain after the move.

  **Cluster DNS: at least two copies on different nodes (k3s ships one).** With one copy, losing
  its node stops every name lookup in the cluster until Kubernetes re-creates the pod, about
  five minutes later (the 300 s unreachable eviction). Valkey's sentinels find each other and
  their master by hostname, so meanwhile they keep entering TILT, no quorum forms, and once the
  replicas' links have been down that long no replica is good enough to promote: Valkey stays
  down until the node returns (Cluster run 43082299609). On k3s, run
  `deploy/k3s/cluster-dns-ha.sh` before installing and after every k3s upgrade. It runs

  ```
  kubectl -n kube-system scale deploy/coredns --replicas=2
  kubectl -n kube-system patch deploy/coredns --type=strategic -p '{"spec":{"template":{"spec":{"affinity":{"podAntiAffinity":{"requiredDuringSchedulingIgnoredDuringExecution":[{"labelSelector":{"matchLabels":{"k8s-app":"kube-dns"}},"topologyKey":"kubernetes.io/hostname"}]}}}}}}'
  kubectl -n kube-system rollout status deploy/coredns --timeout=300s
  ```

  and fails unless two ready copies sit on two nodes. k3s's CoreDNS is a plain manifest, not a
  Helm chart, so a `HelmChartConfig` does not reach it. At every start k3s rewrites
  `server/manifests/coredns.yaml` and applies it again, but as a three-way merge against the last
  applied copy: fields the manifest never set (it sets neither replicas nor affinity) are left
  as they are, so a restart keeps both. The HA job proves it on every run (`make
  cluster-ha-dns-restart` restarts the server and checks). A k3s upgrade whose manifest starts
  setting either would reset it, hence the re-run after upgrades. We did not take the
  `coredns.yaml.skip` or `--disable coredns` route: either freezes CoreDNS at our own copy, so k3s
  upgrades (security fixes included) no longer reach it. On a customer-managed cluster (any
  other distribution), do the same to its DNS deployment: two or more copies with required pod
  anti-affinity (or a `DoNotSchedule` topology spread) on `kubernetes.io/hostname`. kubeadm,
  RKE2 and managed clusters usually run two copies already; check where they run.

  **Traefik: two copies on different nodes (k3s ships one).** Every request into SupportX
  passes the ingress. With k3s's one Traefik copy, the node-loss test's stopped agent held it:
  the pod stayed "Running" until the 300 s eviction and no client request was answered for 90 s,
  although the API pods were healthy. k3s installs Traefik as a Helm chart, so a
  `HelmChartConfig` reaches it. On a k3s HA install, on every server:

  ```
  sudo cp deploy/k3s/traefik-ha.yaml /var/lib/rancher/k3s/server/manifests/traefik-config.yaml
  bash deploy/k3s/traefik-ha.sh      # waits until two ready copies run on two nodes, else fails
  ```

  If that folder already holds a `HelmChartConfig` named `traefik` (k3s keeps one per chart),
  merge the file's values into it instead. It keeps the Gateway API and streaming settings, and
  adds `deployment.replicas: 2`, required pod anti-affinity on `kubernetes.io/hostname` and a
  PodDisruptionBudget (the Traefik chart's own keys; k3s v1.36.5 bundles chart 40.1.0). k3s
  re-applies the file at every start and its own Traefik manifest sets neither replicas nor
  affinity, so both survive restarts and upgrades. The k3d HA cluster in CI installs this same
  file (`deploy/k3d/cluster-ha.yaml`). On another distribution, run your ingress controller with
  two or more copies on different nodes.

  **NodeLocal DNSCache: a DNS cache on every node (D-163).** Two CoreDNS copies keep names
  resolving, but when a node is lost its copy stays behind the kube-dns Service until the node
  goes NotReady (about 20 s). Lookups that land on it time out meanwhile. Valkey's sentinels
  resolve synchronously, so they stall long enough to enter TILT, a fixed 30 s pause before they
  may fail over: failover took about 50 s (Cluster runs 43153098860, 43157246881). A cache on
  every node answers SupportX's names from memory and sends misses to CoreDNS over TCP, which
  fails fast on a dead copy; failover then takes about 15 s and the node-loss tests allow 60 s
  and fail on any TILT. After `cluster-dns-ha.sh`, and after every k3s upgrade:

  ```
  bash deploy/k3s/node-local-dns.sh   # waits for a ready cache on every node and a lookup through it
  ```

  It runs in transparent mode: the cache takes the kube-dns address on each node, so pods keep
  their DNS settings and no k3s or kubelet flag changes. That needs kube-proxy in iptables mode,
  k3s's default (the script refuses ipvs mode, and the preflight warns). All of k3s's own
  CoreDNS settings still decide every answer: misses go to CoreDNS through a second Service,
  `kube-dns-upstream`. The image (`registry.k8s.io/dns/k8s-dns-node-cache`, Apache-2.0) is
  pinned by digest in `values.yaml` (`images.nodeLocalDns`), so the air-gapped mirror carries
  it; `IMAGE_REGISTRY=<mirror>` points the script at the mirror. On a clean stop the cache
  removes its rules and pods reach CoreDNS directly. A crashed cache leaves its rules until the
  kubelet restarts it, within seconds, and that node's lookups fail meanwhile. On another
  distribution, use its NodeLocal DNSCache add-on (most managed clusters offer one).
  The cache runs on the node's own network: it listens on port 53 (UDP and TCP) of
  169.254.20.10 and the kube-dns address, its health check on 169.254.20.10:8080, and its
  Prometheus metrics on port **9253 of every node address**. A host firewall must let the API
  server (for the script's check) and your Prometheus reach 9253 from inside the cluster
  network only.
  With the egress allow-list on, pods reach the cache from their node's network, not CoreDNS's
  pods: `values-ha.yaml` lists its addresses (`networkPolicies.egress.dnsAddresses`:
  169.254.20.10 and k3s's default kube-dns address 10.43.0.10). If your kube-dns address
  differs, list yours. The script says so, and the preflight checks.

  **Preflight.** `deploy/k3s/ha-preflight.sh` checks a cluster for the HA profile, read-only: three
  or more schedulable nodes, cluster DNS ready on two or more nodes, the CloudNativePG operator
  ready on two or more nodes, Traefik ready on two or more nodes, NodeLocal DNSCache ready on every
  schedulable node and kube-proxy not in ipvs mode. Once SupportX is installed in
  `SUPPORTX_NAMESPACE` (default `supportx`) it also checks the release: NATS servers and PostgreSQL
  instances each on distinct nodes, the fast-eviction tolerations on the fan-out and index workers,
  with the egress allow-list on the cache's addresses in it, and the bundled SeaweedFS when it
  runs: three masters on distinct nodes, volume servers on two distinct nodes or more, and a
  default replication of `001` or `002` (read from the master pods' own arguments); the
  single-copy SeaweedFS under HA is a warning. External object storage is skipped. Each unmet
  requirement prints a WARNING and how to fix it (exit 0; `HA_PREFLIGHT_STRICT=1` fails on any
  warning, as `make cluster-up-ha` does before the install and `make cluster-ha-preflight` after
  it). Run it before the install, after it, and after any cluster upgrade. `helm install` with
  `values-ha.yaml` also warns in its notes when `kube-system/coredns` runs one copy.

  **Node-monitor grace period: 20 s recommended (not required).** Until Kubernetes marks a lost
  node NotReady (the controller manager's `node-monitor-grace-period`, about 40-50 s by default),
  Services keep routing to its pods: a dead CoreDNS copy swallows part of the cluster's DNS
  queries, and the PgBouncer pooler and API copies on it keep getting requests. With 20 s these
  endpoints drop in about 20 s. Pods are still evicted only after the default 300 s
  not-ready/unreachable toleration, so a short network blip marks a node NotReady for a moment
  without moving any workload. On k3s use `deploy/k3s/config-ha.yaml`
  (`kube-controller-manager-arg: [node-monitor-grace-period=20s]` in each server's
  `/etc/rancher/k3s/config.yaml`); the k3d HA cluster in CI runs it. On a customer-managed
  cluster, set the same flag on kube-controller-manager if your platform allows it (managed
  services often don't). 20 s is twice the kubelet's 10 s status renewal; don't go lower.
  `ha-preflight.sh` can't read this setting (the controller manager runs inside k3s, not as a
  pod), so it doesn't check it.

  **The operator's rule: the DNS failover window must fit inside 10 × Sentinel's down-after.**
  Valkey Sentinel resolves hostnames synchronously, about 4 s blocked per pass while a CoreDNS
  endpoint is dead, so it enters TILT and notices a lost master late. It then promotes only a
  replica whose link has been down for less than 10 × `valkeyHa.downAfterMilliseconds` plus the
  master's SDOWN age: 100 s with our 10 s. The cluster's DNS failover window (roughly the
  node-monitor grace period, until a lost node's CoreDNS endpoint drops) has to fit inside it. In
  Cluster run 43148329223 SDOWN came 77 s after the node stop, past the 50 s that down-after 5 s
  allowed, and every failover aborted (`-failover-abort-no-good-slave`). **Anyone raising the
  grace period or lowering down-after must keep this true**, or a failover after a node loss can
  abort for good. An aborted failover is retried after 2 × `failoverTimeoutMilliseconds` (30 s,
  so 60 s later).

  **What to expect today: about 1 minute of failover after a node loss** (Valkey's new master
  and the sessions writing again; PostgreSQL promotes in under a minute too). While a lost
  node's CoreDNS endpoint is still listed (about 20 s), lookups that reach it time out; Sentinel
  resolves hostnames synchronously, so the stall puts it in TILT, a fixed 30 s pause, before it
  fails over. A node-local DNS cache (NodeLocal DNSCache, next in the HA work) removes that stall
  and brings failover down to about 15 s. The HA tests allow 90 s until then.

  Valkey's pods look names up with `ndots 1`, a 1 s timeout and 2 attempts (`dnsConfig` in
  `templates/valkey-ha.yaml`), and name every peer in full
  (`<pod>.supportx-valkey-headless.<namespace>.svc.<cluster domain>`, the domain read from the
  pod's own search list): one query per name that fails fast, so a short DNS blip never stalls a
  sentinel into TILT.

  Measured on the k3d HA cluster (node-loss test, 2026-11-04): the agent with the primary is
  stopped; a standby is promoted after about 70 s, and the same signed-in session writes again
  about 30 s after that.

  **Losing the node with PostgreSQL's primary (2026-12).** What is guaranteed: CloudNativePG
  promotes a standby on another node; a signed-in session keeps its sign-in (sessions live in
  Valkey) and writes again once the new primary takes connections. Replication is asynchronous
  (no synchronous standbys configured), so a transaction committed in the last moments before
  the loss and not yet streamed to the promoted standby can be lost. Requests made meanwhile get
  a labelled "database unavailable" answer, never a hang past the request bound. What makes
  that hold, and why (nightlies 45407944540 and 47020531675 failed here):
  - **Pods that start during the failover wait instead of exiting.** The API's start-up retries
    its one database step (the key check) while the database is not there yet (connection
    refused or lost, PostgreSQL starting or shutting down, PgBouncer's SQLSTATE 08 answers, a
    DNS miss), with back-off from 1 s up to 10 s, for at most `SUPPORTX_DB_STARTUP_WAIT_SECONDS`
    (300 s by default); any other error, a removed key above all, still ends the start at once.
    Its startupProbe allows 400 s. **Troubleshooting:** PgBouncer reports its own configuration
    errors (a wrong database name or user behind the pooler) as SQLSTATE 08P01 too, so a
    mis-set pooler makes the API wait the full 300 s before it stops; the `database_not_ready`
    log lines during that wait name the code. Keycloak 26 has no retry while it boots, so a new Keycloak
    pod first waits until the primary answers (init container `wait-for-database`, the backend
    image's `tooling/wait_for_db.py`: PostgreSQL's SSLRequest, no credentials); its startupProbe
    allows 6 minutes. A Keycloak container that restarts in place still relies on the kubelet's
    back-off. During a failover the `-rw` Service has no endpoint for about 24 s.
  - **PgBouncer recovers within seconds** (`postgresql.cnpg.pooler`, every profile):
    `server_login_retry: 2` (PgBouncer's default 15 s refused every new client for 15 s after
    one failed login to the old primary), `tcp_keepalive: 1`, `tcp_keepidle: 5`,
    `tcp_keepintvl: 2`, `tcp_keepcnt: 3` (an idle server connection to a vanished node is
    dropped about 11 s after its last traffic), and in the HA profile `tcp_user_timeout: 10000`
    (a query sent on such a connection gives up after 10 s, then the next one uses a live
    server). All are in CloudNativePG 1.30's list of PgBouncer parameters a Pooler may set
    (CloudNativePG docs, "Connection pooling", PgBouncer configuration options).
  - **The Barman Cloud plugin's hand-over (backups on).** Only the plugin copy holding the leader
    lease serves the operator, and the operator reconciles nothing, failover included, while it
    cannot reach the plugin. Losing the leader's node costs the lease (controller-runtime's
    defaults: 15 s lease, renewed every 2 s; neither the plugin's chart 0.8.1 nor its `operator`
    command can change them) plus the operator's next attempt (a blocked plugin call ran into a
    7 s deadline). That overlaps Kubernetes noticing the lost node (about 20 s), which failover
    waits for anyway. **Residual cost: 0 s when the plugin leader is on another node; about
    10 s when it shares the lost node (measured 9 s, nightly 47020531675: lease taken 17 s after
    the stop, failover started 27 s after it); allow up to about 20 s.** The plugin is installed
    with preferred anti-affinity to every CloudNativePG primary (`deploy/k3d/prereqs.sh`), which
    narrows this but cannot rule it out: it applies when a plugin pod is scheduled, while a
    later failover moves the primary and never the plugin.
  - **Measured end to end:** the HA smoke stops one node with both the primary and the Valkey
    master on it, on purpose (`make cluster-ha-combined-node-loss`), and prints the seconds from
    the stop until the session writes again: 86, 50 and 57 s in the first three runs, against a
    budget of 120 s, tightened again as nightlies add measurements.

  **Valkey failover and readiness.** Sentinel learns a master's replicas only from the master's
  INFO, which it reads every 10 s (fixed in Valkey). A master stopped before its sentinels saw
  its replicas cannot fail over: every attempt aborts with `-failover-abort-no-good-slave` until
  it is back. So a Valkey pod becomes Ready only once its own sentinel knows it in its role
  (`ready.sh` in `templates/valkey-ha.yaml`): a replica when it is synced and its sentinel lists
  it, a master when its sentinel lists every replica connected to it. After that first readiness
  only the server counts, so a sentinel that restarts never makes Valkey unready; a promotion,
  a demotion or a container restart gates again. `kubectl describe pod` shows what a pod waits
  for. Planned restarts, rolling updates and drains (which wait for Ready) are therefore covered.
  **The remaining gap:** an unplanned crash of a master within about 10 s of a fresh start, before
  the sentinels' next INFO, can still miss the failover until that pod is back. No data is lost
  (a pod never starts as an empty master while a peer may hold data), but Valkey is unavailable
  meanwhile; Kubernetes restarts the pod, and it rejoins.

## Front load balancer (HA installs)

In an HA install on k3s, every node answers on the ingress ports (80/443): k3s's ServiceLB
forwards each node's port to the Traefik Service, and inside the cluster kube-proxy only routes
to Traefik copies that are Ready, on any node. The one place a lost or just-rejoined node can
still drop requests is **in front of the cluster**: a load balancer (or DNS round robin) that
keeps sending to a node that is down, or that has just come back and whose forwarding rules are
still syncing (a few seconds after k3s starts on it).

So the external load balancer in front of the nodes **must health-check every node's ingress
port** and stop sending to a node that fails, for example:

- a TCP check on each node's port 443 (or 80) every 2-5 s, marking a node down after 2 failures
  and up again after 2 successes;
- or, better, an HTTP check through the ingress to `https://<your host>/api/v1/health` with the
  `Host` header set (expects 200), so a node whose Traefik or routing is not ready is skipped.

DNS round robin without health checks is not enough for HA: clients keep a dead node's address
until their cache expires. `deploy/k3s/ha-preflight.sh` prints this as a reminder; it cannot see
your load balancer. In CI, k3d's own front proxy does not health-check, so the HA tests allow a
node that just rejoined up to 30 s before the session must write again, and print how long it
took (`write_after_return`, deploy/k3d/ha-lib.sh).

## Transport security

What is encrypted on each hop, per profile (audit row 5). "Verified" means the client checks the
server's certificate against a known CA and the host name it dialled.

| Hop | dev (k3d) | single-node | HA |
|---|---|---|---|
| Browser to gateway | plain http (local only) | **HTTPS** (TLS 1.2+), HTTP answers 301 to https | **HTTPS** (TLS 1.2+), HTTP answers 301 to https |
| App, Centrifugo to Valkey (servers and sentinels) | plain (bundled single Valkey) | plain (bundled single Valkey) | **TLS only, verified** (internal CA) |
| App to NATS; NATS server to server (routes) | plain | plain (one server) | **TLS, verified** (internal CA); routes mutual TLS |
| App, workers, migrate Job to PostgreSQL (through PgBouncer, or direct) | encrypted, not verified (asyncpg's default) | encrypted, not verified (until the HA run proves verification) | **verify-full** (CloudNativePG's CA) |
| PgBouncer to PostgreSQL | TLS, CA checked (CloudNativePG's own) | same | same |
| Keycloak, Temporal to PostgreSQL | as their defaults (not changed here) | same | same |

### Browser to gateway (routing.tls)

On by default in every profile but `values-dev.yaml`. The Gateway gets two listeners: HTTPS
(`routing.gateway.tlsListenerName`, Traefik's websecure entrypoint 8443) carrying every route, and
plain HTTP (`listenerName`, 8000) whose only route is a `RequestRedirect` to https with status
301. `routing.tls.redirectHttp: false` drops the HTTP listener altogether. The certificate:

- **Your own (on-prem):** create a `kubernetes.io/tls` Secret in the release namespace
  (`kubectl -n supportx create secret tls supportx-tls --cert=fullchain.pem --key=key.pem`) and
  set `routing.tls.secretName=supportx-tls`. The older `routing.gateway.tlsSecret` still works.
  Renewing it is replacing the Secret; Traefik picks the new one up by itself.
- **From cert-manager:** set `routing.tls.issuerRef` (`{name: ..., kind: ClusterIssuer}`); the
  chart asks for a Certificate for `routing.hostnames` (or `publicUrl`'s host) in
  `<release>-tls` (or `routing.tls.secretName`), and cert-manager renews it.

The chart refuses TLS without either, and TLS with an `http://` `publicUrl`. Where a load
balancer in front already terminates TLS, set `routing.tls.enabled: false` and keep `publicUrl`
`https://`. `routing.gateway.protocol` is gone: the chart refuses it and names
`routing.tls.enabled` instead.

**Ingress mode** serves the same Secret, and with TLS on it never serves the app over plain HTTP,
since a first visit could otherwise sign in over http before HSTS applies:

- `className: traefik`: the routes are on the `websecure` entry point only, so plain HTTP has
  no route. For a 301 as well, turn on Traefik's own entry-point redirect
  (`ports.web.redirections.entryPoint: {to: websecure, scheme: https}` in its values).
- `className: nginx`: `ssl-redirect` and `force-ssl-redirect`, so plain HTTP answers 308 to
  https.
- Any other class: the chart refuses to render until you make that controller redirect or
  refuse http yourself and set `routing.ingress.enforcesHttps: true`.

### TLS versions and ciphers (REQ-SEC-039)

**Install requirement: SupportX needs TLS 1.2 or newer on every public endpoint; TLS 1.0 and 1.1
are refused.** TLS ends at the gateway (or a load balancer in front of it). Behind it the web
pods' nginx (`deploy/images/nginx.conf`, port 8080), the API, Keycloak and Centrifugo speak plain
HTTP inside the cluster, so the gateway's settings are the ones a browser meets.

**Bundled Traefik (k3s).** Each Traefik `HelmChartConfig` the repo ships sets Traefik's `default`
TLS option: `minVersion: VersionTLS12`, and for TLS 1.2 only ECDHE key exchange with AES-GCM or
ChaCha20-Poly1305 (TLS 1.3's suites are fixed). Install the file of your profile as
`/var/lib/rancher/k3s/server/manifests/traefik-config.yaml` on every server (k3s re-applies it at
each start; merge it into a `HelmChartConfig` named `traefik` you already keep there):

| Profile | File |
|---|---|
| single-node (and the local k3d cluster) | `deploy/k3d/traefik-config.yaml` |
| HA (and the k3d HA cluster) | `deploy/k3s/traefik-ha.yaml` (above, Profiles) |
| staging laptop | `deploy/staging/traefik-config.yaml` |

Why Traefik's `default` option and not a setting in this chart: Traefik's Gateway API provider
(Traefik 3.7.1, which k3s v1.36.5 bundles as chart 40.1.0) ignores a Gateway listener's
`tls.options`, and every route it builds for an HTTPS listener uses the `default` option
([TLSOption reference](https://doc.traefik.io/traefik/v3.7/reference/routing-configuration/kubernetes/crd/tls/tlsoption/);
Traefik's `pkg/provider/kubernetes/gateway`). That option is cluster-wide and belongs to
Traefik's own configuration, so the chart has no `routing.tls.minVersion` value: it would set
nothing. Only one TLSOption named `default` may exist in the whole cluster; with two, Traefik
drops both and logs an error (its built-in default is still TLS 1.2, but the cipher list is
lost). `sniStrict` stays off: it would close connections that send no server name or one no
certificate covers (a load balancer's TLS health check, an address typed as an IP) and does
nothing for the protocol floor.

**Your own gateway, ingress or load balancer.** Set the same floor there:

- **Traefik 3 elsewhere** (Gateway API or Ingress): a `TLSOption` named `default` in Traefik's
  namespace (or `tlsOptions.default` in its Helm values, as in the files above):
  ```yaml
  apiVersion: traefik.io/v1alpha1
  kind: TLSOption
  metadata: {name: default, namespace: traefik}
  spec:
    minVersion: VersionTLS12
    cipherSuites: [TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256, TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256,
      TLS_ECDHE_ECDSA_WITH_AES_256_GCM_SHA384, TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384,
      TLS_ECDHE_ECDSA_WITH_CHACHA20_POLY1305_SHA256, TLS_ECDHE_RSA_WITH_CHACHA20_POLY1305_SHA256]
  ```
- **ingress-nginx:** the controller's ConfigMap, for every Ingress it serves (there is no
  per-Ingress annotation for it): `ssl-protocols: "TLSv1.2 TLSv1.3"` (its default; check nobody
  added `TLSv1.1`) and, if you narrow the ciphers, `ssl-ciphers`.
- **Another Gateway API implementation:** its own TLS policy (for example Envoy Gateway's
  `ClientTrafficPolicy` with `tls.minVersion: "1.2"`).
- **A cloud load balancer that terminates TLS:** a TLS policy with 1.2 as the minimum, for
  example AWS `ELBSecurityPolicy-TLS13-1-2-2021-06`, a Google Cloud SSL policy with
  `--min-tls-version=1.2`, Azure Application Gateway `AppGwSslPolicy20220101`.

**Check it:** `bash deploy/k3d/tls-check.sh supportx.example.com:443` from any machine with
OpenSSL. It makes three handshakes and judges each by the exit code and the TLS alert number:
TLS 1.1 must be refused with alert 70 (protocol_version), TLS 1.2 must complete, and TLS 1.2
with `AES128-SHA` must be refused with alert 40 (handshake_failure). Exit 0 all held, 1 one
failed, 2 inconclusive (this OpenSSL cannot offer TLS 1.1, so nothing was proven). Without an
argument it port-forwards k3s's Traefik (`make cluster-tls-check`); the Cluster workflow runs it
in the `smoke` and `ha-smoke` jobs, and `make chart-lint` fails if a shipped Traefik file loses
`minVersion: VersionTLS12`.

### PostgreSQL (postgresql.tls.verify)

CloudNativePG always serves TLS, with its own CA (Secret `<release>-pg-ca`, keys `ca.crt` and
`ca.key`), and its PgBouncer connects to PostgreSQL with that CA checked. What `postgresql.tls`
adds is the app's side: with `verify: true` the API, the workers and the migrate Job connect
sslmode verify-full (`SUPPORTX_DATABASE_SSL_ROOT_CERT`, the chain checked against that CA and the
host name against the certificate). They reach PostgreSQL through the pooler
(`<release>-pg-pooler`), and CloudNativePG's PgBouncer serves the cluster's server certificate, so
the chart adds the pooler's names to it (`spec.certificates.serverAltDNSNames`); the relay and the
index worker go straight to `<release>-pg-rw`, which the operator's certificate already names.
Pods mount `ca.crt` alone.

On in `values.yaml` and `values-ha.yaml`. `values-single-node.yaml` and `values-dev.yaml` keep
it off for now (encrypted, unchecked, as before): it is proven on the HA cluster first, then
turned on for single-node.

**External database:** set `postgresql.mode: external`, `postgresql.tls.verify: true` and
`postgresql.external.caSecret` to a Secret in the release namespace holding your server's CA as
`ca.crt` (`kubectl -n supportx create secret generic db-ca --from-file=ca.crt=root.pem`); the
host names in `postgresql.external.host` and `poolerHost` must be in the server's (and your
pooler's) certificate. The chart refuses verification without that Secret; a server without TLS
needs `postgresql.tls.verify: false`, knowingly.

### The internal CA (internalTls)

The in-cluster servers that speak TLS get their certificates from cert-manager (a prerequisite of
these profiles, like the CloudNativePG operator; `deploy/k3d/prereqs.sh` installs it with
`BACKUP_PLUGIN=1`). By default the chart makes its own CA (`templates/internal-tls.yaml`): a
self-signed root, valid ten years, kept only in the Secret `<release>-internal-ca`, and an Issuer
`<release>-internal-ca` signing one-year server certificates that cert-manager renews 30 days
before they end. Pods mount that Secret's `ca.crt` alone, never its key.

**Your own PKI (on-prem):** set `internalTls.issuerRef` to a cert-manager Issuer or ClusterIssuer
of yours (a CA issuer on your intermediate, Vault, ...) and `internalTls.caSecret` to a Secret in
the release namespace whose `ca.crt` is the root it chains to. The chart then makes no CA of its
own. Internal TLS needs cert-manager (the chart creates its Certificate objects); a cluster
without it turns the internal TLS switches off and keeps only the NetworkPolicies between pods.

| Secret | Holds | Made by |
|---|---|---|
| `<release>-internal-ca` (or `internalTls.caSecret`) | the internal root (`ca.crt`; `tls.key` only for the chart's own) | cert-manager, or you |
| `<release>-valkey-tls` | every Valkey pod's server and sentinel certificate: `*.<release>-valkey-headless[.<ns>.svc[.cluster.local]]`, `localhost`, `127.0.0.1` | cert-manager |
| `supportx-nats-tls` (`nats.config.nats.tls.secretName`) | the NATS servers' certificate, for clients and routes: `<release>-nats[.<ns>[.svc[.cluster.local]]]`, `*.<release>-nats-headless[...]` | cert-manager |

### Valkey (valkeyHa.tls)

On in `values-ha.yaml`. Every server and sentinel listens on TLS only, on the usual ports
(6379, 26379; `port 0`, no plaintext listener), replication and the sentinels' own connections
included (`tls-replication yes`). Clients prove themselves with the password, so no client
certificate is asked for (`tls-auth-clients no`). Valkey rereads its certificate files every
`valkeyHa.tls.reloadIntervalSeconds` (an hour), so a renewal needs no restart. The API and the
workers connect with `valkeys://` and `SUPPORTX_VALKEY_TLS_CA_FILE` (the CA; the host name is
checked: the sentinels announce each server by its pod name, which the certificate lists), and
Centrifugo's engine with `tls` and `sentinel_tls`. The chart's scripts reach their own servers
through `vcli` (`templates/valkey-ha.yaml`, `common.sh`), which adds `--tls --cacert`; from a
shell in a pod: `. /scripts/common.sh; vcli -p 26379 SENTINEL masters`. The single-node and dev
profiles keep the bundled single Valkey, plaintext inside the namespace's NetworkPolicy.

### NATS (nats.config.nats.tls)

On in `values-ha.yaml`, for the clients and between the servers. The app connects with `tls://`
and `SUPPORTX_NATS_TLS_CA_FILE`; the host name checked is the URL's (`<release>-nats`, which the
certificate lists), also when the client reconnects to another server of the cluster. Routes are
always mutual TLS in NATS: each server presents the same certificate and checks its peers' against
the CA (`cluster.tls.merge.ca_file`, the `ca.crt` cert-manager writes beside the certificate; a
CA or Vault issuer of your own writes it too). The NATS chart reloads the certificate when
cert-manager renews it. The monitoring port 8222 (probes, the Prometheus exporter) stays plain
http inside the pod network. The certificate's Secret name is a plain value of the NATS chart, so
`values-ha.yaml` names it `supportx-nats-tls` for the release name `supportx`; another release
name sets `nats.config.nats.tls.secretName` and `nats.config.cluster.tls.secretName` to
`<release>-nats-tls` (the chart refuses the two differing).

## Client addresses behind the gateway

The API believes `X-Forwarded-For` only from `api.trustedProxies` (addresses or CIDRs; default
`10.42.0.0/16`, k3s's pod network, where Traefik runs). The client address it uses for rate limits
and the audit log is the last one in the header that isn't a trusted proxy, so a client can't
choose its own. Set it to your cluster's pod CIDR, or to your load balancer's addresses if one
sits in front of the gateway. If it doesn't match, every request seems to come from the gateway,
so per-address rate limits are shared by everyone.

## Rate limits without a signed-in person

Routes that nobody signs in for are limited per client address (the address above), each request
counted in Valkey (audit row 14, `ip_rate_limit` in `backend/app/shared/api/ratelimit.py`). An
IPv4 address counts on its own; an IPv6 address counts as its whole /64 network, because one
client holds a /64 and could pick a new address for every request:

| Route | Per address, per minute | Valkey down |
|---|---|---|
| `GET /api/v1/auth/login` | 60 | **refused:** 503 `sign_in_unavailable` |
| `GET /api/v1/auth/callback` | 60 | **refused:** 503 `sign_in_unavailable` |
| `GET /api/v1/public/branding`, `/{tenant}/login.css`, `/{tenant}/{image}` | 300 | allowed |
| `GET /api/v1/public/domain-check/{token}` | 30 | allowed |
| `POST /api/v1/public/action-links/peek`, `/use` | 120 (an outer cap; the links' own budgets stay) | allowed |

The budgets are wide on purpose: an office behind one NAT address signs many people in at once,
and a sign-in is one `/login` and one `/callback` (two of each with an MFA enrolment). They stop
scripted floods. Over a budget the API answers 429 `rate_limited` with `Retry-After`; a browser
is sent back to its app, which shows the message. A refused `/callback` goes back to the app its
sign-in started in (console, portal or the mobile app), read from the pending sign-in without
spending it; with Valkey down that cannot be read, so it goes to the console.

**The sign-in routes fail closed.** Every other route allows requests while Valkey is down (losing
rate limiting for a moment beats losing the API, ADR-020). A sign-in needs Valkey anyway (its
one-time state lives there), so letting it through unlimited buys nothing; it answers 503
`sign_in_unavailable` with `Retry-After: 2`, and the sign-in page says that signing in is
temporarily unavailable. Keycloak being unreachable gives the same answer (ADR-051).

## Request size

The API reads at most **1 MiB** of any request body and answers a larger one with 413
`payload_too_large`, whether or not the request declares its length (`app/core/body_limit.py`).
Only the routes that stream a file take more, each up to its own cap: file uploads (the tenant's
file limit, at most 100 MB), people imports (5 MB), asset imports (25 MB), checklist imports
(5 MB), and workflow and holiday imports (1 MB, each with its own message). A proxy in front may
refuse earlier (Traefik's `buffering` middleware, nginx's `client_max_body_size`); set it to at
least 101 MB so uploads still reach the API.

A pasted SAML metadata document counts against the 1 MiB as well. An aggregate federation
file larger than that (a national research federation's, for example) is set up by its metadata
URL instead, which SupportX fetches itself.

## Egress allow-list (opt-in)

Ingress is always denied by default. Egress is open unless `networkPolicies.egress.enabled` is
true (WP-014b). With it on, pods may reach:
- **DNS and the namespace:** every pod may reach DNS (kube-dns, plus
  `networkPolicies.egress.dnsAddresses`, which `values-ha.yaml` sets for NodeLocal DNSCache) and
  the other pods of the namespace.
- **The Kubernetes API:** CloudNativePG's pods and the API and worker pods (their
  wait-for-migrate step) may reach it, at its real addresses. The chart reads them from the
  `default/kubernetes` EndpointSlice at install time. Where it can't read the cluster (`helm
  template`, GitOps), set `networkPolicies.egress.kubeApiCidrs` (and `kubeApiPorts`, usually
  6443); otherwise the chart refuses to install. It never falls back to `0.0.0.0/0`. Find the
  addresses with `kubectl get endpointslice -n default kubernetes`.
- **Everything else must be listed**, as NetworkPolicy egress rules (`to` with `ipBlock` CIDRs,
  and `ports`):
  - `networkPolicies.egress.extra`: rules for every pod;
  - `networkPolicies.egress.components.<component>`: rules for one component's pods.
  - `networkPolicies.egress.database`: rules for the database's pods only (CloudNativePG's
    instances, a restore cluster's included). An external backup target goes here: its address
    and port then reach the database and nothing else. Don't put it in `extra`, which opens it to
    every pod in the namespace.

**Addresses only.** NetworkPolicies match IP ranges, never host names. A service known only by
name (Microsoft Graph, an AI provider, a CDN) has no fixed addresses. Without a CNI with
host-name policies (such as Cilium), route those through a **forward proxy**, list only the
proxy, and set the proxy for the pods (`HTTPS_PROXY`).

Example for a typical on-prem install. The mail relay, the domain controllers and the proxy are
inside the network; Graph and the AI provider go through the proxy:

```yaml
networkPolicies:
  egress:
    enabled: true
    extra:                               # every pod: the forward proxy
      - to: [{ipBlock: {cidr: 10.20.0.15/32}}]
        ports: [{protocol: TCP, port: 3128}]
    components:
      consumers:                         # outgoing mail
        - to: [{ipBlock: {cidr: 10.20.1.25/32}}]
          ports: [{protocol: TCP, port: 587}]
      keycloak:                          # AD/LDAP (LDAPS)
        - to: [{ipBlock: {cidr: 10.20.2.0/28}}]
          ports: [{protocol: TCP, port: 636}]
      clamav:                            # a private signature mirror
        - to: [{ipBlock: {cidr: 10.20.3.40/32}}]
          ports: [{protocol: TCP, port: 443}]
clamav:
  privateMirror: https://clamav-mirror.example.internal
```

**ClamAV** needs its signature source. The public mirrors are a CDN with no fixed addresses, so
set `clamav.privateMirror`, list your proxy, or load the offline bundle
(`deploy/scripts/clamav-signatures.sh`). The chart prints a warning when egress is on and ClamAV
has none of these. `/api/v1/ready` reports `malware_signatures` as a warning once the signatures
are over 48 hours old (`SUPPORTX_FILES_SIGNATURE_READY_WARN_HOURS`), and
`supportx_files_signature_age_seconds` carries their age for the alert. Anything not listed is
dropped, so check every integration after turning egress on.

CI runs the HA cluster with egress on (`values-ha-ci.yaml`), and `make cluster-ha-egress` checks
that the namespace answers and the outside doesn't. chart-lint checks that the chart refuses to
render without the control plane's addresses, and that no egress rule opens `0.0.0.0/0`.

## Images from a private mirror (air-gapped; WP-014c)

An air-gapped install pulls every image from its own mirror (Zot, D-038). The mirror goes in
three values alike, because the bundled NATS and Valkey charts read only their own globals:

```yaml
images:
  registry: zot.example.internal   # the app's images and the other third-party ones
global:
  imageRegistry: zot.example.internal   # the bundled Valkey chart (server, exporter, test pod)
  image:
    registry: zot.example.internal      # the bundled NATS chart (server, reloader, exporter)
```

The chart refuses to render when the three differ, so a half-set mirror can't send those
images to the internet. The mirror keeps each image's path (`zot.example.internal/nats`,
`/valkey/valkey`, `/natsio/...`, `/oliver006/redis_exporter`). NATS and Valkey images are pinned
by digest in `values.yaml`, so the mirror must carry those exact images. CI's chart check renders
single-node and HA with a mirror and fails on any image not from it, `helm test` pods included.

## Offline bundle: verify it first (air-gapped; WP-014c)

An air-gapped install arrives as one folder, signed by Extravis with cosign (D-038). Check it
before anything is copied or installed:

```sh
supportx-install verify --bundle /media/supportx-2026.12.0 --key /secure/supportx-release.pub
```

`verify` reads only and exits non-zero, one `refused:` line per problem, when the signature is
missing or no `--key` verifies it, when the signed `manifest.json` is malformed or names an
unsafe path, when a listed file is missing or differs in size or sha256, when any file in the
folder isn't listed, or when the folder holds a symlink, device or FIFO (the folder itself
included). `--json` prints the report, with the cosign binary's path, version and sha256, for a
support bundle.

**The layout (format 1):** `manifest.json` (`format`, `version`, `created_at`, and `files`: each
`path`, `sha256`, `size`), `manifest.sigstore.json` (cosign's signature of the manifest), and
every other file, each listed. `ai/` keeps its own `ai/manifest.json` (below) and is covered by
the same signature, like everything else.

**Trust:**
- **The public key is the trust anchor.** An air-gapped site has no transparency log, so the
  check is key-based (`cosign verify-blob --insecure-ignore-tlog=true`). The key is
  configuration only: `--key` or `SUPPORTX_BUNDLE_PUBLIC_KEY`. There is no default, and no key
  is ever inside a bundle or an image.
- **Out of band:** the public key's fingerprint, `supportx-install` and the cosign binary, each
  with its sha256, come in the release notes, not in the bundle. A checker shipped inside the
  bundle it checks would prove nothing. Run `supportx-install` from where you checked it.
- **Key rotation:** the release notes carry the new key and its fingerprint ahead of time.
  During the overlap give `--key` twice: either key's valid signature passes, so moving the
  signing key to a KMS needs no format change.
- **Verify, then copy with hashing:** a verify run proves the bytes at that moment only. Every
  later installer step that copies from the bundle hashes while it copies, or re-verifies the
  copy, and never relies on an earlier run.

Building and signing release bundles, and the `init`, `up` and `upgrade` steps, come in the
next WP-014c slices. cosign 3.0 or later is needed (`make installer-test` runs the checks
locally).

## Install on one server (POC): `init`, `up`, the licence, the first tenant

The order, as root on the server (Ubuntu 24.04; 8 vCPU, 32 GB, 200 GB free for `/var/lib/rancher`):

1. `supportx-install verify --bundle DIR --key cosign.pub`: the bundle is the one Extravis signed.
2. `supportx-install init --bundle DIR --key cosign.pub --host supportx.bank.example
   (--tls-cert F --tls-key F | --self-signed)
   (--backup-destination s3://bucket/path --backup-endpoint https://… --backup-keys-file F | --backup-local)`.
   - Pre-flight first (CPU, memory, disk, kernel 5.15+, ports 80/443/6443, the clock synchronised):
     a failure changes nothing and every reason is shown (exit 2).
   - helm at the pinned version (downloaded, its SHA-256 checked), k3s from the bundle, our three
     images imported into k3s under the names the chart pins (no registry, no token on the
     server), the Secrets (created once, never shown), the TLS Secret and the backup keys.
   - Every bundle file it uses is hashed as it is read: a file changed after `verify` is refused.
   - `--self-signed` makes a POC CA in `/etc/supportx/tls/ca.crt`: browsers must trust it.
   - The backup keys file holds `ACCESS_KEY_ID=…` and `ACCESS_SECRET_KEY=…` lines; the keys never
     appear on a command line. `--backup-local` keeps backups on this server: they do not survive
     losing it (said in the output).
3. `supportx-install up`: the prerequisite charts, then SupportX with `values-single-node.yaml`,
   `values-poc.yaml`, the bundle's image digests and this site's values, installed with ClamAV at
   0 copies and `--wait` (so the post-install hooks find their database), then ClamAV started.
   Each rollout is waited for in turn and a failure names it. ClamAV's state comes in one line. It
   ends at the licence, printing the next commands.
   **Install only with `supportx-install up`.** A `helm install` run by hand must use `--wait`:
   without it the post-install hooks (sign-in addresses, licence activation) start before the
   database is migrated and fail.
4. `supportx-install activation-request --out activation-request.json`: send it to Extravis.
5. `supportx-install import-licence licence.json`: the licence Extravis signed for this
   installation (also while read-only, D-212).
6. `supportx-install first-tenant --name … --slug … --admin-email … --admin-first-name …
   --admin-last-name … --org-domain …`: the first organisation and its administrator (both names
   are required: Keycloak's profile asks for them). It runs in a short-lived pod of its own whose
   own process only idles; the command runs in it by `kubectl exec`, so its output never enters a
   container log. The one-time password is printed once, on this terminal only (`--json`: field
   `one_time_password`); it must be changed at first sign-in. A re-run
   changes nothing; `--reset-admin` makes a new password (audited).

Every command: exit 0 done, 1 a step failed (named), 2 refused before any change; `--json` prints
one object `{command, ok, refused, steps: [{name, ok, detail}], next}`. `--mode offline` (the
air-gapped install) comes after the POC. Two switches are for the CI rehearsal only and are
refused unless the signed manifest's version is `0.0.0-rehearsal` (a release is always x.y.z):
`init --preflight-floor ci` (smaller runners; sizes are still measured against the POC minimums
and a warning says so; kernel, ports and clock are never relaxed) and `up --licence-mode
subscription` (a release image always reads its licence file anyway, `LICENCE_FILE_REQUIRED`).

## Asking Extravis for help: `support-bundle`

When something is wrong, collect one file and send it to Extravis:

```sh
supportx-install support-bundle --out ~/supportx-help.tar.gz            # the last 24 hours
supportx-install support-bundle --out ~/supportx-help.tar.gz --since 2h --kubectl /usr/local/bin/kubectl
```

- **What's in it:** kubectl's and the nodes' versions; the namespace's pods, deployments,
  statefulsets, jobs, PVCs and events; each container's state; and each container's log since
  `--since` (at most 2,000 lines each, a week at most). Every line passes through the same
  redactor as our CI logs: a URL's login and query string, `password`, `secret`, `token`, `key`
  and `code` values, `Bearer`/`Basic` credentials and JWTs are replaced with `<redacted>`.
- **What's never in it:** Secrets, ConfigMaps, any full `-o yaml` (environment values could hold
  secrets), and Keycloak's logs.
- **The file:** written 0600, refused if it already exists. Its top folder is
  `supportx-support-<UTC time>/`, so two bundles never mix when unpacked; `index.json` lists what
  was collected and what couldn't be.
- **Exit codes:** 0 written; 1 written, but some parts couldn't be read (each named); 2 refused,
  nothing written.

## Offline bundle: what it carries (WP-014c S3)

An offline install needs no network at all. Besides our three signed images, the chart and the
installer, each architecture's bundle carries:

| Folder | What | Pinned by |
|---|---|---|
| `images/third-party/oci` | Every third-party image the chart renders, single-node and HA, backups on and off, and the prerequisites' images. Each is copied by the **index** digest the chart pins: the index blob is kept, with only this architecture's image (the other's layers are left out). | `deploy/release/third-party.lock.json` |
| `images/third-party/index.json` | `[{ref, digest, platform_digest}]`: the original name each image is imported under, so the chart's digests resolve with no mirror | the same lock |
| `charts/prereqs/` | CloudNativePG 0.29.1, cert-manager v1.21.3 and the Barman Cloud plugin 0.8.1, with `index.json`: the order, namespace, release, digest-pinning values and the Deployments to wait for | SHA-256 per chart |
| `k3s/` | k3s v1.36.5+k3s1: the binary, its air-gap images tarball and `install.sh` | SHA-256 per file and architecture |

**Integrity:**
- The release run refuses a prerequisite chart or k3s file whose SHA-256 differs from the lock,
  or a chart that renders an image or a Deployment the lock doesn't name.
- `chart-lint` fails when the chart renders a third-party image that isn't in the lock by its
  digest.
- The signed manifest then covers every file, as for the rest of the bundle.

**Size (measured 2026-12-09, amd64):**
- third-party images 1.7 GB;
- k3s 273 MB;
- together about 2.0 GB as a gzipped tar. Image layers are already compressed, so gzip gains
  little.

Our three images add their own compressed size, which the release run reports. A
200 GB disk has ample room for the bundle, the unpacked images and the data.

**Proved without the internet:** CI's `airgap` job (`cluster.yml`; nightly, manual or full-ci)
stages the same contents, then drops root's and every pod's outbound traffic before k3s starts.
It installs k3s, the prerequisites and the single-node chart from those files only, and starts
every third-party image from its pinned digest with pulling forbidden. A pod's
`https://example.com` must fail.

**Notices:** `THIRD-PARTY-NOTICES` at the bundle's root carries the DB-IP Lite attribution (CC BY 4.0), the bundled fonts' Open Font License texts and the NOTICE files of our runtime dependencies (`make notices` regenerates it; a test fails when it is out of date). Our own images are labelled `org.opencontainers.image.licenses=LicenseRef-Extravis-Proprietary`.

ClamAV's signature databases are not in the bundle; see below.

## ClamAV signatures offline: you fetch them, the installer checks them (WP-014c S3)

ClamAV's signature databases (`main`, `daily`, `bytecode`) are published by Cisco Talos. We don't
redistribute them without Talos's written permission (D-220), so **the offline bundle doesn't carry
them, and Extravis never fetches them for you**. You fetch them yourself, on **your own** machine
that has internet access (our on-site engineer can help you there, on your machine, but never
downloads them on Extravis systems or hands you files we fetched). Then carry the three files in
like any other installer file.

**On a connected machine, with Cisco's `cvdupdate` (the usual way):** it needs Python 3.6 or newer.

```sh
python3 -m pip install --user cvdupdate
cvd config set --dbs-directory ./clamav-signatures   # where it writes, so nothing is guessed
cvd update
```

`cvd update` writes the current databases into that folder. Copy `main.cvd`, `daily.cvd` and
`bytecode.cvd` to a USB drive or share (`main` and `daily` are required; the `.cdiff` patch files are
not needed). Run it once and share the folder: the public mirrors rate-limit by address. Later
updates: `python3 -m pip install --user --upgrade cvdupdate`, then `cvd update` again.

**Or with Docker, through ClamAV's own image and its `freshclam`:**

```sh
deploy/scripts/clamav-signatures.sh fetch ./clamav-signatures
```

This runs the same ClamAV image the release uses, with `freshclam` against the official mirror, and
writes the same three files. Don't copy database files from third-party mirrors or by hand: only
Cisco's `cvdupdate` or `freshclam` fetch them as ClamAV intends.

**How old they are:** the security overview's "Virus signatures" line shows the loaded version and
when Talos built it, and warns when they are older than the platform's limits (7 days, critical at
14 by default). Repeat these steps before that, weekly for an offline site.

**On the SupportX server**, with the release running:

```sh
supportx-install signatures --dir /media/clamav-signatures [--namespace supportx]
```

- **How they're checked:** each file is checked with ClamAV's own signature check (`sigtool
  --info` must report "Verification OK."). It runs in the ClamAV pod's image, so the host needs
  no ClamAV.
- **Why the signature is the integrity check:** files you fetched have no checksum of ours to
  pin, so ClamAV's signature is the only check. A file that isn't signed by Cisco Talos, or was
  altered, is refused.
- **Where they go:** a running ClamAV pod is needed (Ready or not), and its image's `tar` (which
  `kubectl cp` uses). The files go to the signatures volume (`/var/lib/clamav`, the
  StatefulSet's PVC), so they survive a restart.
- **The first install:** an offline site has no signatures until you load them, so ClamAV starts
  and **waits** (not Ready, its log says to run this command) instead of failing. Install in two
  steps: `helm upgrade --install … --set clamav.replicas=0 --wait` (everything else, with its
  post-install steps once the database and Keycloak are up), then
  `kubectl -n supportx scale statefulset/supportx-clamav --replicas=1` (ClamAV's pod, waiting;
  `2` with the HA values). Not a second `helm upgrade`: every revision rolls the API pods (they
  wait on that revision's migrate Job), which on a small server can miss its deadline. The scale
  leaves kubectl owning ClamAV's replica count, and helm's server-side apply would refuse the
  next upgrade on that field, so `supportx-install up` first hands only that field back to helm
  (it removes kubectl's entry when it owns exactly `.spec.replicas`, and refuses anything wider).
  On a single server, the supported way to upgrade or retry is always to re-run
  `supportx-install up`, never a hand-run `helm upgrade`. Then load the signatures; clamd
  starts on them by itself, and the installer says so. Until then
  uploads wait as "scanning", and the admin files page says the scanner does not answer.
- **All or nothing:** every file is checked before any is put in place, so one refused file
  loads none. If moving them in fails halfway, the previous files are put back, so clamd never
  runs on a mix.
- **`.cvd`, not `.cld`:** freshclam keeps a database it has patched as `.cld`, which may carry no Cisco Talos signature for `sigtool` to check, and is then refused. Fetch with `deploy/scripts/clamav-signatures.sh fetch` into an empty folder, which writes signed `.cvd` files.
- **What you see:** `main` and `daily` are required, `bytecode` is optional. The command prints
  each loaded database's version and build time, then asks clamd to reload (`clamdscan
  --reload`) and says whether it did. If not, clamd's own SelfCheck picks them up within 10
  minutes.

**Refresh at least weekly.** An offline installation gets new signatures only this way, or from a
private mirror if you run one (`clamav.privateMirror`). The readiness check warns once the
signatures are over 48 hours old, and the "signatures older than 7 days" alert fires after a
week; both clear after a successful load.

## Release pipeline: building and signing (WP-014c S2, D-038)

`.github/workflows/release.yml` builds the on-prem images, signs them and makes one offline
bundle per architecture. **Until the Nuitka build (ADR-009) exists, its output is INTERNAL:** it
goes to private GHCR packages only and is never given to a customer. The workflow never makes a
GitHub release, a git tag or a public artifact, and its signatures never reach a public
transparency log.

**Before the first run (product owner, once):**

1. **Create the four packages as private:** `supportx-onprem-backend`, `-worker`, `-web` and
   `-bundle` under `ghcr.io/extravis-islamabad`. A package that this public repository creates on
   its first push would be public, so the workflow refuses to push to a package that doesn't exist
   or isn't private. To create one, push any small placeholder image from your own machine
   **without** an `org.opencontainers.image.source` label, then confirm it is private.
2. In each package's settings, under **Manage Actions access**, give this repository the
   **Write** role.
3. **Check the environments** (Settings → Environments):
   - `release`: deployment branches = `main` only, with you as the required reviewer;
   - `licence-build`: `main` and `gh-readonly-queue/main/*`.

   **The environments' branch policy is the main-only guard.** Each job's first step also refuses
   any other ref, but the policy is what holds.
4. **Check the secrets:**
   - `release` holds `COSIGN_PRIVATE_KEY` and `COSIGN_PASSWORD`;
   - `licence-build` holds `LICENCE_CORE_TOKEN`.

**A run (Actions → Release → Run workflow, on `main`):** enter the `version` (x.y.z) and,
optionally, the `release_date` (YYYY-MM-DD; empty means today, UTC). It becomes the images'
`RELEASE_DATE`, which is held against each licence's maintenance date.
1. **`build`** builds each architecture natively (`ubuntu-24.04` and `ubuntu-24.04-arm`, standard
   runners). It:
   - downloads the licence core wheel pinned in `deploy/licence-core.lock` and refuses one with
     another hash;
   - builds with `LICENCE_FILE_REQUIRED=1`, the release date and the wheel, using no cache and no
     provenance;
   - runs `build_info_check onprem` in each image and asserts a release-profile licence core;
   - pushes as `unsigned-<version>-<arch>`.
2. **`manifest`** joins the architectures as `unsigned-<version>`.
3. **`sign` waits for your approval.** This is the only approval in a run, and nothing is signed
   before it. Once approved, it:
   - signs each image and each architecture with the release key;
   - attests a CycloneDX SBOM per architecture;
   - verifies everything against the committed `deploy/release/cosign.pub`;
   - tags the images `<version>`;
   - builds each architecture's bundle (images with their signatures and SBOMs as an OCI layout,
     the chart with `charts/values-images.yaml` pinning the digests, the installer and the lock);
   - signs each bundle's manifest, checks it with `supportx-install verify` as a customer would,
     and pushes it as `supportx-onprem-bundle:<version>-<arch>`.

**How to tell what was signed:**
- **Released:** an image or bundle is released only if it carries the `<version>` tag and passes
  `cosign verify --key deploy/release/cosign.pub --insecure-ignore-tlog=true`. The public key's
  SHA-256 is `69a6d87dc4f7905f5fe2a5425264a27a0d6a94c25d734fc602337c0f898c1ef2`.
- **Never signed:** an image with only `unsigned-*` tags. That happens when the approval was
  rejected or timed out, or a later step failed. The pipeline never deletes anything. You remove
  those package versions in the package settings (Delete version), and so prune old internal
  builds yourself. The installer refuses anything unsigned.

**Rules the workflow keeps** (enforced by `backend/tests/test_release_workflow.py`):
- manual dispatch only;
- one run at a time, never cancelled (GitHub keeps one waiting run: a third dispatch replaces the
  waiting one);
- no Actions or registry cache, and no uploaded artifact (a pull request can read main's caches,
  and this repository's artifacts are public);
- every action pinned by commit SHA;
- no `id-token: write`;
- each secret only in the step that uses it;
- inputs reach scripts through the environment only;
- a private-package check before every push, tag or signature;
- `--tlog-upload=false` on every signature.

**Monthly check (product owner):** the four packages are still private, and the environments'
branch policies and reviewers are unchanged. The workflow checks visibility before each push,
but only at that moment.

## Local AI models offline (air-gapped; AI-005, D-197)

Basic AI (writing help, summaries, similar incidents, embeddings) runs on the installation's own
model servers (`ai.local`: `llm-cpu` and `llm-embed`, and `llm-gpu` with a GPU node). On a site
with no internet the weights arrive only in the offline bundle, and nothing in the AI path
connects outside the installation.

- **Building the bundle** (Extravis, on a connected build machine): `make ai-bundle` (`GPU=1`
  adds the GPU model, about 10 GB). It reads the pins from the chart's own render (repo,
  revision, every file's sha256), downloads each file, refuses the whole bundle on any mismatch,
  and writes `ai/<repo>/resolve/<revision>/<file>` plus `ai/manifest.json` with each file's exact
  size. The installer (WP-014c) signs the whole bundle, manifest included.
- **Installing:** the installer puts the bundle's `ai/` folder on a PersistentVolumeClaim it
  creates (a `local-path` claim on k3s), checks it, and installs with:

  ```yaml
  ai:
    local: {enabled: true}
    weights:
      source: bundle
      bundle: {claimName: supportx-ai-bundle}
  ```

  Before each model server starts, its `weights` init container copies any missing file from the
  bundle (mounted read-only at `/bundle`) into the model's own volume and checks it against the
  sha256 the chart pins. A file missing from the bundle, or a mismatch, stops the pod with the
  reason in its log: it never serves unverified weights. `ai.mirror` is ignored, nothing is
  downloaded, and a NetworkPolicy gives the model servers no egress at all, whatever the egress
  allow-list holds: in bundle mode its base rule leaves them out (so `networkPolicies.egress.extra`
  never reaches them), and the chart refuses `networkPolicies.egress.components` entries for
  `llm-cpu`, `llm-embed` or `llm-gpu`, and refuses bundle mode with `networkPolicies.enabled`
  off.
- **Upgrading:** a new release's bundle carries the revisions its chart pins. The init container
  copies and verifies them, then removes the old revision from the model volume. No manual step.
- **Rolling back:** the installer keeps the previous release's revisions on the bundle volume
  until the next upgrade, and the init container never prunes the bundle, so `helm rollback`
  copies the older weights back offline.
- **Disk:** the bundle volume plus each model's volume hold about twice the models' size (about
  5 GB without GPU, about 25 GB with it, counting the previous release's revisions). The
  installer's pre-flight checks free space against the manifest's sizes.

Checks: `make chart-lint`'s ai-bundle profile (weights only from the read-only bundle, no egress
for the model servers, the chart refuses `source: bundle` without its claim), and
`app/modules/ai/tests/test_offline.py` (REQ-AI-005: every AI call reaches only the installation's
model servers, at the socket; only the provider holds a network client).

## Directory sign-in: how fast a disabled account stops (D-209)

On-prem installs sign people in with their AD/LDAP password through Keycloak's user federation
(REQ-SEC-012). SupportX sets the federation read-only, so Keycloak learns that an account was
disabled in AD (`userAccountControl`) only when it syncs the person, never at the sign-in itself.

- **The changed-users sync runs every 5 minutes** by default (Admin › Integrations › LDAP,
  "Check for changes every"; 5 minutes is also the shortest allowed). From that sync on, the
  person is refused as "Account disabled", and their refresh tokens stop working.
- **Before that sync:** a real AD refuses a disabled account's own password at the next attempt,
  so a password sign-in fails at once. A person who still has a live Keycloak single sign-on
  session (idle up to 30 minutes) gets back in without a password until the sync. An access
  token already issued lasts at most its 5 minutes. Worst case: about 5 minutes to the sync, then
  up to 5 for an issued token.
- **"Disable in SupportX now"** (person page, `users.manage`, a recent sign-in and a reason) closes
  that window at once and holds whatever AD says, until "Allow sign-in again". It ends the
  person's SupportX sessions and realtime connections, revokes their API keys and emailed links,
  stops service accounts they answer for, moves their pending approvals to the administrators,
  and signs them out of Keycloak in the background ("sessions are still being ended" until done).
  Keycloak's user is shared by every tenant a person belongs to (D-094), so that sign-out ends
  their Keycloak sessions everywhere; their SupportX sessions in other tenants are untouched.
- **After Release 1:** a check of the directory at each sign-in, with no wait for the sync.

**AD load.** Each changed-users sync is one indexed, paged search under the users DN for entries
created or modified since the last run (AD answers it from `whenCreated` / `whenChanged`),
asking for about ten attributes with a page size of 1000. It is a single round trip unless more
than 1000 people changed since the last run, the same with 1,000, 10,000 or 50,000 people: 288
small searches a day returning only the changed entries. The daily full sync reads everyone: 1,
10 and 50 pages of 1000 at 1,000, 10,000 and 50,000 people, about 1 MB per 1,000 people. Each
password sign-in adds one bind, as before. With a groups DN set, a changed person's group
memberships are looked up too.

## Trusted CA certificates (D-250)

When the organisation's directory (LDAPS), mail relay, internal APIs or monitoring use
certificates from their own certificate authority, SupportX trusts that CA from one
installation-wide list. Certificate checks are never turned off.

- **In the console:** Admin › Integrations › Trusted certificates, for installation admins (a
  single-tenant installation's tenant admins; on a multi-tenant one, the home tenant's, set by
  `SUPPORTX_HOME_TENANT_ID`). Upload a PEM or DER file of CA certificates; each is checked
  (a CA, in date, a strong key, no SHA-1, no private key) and shown with its SHA-256 fingerprint.
  Compare the fingerprint with the one your PKI team gives you.
- **On the server**, also before the console can be reached:

  ```sh
  supportx-install trust add --file /secure/bank-root-ca.pem   # checks it, adds it, then applies
  supportx-install trust add --file ca.pem --no-apply          # add now, apply later
  supportx-install trust apply                                 # the list into the sign-in server
  ```

**What needs a restart.** Connections SupportX makes (mail, imports, webhooks, monitoring, SIEM)
trust a change within a minute on their own. **The sign-in server's LDAPS to your directory
trusts it only after `supportx-install trust apply`**, which writes the list into the sign-in
server's trust store and restarts it: **about a minute with no new sign-ins, so run it in a quiet
window.** People already signed in stay signed in. Run `trust apply` after every change made in
the console, including a removal.

Removing a certificate is never refused: connections to servers it signed fail their certificate
check from then on. Every change is audited on the installation's audit chain (and, from the
console, in the admin's own audit log). The console warns 30 days before a certificate ends.

## Approximate sign-in place (GeoIP)

Sessions and the sign-in log show roughly where a sign-in came from (WP-057 S2b, D-170). The order
is fixed:
1. **An address range an admin mapped to a site** (Admin › Sign-in and security › Address ranges by
   site), for internal and public ranges alike.
2. **"Internal network"** for private, loopback, link-local and carrier-grade NAT addresses, never
   a guessed city.
3. **A city and country** from the DB-IP Lite city database, when one is installed.

The database is a file of about 126 MB (`dbip-city-lite.mmdb`), CC BY 4.0, credited on the About
dialog. It is **never in an image**: give the API pods a ReadOnlyMany (or ReadWriteMany) volume
holding it and set:

```yaml
geoip:
  existingClaim: supportx-geoip     # the claim holding the file
  file: dbip-city-lite.mmdb         # its name there
```

- **Refresh it monthly through the mirror**, and in air-gapped installs from the offline update
  bundle, by replacing the file on the volume. Each API pod opens it once, so roll the API out
  after a refresh (`kubectl rollout restart deployment/<release>-api`); until then the pods keep
  the file they opened.
- **On a single node** (k3s), a `ReadWriteOnce` claim from the local-path provisioner works:
  every API pod runs on that node.
- **Admins see its age:** the card shows the date the database was built.
- **Without it,** sign-ins outside the mapped ranges show no city. Nothing else changes and
  nothing fails.

## Backups

`postgresql.cnpg.backup.enabled` turns on CloudNativePG's Barman Cloud plugin (a cluster
prerequisite, installed like the operator: `deploy/k3d/prereqs.sh` with `BACKUP_PLUGIN=1` shows
how). **On HA installs, run the plugin with two copies on different nodes too, like the
operator:** the operator won't reconcile a cluster, failover included, while its plugin is
unreachable. Give the plugin preferred anti-affinity to database primaries as `prereqs.sh` does
(`affinity` on the plugin's chart: `cnpg.io/instanceRole: primary`, every namespace): a plugin
leader lost with the primary's node adds about 10 s to that failover (Profiles, "Losing the node
with PostgreSQL's primary"). The database's WAL is archived continuously and a base backup is taken daily, so it can be
restored to any moment within `retentionPolicy` (30 days by default).

**Production: back up to storage outside the cluster.** By default the backups go to this
release's own SeaweedFS, which is fine for dev but shares the database's failure domain:
losing the cluster or its disks loses the backups too, and the chart warns about it. With the
replicated SeaweedFS it matters more: its filers' file tree lives in this same database, so a
lost database also makes the in-cluster backups unreadable until it is back. For
production set `destinationPath`, `endpointURL` and `credentialsSecret` (keys `ACCESS_KEY_ID`,
`ACCESS_SECRET_KEY`) to a bucket elsewhere, with credentials of its own, so the application's
keys can't touch the backups.

**CI does the same.** On the k3d HA cluster, `make deploy-ha` starts a store outside the
cluster's nodes (`deploy/k3d/ci-backup-store.sh`: one SeaweedFS container from the chart's pinned
image on the k3d network, its own S3 keys in the `supportx-ci-backups-s3` Secret, SSE-S3 with a key
of its own, so `encryption: AES256`) and points the backups, the restore drill and an egress rule
for its address and port 8333 at it. With the replicated SeaweedFS on every node, an in-cluster
archive also lost a copy in the node-loss test, and PostgreSQL's end-of-recovery WAL lookups
stalled the promotion (Cluster run 43376122580). `make cluster-down` removes the store with the
cluster.

**Encrypted at rest.** The target encrypts (S3 server-side). `encryption: auto` (the default,
REQ-SEC-039 AC3) asks for `AES256` (SSE-S3) on WAL and base backups whenever the target is outside
this release, unless `encryptionByBucketPolicy: true` says the bucket's own policy encrypts every
object (a policy may demand another header, so nothing is added then). In this release's own
SeaweedFS nothing is requested: the backups sit on its volumes, which the encryption check
reports. Set `AES256` or `aws:kms` yourself to choose; `""` with no stated policy on an outside
target is refused. A target that refuses SSE-S3 requests (MinIO without a KMS, for example):
set `encryption: ""` and `encryptionByBucketPolicy: true` once the bucket encrypts by itself.
Barman Cloud has no client-side encryption; the offsite copy of the object storage (rclone,
WP-014b) adds it with its own key. `make encryption-check` reports what the target does
(below, "Encryption at rest check").

The restore runbook, and the CI drill that runs it, come with WP-014b session 2.

## Encryption at rest check

REQ-SEC-039 AC3. `deploy/scripts/encryption-check.sh` (also `make encryption-check`) looks at an
installed release and **reports**; it never refuses an install and exits 0 whatever it finds.
`--strict` (`make encryption-check ARGS=--strict`) exits 1 on any "NOT encrypted". It prints a
table (item, state, how it was verified) and writes the same rows as JSON to `--json PATH`
(default `$SUPPORTX_RUN_DIR/encryption-check.json`, else `~/.local/state/supportx/`), with stable
state codes (`encrypted`, `encrypted_attested`, `not_encrypted`, `unknown`, `note`) for a future
security-overview screen. It needs `kubectl` and `helm` with access to the release, and Python
3.11+ (standard library only; on a developer machine it runs through the backend's uv
environment). The installer's preflight (WP-014c) is to run it in report mode.

| Row | How it is checked | States |
|---|---|---|
| Each volume claim of the namespace (database, SeaweedFS, NATS, ...) on k3s `local-path` | on the node, as root: the volume's directory to its block device (`findmnt`), then `lsblk -s` for a `crypt` (dm-crypt/LUKS) layer underneath | encrypted, or **NOT encrypted** (encrypt the disk: below); unknown when run off the node or without root |
| Each volume claim on another StorageClass | the class's parameters: Amazon EBS, Ceph RBD and Longhorn with `encrypted: "true"` (encrypted) or `"false"` (NOT encrypted); Azure Disk and Google Persistent Disk are always encrypted by the platform (the provisioner is named) | anything else is unknown, unless attested |
| Object storage | bundled SeaweedFS: the state of its volumes. External S3: `GetBucketEncryption` on the release's bucket, from a short-lived Job (below) | encrypted (the default algorithm named), NOT encrypted (no default encryption), unknown (no permission, bucket not found, the store does not answer) |
| Files | a note: every file is also encrypted per tenant by the application before it reaches the store (ADR-028) | note |
| Backups (`postgresql.cnpg.backup.enabled`) | the Barman Cloud target bucket the same way (in this release's SeaweedFS: its volumes), and whether the ObjectStore asks for `wal.encryption` and `data.encryption` | as above; attested with `encryptionByBucketPolicy` |

**Attesting what the check cannot see.** EBS account-level default encryption, a SAN that
encrypts its disks, and similar are invisible from the cluster. List such StorageClasses in the
release's values; they then read "encrypted (attested)", never as verified, and only where the
row would otherwise be "unknown" (a verified "NOT encrypted" stays):

```yaml
security:
  encryptionAtRest:
    attestedStorageClasses:
      - {name: san-gold, reason: "the array encrypts every disk (change CHG-1234)"}
```

**The S3 Job.** One Job per bucket checked, named `<release>-encryption-check-<random>`, from
the API's own image, with the S3 keys from the Secret the app or the backups already use (only
through `valueFrom`: never in an argument, an env literal or a log). It asks for nothing but
`GetBucketEncryption` and prints one line with the outcome and, on an error, its code. It has no
service account token, gives up after 120 s, and is deleted when done
(`ttlSecondsAfterFinished: 300` as well, if the delete never runs). Keys that may not call
`GetBucketEncryption` give "unknown (no permission)", never a failure. `--no-job` skips it.

### Encrypt the appliance's data disk (LUKS) before installing k3s

On a k3s appliance the database, SeaweedFS and every other volume live under k3s's data
directory (`/var/lib/rancher/k3s/storage`, or `<data-dir>/storage` when k3s's `data-dir` is
set). Encrypt the disk that holds it with LUKS **before** installing k3s; encrypting it later
means moving the data off and back.

- **New VM or server (simplest):** in Ubuntu Server's installer, storage layout "Use an entire
  disk", tick **Set up this disk as an LVM group** and **Encrypt the LVM group with LUKS**, and
  keep the passphrase in your password manager. Every volume is then on the encrypted group.
  Unattended reboots need the passphrase typed at the console, or a TPM-bound unlock
  (`systemd-cryptenroll --tpm2-device=auto` on the LUKS partition).
- **A second, empty data disk** (it is wiped; check the device name with `lsblk` first):
  ```bash
  sudo cryptsetup luksFormat --type luks2 /dev/sdb                     # CHECK the device
  sudo cryptsetup open /dev/sdb sxdata
  sudo mkfs.ext4 -L sxdata /dev/mapper/sxdata
  echo "sxdata UUID=$(sudo blkid -s UUID -o value /dev/sdb) none luks,discard" | sudo tee -a /etc/crypttab
  sudo mkdir -p /data && echo '/dev/mapper/sxdata /data ext4 defaults,noatime 0 2' | sudo tee -a /etc/fstab
  sudo mount /data
  ```
  then `data-dir: /data/k3s` in `/etc/rancher/k3s/config.yaml` before installing k3s.
- **Check after the install:** `sudo bash deploy/scripts/encryption-check.sh` on the node:
  every volume row reads "encrypted", with the dm-crypt layer named.

k3s's own Secrets are encrypted in its datastore separately (`secrets-encryption: true`, as the
staging runbook and the k3d clusters set).

## Upgrade notes

No release-notes file exists yet (WP-014c); notes for upgrading an existing install go here.

- **PostgreSQL text locale: Arabic and Urdu search needs a Unicode `LC_CTYPE`** (nightly
  2026-12-07). CloudNativePG's initdb defaults to the `C` locale, and SupportX's database used to
  inherit it. Under `C` or `POSIX`, PostgreSQL treats Arabic and Urdu characters as non-letters:
  pg_trgm makes no trigrams from them, so their typo and word-form search finds nothing (only
  exact stems match), and `lower()` leaves non-ASCII letters unchanged. New installs now create
  the SupportX database with `C.UTF-8` ctype and collation (`tooling/sql/database.sql`; byte
  order, as before), and the cluster's initdb matches. `/ready` lists `database_locale` as a
  warning (never unready) when the ctype is `C` or `POSIX`.
  **An existing database is never changed:** PostgreSQL fixes `LC_CTYPE` when a database is
  created, and every trigram and GIN index is built under it. The only path is a **fresh
  cluster** (new initdb) and a **logical** restore into it: upgrade to this release first, dump
  the data, let the new cluster's migrate Job create the database at the same revision, then
  restore the data only, which rebuilds every index. The full procedure, with its flags and
  checks, is in `docs/runbooks/staging-laptop.md` step 9.5, item 0 ("Keep the data"). A physical or
  Barman restore copies the old ctype and does not fix it. No in-place change is supported. R1
  has no customer installs; staging must be rebuilt. **External PostgreSQL:** create the
  database with a UTF-8 ctype (`C.UTF-8`, or a `*.UTF-8` locale) before the first install.

- **Backups: `postgresql.cnpg.backup.encryption` now defaults to `auto`** (REQ-SEC-039 AC3).
  Existing installs see no change: in this release's SeaweedFS `auto` requests nothing (as
  before), with `encryptionByBucketPolicy: true` it requests nothing (as before), and an explicit
  value is kept. Only an outside target with neither set, which the chart used to refuse, now
  renders with `AES256`. Turning SSE on or changing it affects **new backup objects only**:
  Barman Cloud passes it as an upload header for WAL archiving and base backups (`--encryption`
  in `barman-cloud-wal-archive` and `barman-cloud-backup`; the restore commands take no such
  option), and S3 decrypts server-side encryption on read, so existing backups stay restorable
  with the same credentials. Sources: Barman Cloud plugin v0.15.1 (our pinned chart 0.8.1)
  through `github.com/cloudnative-pg/barman-cloud` v0.6.0, whose `encryption` field is "Whenever
  to force the encryption of files (if the bucket is not already configured for that)",
  allowed `AES256` and `aws:kms` (`pkg/api/config.go`), added only in `pkg/backup/backup.go` and
  `pkg/archiver/command.go`, never in `pkg/restorer`; AWS, "Protecting data with server-side
  encryption": "As long as you authenticate your request and you have access permissions, there
  is no difference in the way you access encrypted or unencrypted objects", and a changed
  default encryption leaves "the encryption type of the existing Amazon S3 objects" unchanged
  (<https://docs.aws.amazon.com/AmazonS3/latest/userguide/serv-side-encryption.html>).

## Observability

Every SupportX pod serves Prometheus metrics on 9464 (`http_server_*` for the API; outbox age,
relay counts, consumer lag, DLQ and fan-out counters for the workers). CloudNativePG, NATS
(7777), Valkey (9121), Centrifugo and Keycloak (9000) export their own. With the Prometheus
Operator installed the chart creates a PodMonitor; otherwise pods carry `prometheus.io/*`
annotations. Dashboards, alerts and the on-prem monitoring bundle (VictoriaMetrics, VictoriaLogs,
Jaeger, Perses) come with WP-014b.

### Monitoring (on-prem)

On-prem installs add a second chart, `deploy/helm/supportx-monitoring`, in its own namespace
(`supportx-monitoring`). SaaS doesn't install it. See its
[README](../deploy/helm/supportx-monitoring/README.md) for the install command.

**In this release:** VictoriaMetrics single-node (open-source image, 30 days by default)
scrapes the SupportX pods, Keycloak, CloudNativePG, NATS and Valkey. It discovers them through
namespaced Roles only, and its NetworkPolicies limit what it may reach. The alert rules ship as
data, each with a section in [runbooks/alerts.md](runbooks/alerts.md), but **nothing evaluates
them or sends alerts yet**.

**Next:** vmalert and Alertmanager, once the product owner has answered A1 and A3. Then a
nightly k3d fault test that proves the alerts fire. After Release 1: logs (VictoriaLogs),
dashboards (Perses) and traces (Jaeger).

## CI

| Workflow | When | What |
|---|---|---|
| CI › `chart` | every PR | `make chart-lint`: helm lint, render for 5 profile variants, kubeconform (Kubernetes 1.36 + CRD schemas), golden single-node render; an air-gap render (single-node and HA: every image from the mirror, a half-set mirror refused); the monitoring chart (`supportx-monitoring`) for its single-node, ha and ci profiles with its own golden file, guards, air-gap render and alert-rule check |
| Security › `trivy` | every PR, push, nightly | filesystem scan incl. the Dockerfiles and the rendered single-node manifests (misconfigurations) |
| Cluster › `images` | PRs touching `deploy/` or the Makefile, nightly | build both images (not pushed), Trivy gate (fixable HIGH/CRITICAL fail), CycloneDX SBOMs as artifacts |
| Cluster › `smoke` | same | k3d with the pinned k3s, `make deploy-dev` (incl. `helm test`), public routes through the gateway, TLS 1.1 refused at Traefik's HTTPS entry point (`make cluster-tls-check`) |
| Cluster › `e2e` | nightly, on demand | everything above, then every Playwright journey against the cluster |
| Cluster › `ha-smoke` | nightly, on demand, PRs labelled `full-ci` | a four-node k3d cluster with `values-ha.yaml`. The bring-up gives CoreDNS two copies on different nodes and runs the HA preflight (strict). First the Valkey master is killed (the session survives, no split brain). Then the node with the promoted Valkey master is stopped (`make cluster-ha-valkey-node-loss`): Sentinel promotes again within 60 s, the session writes again, the old master returns as a replica. The same again in the worst case, forced by the test (`make cluster-ha-valkey-node-loss-dns`): the stopped node holds the Valkey master and a CoreDNS copy. Then, once the whole release has settled and the Valkey master is moved off it, the agent with PostgreSQL's primary is stopped (`make cluster-ha-node-loss`): a standby is promoted, the session writes again (each write may take 20 s), and the node rejoins as a standby. Then one node with both PostgreSQL's primary and the Valkey master, placed so by the test, is stopped (`make cluster-ha-combined-node-loss`): the session writes again within the budget, and the measured time is a notice on the run and a line in the job summary. Then the node with SeaweedFS's raft leader and a volume server is stopped (`make cluster-ha-objects-node-loss`, D-166; the test hands the leadership to an agent without the database primary or the Valkey master): 20 attachments uploaded before still download intact and 5 new ones upload within 60 s, and after the return `volume.fix.replication` brings every volume back to two copies. Then the k3s server restarts (`make cluster-ha-dns-restart`): CoreDNS keeps two copies on two nodes and its anti-affinity |

## Runbooks

| Runbook | What for |
|---|---|
| [restore.md](runbooks/restore.md) | Restore the database to a chosen moment from its backups (WP-014b) |
| [alerts.md](runbooks/alerts.md) | What each monitoring alert means, the first checks and the likely fixes (WP-014b) |
| [staging-laptop.md](runbooks/staging-laptop.md) | Staging on a spare laptop: OS, k3s, first install, the nightly pull-based upgrade (D-169) |

## On-prem: the licence file is always used

An on-prem installation image is built with `LICENCE_FILE_REQUIRED` (a build constant, never a
setting): it always reads the signed licence file in the Secret named by `app.licenceSecret`
(`/etc/supportx/licence/licence.json`), whatever `app.entitlementProvider` or
`SUPPORTX_ENTITLEMENT_PROVIDER` says (a different value is logged as
`entitlement_provider_ignored`). With no licence file yet, SupportX starts **read-only** with the
admin banner until a licence is imported (D-212); it is never refused.

## Licence keystore, worker and activation (WP-013 S2b-4)

On a licence-file install the chart adds (templates/licence.yaml; SaaS renders none of it):

- **`<release>-licence-key` and `<release>-licence-seal`:** two Secrets the chart creates
  **empty** and keeps (`helm.sh/resource-policy: keep`). Activation writes the installation's
  private key into the first (field `installation.key`, once); the licence worker keeps the seal,
  the audit chain head and the accepted licence's stamp in the second. Helm never owned their
  data, so an upgrade leaves it, an uninstall leaves both Secrets, and a reinstall adopts them.
  **Never** run `helm upgrade --force` or `kubectl replace` on them, and never back them up
  into a ticket: the key is the installation's identity.
- **The licence worker** (`<release>-licence-worker`, `python -m workers.licence_check`): checks
  the licence every 15 minutes and records the decision the API applies. Its own ServiceAccount
  alone may `get` the key and `get`/`patch` the seal, by name; API pods hold neither the names
  nor a right. Both it and activation may `get` the `kube-system` Namespace (its UID binds the
  licence to this cluster, D-213), nothing wider.
- **Activation** (`<release>-licence-activate`, a post-install hook Job): runs
  `workers.licence_activation init` once, at first install, under a hook-only ServiceAccount that
  may `get`/`patch` the key Secret; the Job, its ServiceAccount and its rights are deleted when it
  succeeds. An ordinary `helm upgrade` runs no activation. A failed activation stays for its log
  (`kubectl logs job/<release>-licence-activate`): one JSON line with the refusal code.

**Import a licence** (also while read-only, D-212), from the host:
`kubectl exec -i deploy/<release>-licence-worker -n <namespace> -- python -m workers.licence_check --import /dev/stdin < licence.json`
(`supportx-install import-licence` runs the same). The activation request for Extravis:
`kubectl exec deploy/<release>-licence-worker -n <namespace> -- python -m workers.licence_activation request`.

**After a lost keystore (rebind):** delete the key's field (never the installation record), then
upgrade once with `--set licence.activation.onUpgrade=rebind` (on a single server:
`supportx-install up --rebind-licence`): the same installation ID gets a new key, and the
installation stays read-only until Extravis re-issues the licence for it. Run the next upgrades
without the setting. `init` never does this by itself: with an installation recorded and no key
it refuses with `rebind_needed` (a restored database, or a key Secret deleted by mistake), so a
routine `supportx-install up` never re-binds silently. A key field that is there but holds no
valid key (a hand edit, a damaged backup) is not a lost keystore: activation stops with
`key_corrupt` and never offers a rebind. Change nothing and send a support bundle to Extravis.
`onUpgrade=init` resumes a first activation that never finished; any other value is refused by the
chart.

## Release flags (ADR-058)

Release flags hide unfinished work until it ships (architecture.md §16.1). They are never
licensing: the licence still says everything the edition includes, and Admin › Licence and plan
shows a flagged-off feature as "coming in a later release".

- Set them in the Helm value `releaseFlags`, as `{code: true|false}`. The API reads them at start,
  so a change takes effect after the upgrade restarts it.
- The codes are listed in `backend/app/shared/release_flags/registry.py`, each with its default
  and owner. An unknown code is ignored (logged once at start).
- Shipped off: `projects`, `msp`, `sandbox`, `config_as_code`, `custom_functions`,
  `compliance_packs`, and `esm` (desks, hidden for the POC; D-226).

## Temporal's shard count is set once

The bundled Temporal fixes its number of history shards when its database is first created and
won't start with another. `values-single-node.yaml` uses **8** (one node runs a few hundred timers
a minute, and 8 start in seconds); the chart's default, for clusters, is 512. Choose it before the
first install and never change it afterwards:

- On install and upgrade the chart reads the running server's count (its `NUM_HISTORY_SHARDS`)
  and refuses a `temporal.bundled.historyShards` that differs, naming both numbers. An existing
  install keeps its count: an install made before 8 became the single-node default keeps 512, so
  set `temporal.bundled.historyShards: 512` in your values file.
- Where the chart can't read the cluster (`helm template`, GitOps), set
  `temporal.bundled.liveHistoryShards` to the installation's count.
- **The guard needs the running server.** If the Temporal Deployment is gone but its database
  stays (bundled Temporal turned off, then on again), there is nothing to read and the guard
  passes: set `temporal.bundled.liveHistoryShards` to the count it was created with before
  turning it back on.
- Only for a Temporal database you wiped on purpose, `temporal.bundled.reshardAcknowledged: true`
  lets the count change.

## Upgrading: the licence check

On a licence-file install (`app.entitlementProvider: licence_file`), every `helm upgrade` first
runs the `<release>-licence-check` Job (a pre-upgrade hook, WP-013) in the **new** release's
image. It compares the release's date (fixed when the image is built, in `app/build_info.py`; no setting can change it) with
the licence's `maintenance_until` (architecture.md §13.5):

- **Within maintenance:** the upgrade goes ahead. The Job prints
  `licence check: Release dated 2027-03-01 is within maintenance (until 2027-06-30).`
- **After maintenance:** the hook fails and Helm stops **before any resource changes**. The Job's
  log says, for example: `licence check: This release is dated 2027-07-01, after the licence's
  maintenance_until (2027-06-30). Nothing has been changed. Import a renewed licence, then run the
  upgrade again.` (`kubectl logs job/<release>-licence-check -n <namespace>`).
- **Passes with a warning:** no licence file, an image without a release date (internal dev
  builds), or a licence the core refuses. A refused licence leaves the installation read-only
  before and after the upgrade (D-212). The running release also checks its own date at every
  start and re-check: a release dated after the licence's `maintenance_until` runs **read-only**
  (`maintenance_expired`) even if the hook was passed this way, until a renewed licence is
  imported (no restart needed).

**Recovery after a refused upgrade:** get a renewed licence from Extravis, replace the licence file
in the Secret named by `app.licenceSecret` (key `licence.json`), then run the same `helm upgrade`
again. The running release keeps working throughout: nothing was changed.

## Upgrading an existing install: the sign-in clients' fixed IDs

The sign-in address job reads and writes the console and portal clients in Keycloak by their
internal IDs; it isn't allowed to search clients (#655). A new realm is created with the IDs in
`keycloak.clientIds.console` and `keycloak.clientIds.portal`. A realm that existed before this
release has other IDs, so on upgrade the Keycloak setup Job stops before changing anything. Its
log shows each client's current ID and the exact value to set, for example:

```
keycloak identity: REFUSED: the sign-in clients' internal IDs differ from the configured ones. ...
  keycloak.clientIds.console: "3f1c..."   # supportx-console; configured 8de88900-...
```

Set those values (in your values file, or with `--set`) and upgrade again. The IDs aren't secret,
and an admin can also read them in Keycloak's admin console (Clients, then the client's URL).
Never delete or recreate a client to change its ID: that signs everyone out and replaces the
client's secret.

On a local dev stack whose realm predates this, set `SUPPORTX_OIDC_CONSOLE_CLIENT_UUID` and
`SUPPORTX_OIDC_PORTAL_CLIENT_UUID` in `backend/.env` to the printed IDs; `make keycloak-identity`
and the address job both read them.


## Troubleshooting

- Pods stuck in `Init`: `kubectl -n supportx logs job/supportx-migrate-<revision>`.
- `helm upgrade` fails on `--wait`: `kubectl -n supportx get pods` and `kubectl -n supportx
  describe pod <pod>`; Keycloak needs about a minute to build itself at start.
- After changing the dev realm file: Keycloak imports it only when the realm does not exist yet;
  recreate the cluster (`make cluster-down cluster-up deploy-dev`).
