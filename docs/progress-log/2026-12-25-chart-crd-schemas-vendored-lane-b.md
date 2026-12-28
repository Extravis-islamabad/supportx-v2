### 2026-12-25 — The chart's CRD schemas vendored: kubeconform needs no network for them (lane B)

**Why.** The merge queue dropped #1079 (console only) at 08:23Z: the `chart` job's kubeconform gave
up downloading two CRD schemas (HTTPRoute, Pooler) from raw.githubusercontent.com after three tries
(queue run 51748847710), so any PR in the queue could hit it. kubeconform tries the default location
first and a network failure there stops it rather than falling through to the CRD catalog. The
coordinator chose vendoring over retries (deterministic, no network, the air-gapped direction).

**Changed.**
- `deploy/helm/schemas/`: the ten CRD schemas the chart renders in any profile (CNPG Cluster,
  Database, Pooler, ScheduledBackup; Barman Cloud ObjectStore; cert-manager Certificate, Issuer;
  Gateway API Gateway, HTTPRoute; PodMonitor), unchanged from datreeio/CRDs-catalog at `501527ab9c40`
  (the commit chart-lint.sh already pinned), at the catalog's paths; the README names the source and
  each file's sha256.
- `deploy/scripts/chart-lint.sh`: kubeconform reads `deploy/helm/schemas` first, then the default
  (built-in kinds, still cached by CI); the remote CRD catalog is gone. A CRD the chart starts
  rendering without a vendored schema fails the lint, never silently.
- CI's schema-cache comment updated.

**Tests.** `tests/test_chart_crd_schemas.py`: each file matches its pinned sha256 and every file is
listed; the vendored location comes first and nothing remote for CRDs; every CRD kind in the
templates has a schema (the pattern checks it still finds some). `make chart-lint` locally with an
empty cache: every profile valid, 0 errors, and none of the 18 downloaded schemas is a CRD.
