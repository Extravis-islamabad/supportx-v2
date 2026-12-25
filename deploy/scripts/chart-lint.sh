#!/usr/bin/env bash
# Lint and validate the supportx chart for every profile (make chart-lint; CI on every PR, WP-014).
#
#   1. helm lint --strict per profile
#   2. helm template per profile, validated by kubeconform against the Kubernetes 1.36 schemas and
#      the CRD schemas (CloudNativePG, Gateway API, Prometheus Operator) from a pinned catalog
#   3. the single-node output is compared with the committed golden file, so every change to
#      what customers would install shows up in review (UPDATE_GOLDEN=1 rewrites it)
#   4. the same for the on-prem monitoring chart (deploy/helm/supportx-monitoring, WP-014b) per
#      profile, with its own golden file, release-size budget, air-gap check and alert-rule check
#   5. no profile's pods (either chart) carry a secret as a literal env value
#      (deploy/scripts/check-secret-env.py)
#
# Rendered manifests are left in $CHART_RENDER_DIR (default: a temp dir) for the Trivy config scan.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
CHART="$ROOT/deploy/helm/supportx"
OUT="${CHART_RENDER_DIR:-$(mktemp -d)}"
mkdir -p "$OUT"
K8S_VERSION="1.36.5"
# The CRDs' schemas are vendored (deploy/helm/schemas, its README names the source commit and each
# file's sha256): kubeconform reads them from the repository, never from the network, so a GitHub
# hiccup can no longer fail a queue run (#1079's run 51748847710: two CRD schemas "giving up after
# 3 attempts"). A CRD the chart starts rendering needs its schema added there (or the lint fails).
CRD_SCHEMAS="$ROOT/deploy/helm/schemas"

# name | values files and flags
PROFILES=(
  "dev|-f $CHART/values-dev.yaml"
  "single-node|-f $CHART/values-single-node.yaml --set publicUrl=https://supportx.example.com --set routing.hostnames={supportx.example.com} --set routing.gateway.tlsSecret=supportx-tls"
  "staging|-f $CHART/values-single-node.yaml -f $CHART/values-staging.yaml"
  "poc|-f $CHART/values-single-node.yaml -f $CHART/values-poc.yaml --set publicUrl=https://supportx.example.com --set routing.hostnames={supportx.example.com} --set routing.gateway.tlsSecret=supportx-tls"
  "ingress|-f $CHART/values-single-node.yaml --set publicUrl=https://supportx.example.com --set routing.mode=ingress --set routing.ingress.tlsSecret=supportx-tls --set routing.hostnames={supportx.example.com}"
  "external-db|-f $CHART/values-single-node.yaml --set publicUrl=https://supportx.example.com --set routing.gateway.tlsSecret=supportx-tls --set postgresql.mode=external --set postgresql.external.host=db.example.com --set temporal.bundled.enabled=false --set temporal.address=temporal.example.com:7233"
  "podmonitors|-f $CHART/values-dev.yaml --set metrics.podMonitors=true"
  "ha-ci|-f $CHART/values-dev.yaml -f $CHART/values-ha.yaml -f $CHART/values-ha-ci.yaml --set networkPolicies.egress.kubeApiCidrs={10.0.0.10/32}"
  "ha|-f $CHART/values-ha.yaml --set publicUrl=https://supportx.example.com --set routing.hostnames={supportx.example.com} --set routing.gateway.tlsSecret=supportx-tls"
  "backups|-f $CHART/values-ha.yaml --set publicUrl=https://supportx.example.com --set routing.hostnames={supportx.example.com} --set routing.gateway.tlsSecret=supportx-tls --set postgresql.cnpg.backup.enabled=true"
  "ldap|-f $CHART/values-single-node.yaml --set publicUrl=https://supportx.example.com --set routing.hostnames={supportx.example.com} --set routing.gateway.tlsSecret=supportx-tls --set directory.ldap.enabled=true"
  "licence|-f $CHART/values-single-node.yaml --set publicUrl=https://supportx.example.com --set routing.hostnames={supportx.example.com} --set routing.gateway.tlsSecret=supportx-tls --set app.entitlementProvider=licence_file --set app.licenceSecret=supportx-licence"
  "ai-models|-f $CHART/values-single-node.yaml --set publicUrl=https://supportx.example.com --set routing.hostnames={supportx.example.com} --set routing.gateway.tlsSecret=supportx-tls --set ai.local.enabled=true"
  "ai-gpu|-f $CHART/values-single-node.yaml --set publicUrl=https://supportx.example.com --set routing.hostnames={supportx.example.com} --set routing.gateway.tlsSecret=supportx-tls --set ai.local.enabled=true --set ai.gpu.enabled=true --set ai.gpu.resourceName=nvidia.com/gpu"
  "ai-bundle|-f $CHART/values-single-node.yaml --set publicUrl=https://supportx.example.com --set routing.hostnames={supportx.example.com} --set routing.gateway.tlsSecret=supportx-tls --set ai.local.enabled=true --set ai.gpu.enabled=true --set ai.gpu.resourceName=nvidia.com/gpu --set ai.weights.source=bundle --set ai.weights.bundle.claimName=supportx-ai-bundle"
)

for entry in "${PROFILES[@]}"; do
  name="${entry%%|*}"
  # shellcheck disable=SC2086 # the flags are meant to be split
  args=(${entry#*|})
  echo "== $name"
  helm lint "$CHART" --strict "${args[@]}" --quiet
  helm template supportx "$CHART" --namespace supportx "${args[@]}" > "$OUT/$name.yaml"
  if command -v kubeconform >/dev/null 2>&1; then
    # KUBECONFORM_CACHE (CI): the downloaded schemas are kept between runs, so a GitHub hiccup
    # on raw.githubusercontent.com cannot fail the job (merge-group run 45238820139, #582).
    cache=()
    if [ -n "${KUBECONFORM_CACHE:-}" ]; then
      mkdir -p "$KUBECONFORM_CACHE"
      cache=(-cache "$KUBECONFORM_CACHE")
    fi
    kubeconform -strict -summary -kubernetes-version "$K8S_VERSION" ${cache[@]+"${cache[@]}"} \
      -schema-location "$CRD_SCHEMAS/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json" \
      -schema-location default \
      "$OUT/$name.yaml"
  else
    echo "kubeconform not installed: schema validation skipped (CI always runs it)"
  fi
done

# The Helm release fits in its Secret (at most 1 MiB): Helm keeps every release as one Secret of
# base64(gzip(JSON)), the JSON carrying each chart file and the rendered manifest. Cluster run
# 43345912681 failed `helm install` at that limit ("data: Too long"). (packaged chart + gzipped
# manifest) x 4/3 tracks the Secret closely (about 1.0 MB just before that failure); the guard
# keeps a quarter of the limit free. Large data belongs in an image, not in the chart.
RELEASE_BUDGET=750000
PKG="$(helm package "$CHART" -d "$OUT" | awk '{print $NF}')"
for name in ha-ci ha single-node dev; do
  size=$(( ($(wc -c <"$PKG") + $(gzip -c "$OUT/$name.yaml" | wc -c)) * 4 / 3 ))
  [ "$size" -le "$RELEASE_BUDGET" ] || {
    echo "$name: the Helm release would be about $size bytes (budget $RELEASE_BUDGET; the Secret holding it is capped at 1048576)" >&2
    exit 1
  }
done
echo "release size: every profile's Helm release well under its 1 MiB Secret (about $size bytes for dev)"

# On-prem LDAP (D-118, product owner 2026-11-03): the federation secret reaches exactly the
# keycloak-identity Job and the consumers worker with LDAP on, no pod without it, and the chart
# refuses LDAP on a multi-tenant installation (a shared realm would show its people to everyone).
federation_pods() { grep -c 'SUPPORTX_KEYCLOAK_FEDERATION_CLIENT_SECRET' "$1" || true; }
[ "$(federation_pods "$OUT/ldap.yaml")" = "2" ] || { echo "ldap: the federation secret must reach exactly 2 pods" >&2; exit 1; }
[ "$(federation_pods "$OUT/single-node.yaml")" = "0" ] || { echo "single-node: no pod may hold the federation secret without LDAP" >&2; exit 1; }
LDAP_ARGS=""  # found by name, so adding a profile never shifts it
for entry in "${PROFILES[@]}"; do [ "${entry%%|*}" = ldap ] && LDAP_ARGS="${entry#*|}"; done
[ -n "$LDAP_ARGS" ] || { echo "chart-lint: no ldap profile" >&2; exit 1; }
# shellcheck disable=SC2086 # the flags are meant to be split
if helm template supportx "$CHART" --namespace supportx $LDAP_ARGS --set multiTenant=true >/dev/null 2>&1; then
  echo "ldap: the chart must refuse directory.ldap.enabled with multiTenant: true" >&2
  exit 1
fi
# HA (WP-014b): every SupportX Deployment that runs more than one copy (or scales), and the
# PgBouncer Pooler, has a PodDisruptionBudget of the same name and podAntiAffinity, so losing or
# draining one node never takes every copy. The Pooler must run more than one copy: every API
# request goes through it (the node-loss test lost the only one).
awk '
  /^---/ { flush(); kind = ""; name = ""; copies = 0; anti = 0; next }
  /^kind: / { kind = $2 }
  /^  name: supportx-/ && name == "" { name = $2 }
  /^  replicas: [0-9]+/ { copies = $2 }
  /^  minReplicas: [0-9]+/ { copies = $2 }
  /^  instances: [0-9]+/ { copies = $2 }
  /podAntiAffinity:/ { anti = 1 }
  function flush() {
    if (kind == "Deployment" && copies > 1) { multi[name] = 1; if (!anti) bare[name] = 1 }
    if (kind == "HorizontalPodAutoscaler") { multi[name] = 1 }
    if (kind == "Pooler") { poolers++; if (copies > 1) { multi[name] = 1; if (!anti) bare[name] = 1 } else single[name] = 1 }
    if (kind == "PodDisruptionBudget") { pdb[name] = 1 }
  }
  END {
    flush(); bad = 0
    if (poolers == 0) { print "HA: no PgBouncer Pooler rendered"; bad = 1 }
    for (n in single) { print "HA: " n " runs one copy"; bad = 1 }
    for (n in multi) {
      if (!(n in pdb)) { print "HA: " n " runs several copies without a PodDisruptionBudget"; bad = 1 }
      if (n in bare) { print "HA: " n " runs several copies without podAntiAffinity"; bad = 1 }
    }
    exit bad
  }
' "$OUT/ha.yaml" || { echo "HA profile check failed"; exit 1; }
echo "HA: every multi-copy component has a PodDisruptionBudget and anti-affinity"
# Valkey and Sentinel resolve their peers by name: short lookups (dnsConfig) of fully qualified
# names, so a CoreDNS outage never stalls Sentinel into TILT (Cluster run 43082299609).
# shellcheck disable=SC2016 # the rendered script's own $DOMAIN, not this shell's
{ grep -q '{name: ndots, value: "1"}' "$OUT/ha.yaml" && grep -q 'supportx-valkey-headless\.\$DOMAIN' "$OUT/ha.yaml"; } ||
  { echo "HA: Valkey needs its dnsConfig (ndots 1) and fully qualified peer names"; exit 1; }
echo "HA: Valkey resolves fully qualified peer names with short lookups"
# HA Valkey metrics (WP-014b): each pod runs redis_exporter on 9121 (port `metrics`) beside the
# server, over TLS to its own server, its password from the Secret; the bundled single-node
# Valkey keeps its own chart's exporter.
for p in ha ha-ci; do
  vk="$(awk '/^kind: StatefulSet$/{s=1} s&&/^  name: supportx-valkey$/{f=1} /^---/{if(f)exit; s=0} f' "$OUT/$p.yaml")"
  grep -q 'image: ghcr.io/oliver006/redis_exporter:v[0-9.]*@sha256:[0-9a-f]\{64\}$' <<<"$vk" || { echo "$p: HA Valkey needs its pinned exporter" >&2; exit 1; }
  grep -q -- '- {name: metrics, containerPort: 9121}' <<<"$vk" || { echo "$p: the exporter serves 9121 as port metrics" >&2; exit 1; }
  grep -q 'name: REDIS_PASSWORD$' <<<"$vk" && grep -A1 'name: REDIS_PASSWORD$' <<<"$vk" | grep -q 'secretKeyRef' ||
    { echo "$p: the exporter's password comes from the Secret" >&2; exit 1; }
  grep -q 'value: "rediss://localhost:6379"' <<<"$vk" || { echo "$p: the exporter speaks TLS to its own server" >&2; exit 1; }
done
echo "HA: every Valkey pod exports metrics on 9121 (pinned exporter, password from the Secret)"

# HA SeaweedFS (D-166): the HA profile runs SeaweedFS's own replication (three masters in one raft
# group with replication 001, three volume servers, two filers behind the app's unchanged S3
# Service), its filers' role signs in to its own database only, and the store's password is never
# in a ConfigMap. Single-node keeps the one pod; external object storage renders none of it.
HA_ARGS=""
for entry in "${PROFILES[@]}"; do [ "${entry%%|*}" = ha ] && HA_ARGS="${entry#*|}"; done
[ -n "$HA_ARGS" ] || { echo "chart-lint: no ha profile" >&2; exit 1; }
sw_fail() { echo "seaweedfs-ha: $*" >&2; exit 1; }
copies_of() {  # copies_of <file> <kind> <name>: spec.replicas of that object
  awk -v kind="$2" -v name="$3" '/^---/ { k = ""; n = "" } /^kind: / { k = $2 }
    /^  name: / && n == "" { n = $2 } k == kind && n == name && /^  replicas: / { print $2; exit }' "$1"
}
[ "$(copies_of "$OUT/ha.yaml" StatefulSet supportx-seaweedfs-master)" = 3 ] || sw_fail "three masters"
[ "$(copies_of "$OUT/ha.yaml" StatefulSet supportx-seaweedfs-volume)" = 3 ] || sw_fail "three volume servers"
[ "$(copies_of "$OUT/ha.yaml" Deployment supportx-seaweedfs-filer)" = 2 ] || sw_fail "two filers"
grep -q -- '- -defaultReplication=001$' "$OUT/ha.yaml" || sw_fail "replication 001"
grep -q -- '- -peers=supportx-seaweedfs-master-0.supportx-seaweedfs-master:9333,supportx-seaweedfs-master-1.supportx-seaweedfs-master:9333,supportx-seaweedfs-master-2.supportx-seaweedfs-master:9333$' "$OUT/ha.yaml" ||
  sw_fail "the masters' raft peers"
[ "$(grep -c -- '- -telemetry=false$' "$OUT/ha.yaml" || true)" = 1 ] || sw_fail "the masters send no usage statistics"
# The app's S3 Service keeps its name and port and now selects the filers.
awk '/^---/ { svc = 0 } /^kind: Service$/ { svc = 1 } svc && /^  name: supportx-seaweedfs$/ { found = 1 }
  found && /app.kubernetes.io\/component: seaweedfs-filer/ { ok = 1; exit } END { exit !ok }' "$OUT/ha.yaml" ||
  sw_fail "the supportx-seaweedfs Service selects the filers"
grep -q -- '- hostssl seaweedfs_filer seaweedfs_filer all scram-sha-256$' "$OUT/ha.yaml" || sw_fail "the filers' role signs in to its own database"
grep -q -- '- host all seaweedfs_filer all reject$' "$OUT/ha.yaml" || sw_fail "the filers' role is refused everywhere else"
grep -q '^    password = ""$' "$OUT/ha.yaml" || sw_fail "filer.toml carries no password"
grep -q 'name: WEED_POSTGRES2_PASSWORD' "$OUT/ha.yaml" || sw_fail "the filer's store password from its Secret"
for name in single-node dev; do
  grep -q 'seaweedfs-master\|seaweedfs_filer' "$OUT/$name.yaml" && sw_fail "$name must keep the single SeaweedFS pod"
done
# shellcheck disable=SC2086 # the flags are meant to be split
helm template supportx "$CHART" --namespace supportx $HA_ARGS --set objectStorage.mode=external \
  --set objectStorage.external.endpoint=https://s3.example.com | grep -q 'seaweedfs' &&
  sw_fail "external object storage renders no SeaweedFS"
# shellcheck disable=SC2086
if helm template supportx "$CHART" --namespace supportx $HA_ARGS --set objectStorage.seaweedfs.ha.replication=000 >/dev/null 2>&1; then
  sw_fail "the chart must refuse replication 000"
fi
# shellcheck disable=SC2086
if helm template supportx "$CHART" --namespace supportx $HA_ARGS --set postgresql.mode=external \
  --set postgresql.external.host=db.example.com --set temporal.bundled.enabled=false >/dev/null 2>&1; then
  sw_fail "the chart must refuse HA SeaweedFS without this release's CloudNativePG cluster"
fi
echo "seaweedfs-ha: 3 masters (001), 3 volume servers, 2 filers behind the same Service; filer role confined; single-node and external unchanged"

# Egress allow-list (WP-014b): offline (helm template, GitOps) the chart can't read the control
# plane's addresses, so with egress on and no kubeApiCidrs it must refuse, never fall back to an
# open 0.0.0.0/0. With them set (the ha-ci profile above) every kube-API rule uses exactly them.
if helm template supportx "$CHART" --namespace supportx -f "$CHART/values-dev.yaml" \
  --set networkPolicies.egress.enabled=true >/dev/null 2>"$OUT/egress-refused.txt"; then
  echo "egress: the chart must refuse egress on without kubeApiCidrs when it can't read the cluster" >&2
  exit 1
fi
grep -q "kubeApiCidrs" "$OUT/egress-refused.txt" || { echo "egress: the refusal must name kubeApiCidrs" >&2; exit 1; }
# Only the egress policies: dev-only ingress rules (NodePorts) use 0.0.0.0/0 on purpose.
if awk '/^---/ { if (egress && open) found = 1; egress = 0; open = 0 }
        /policyTypes: \[Egress\]/ { egress = 1 }
        /0\.0\.0\.0\/0/ { open = 1 }
        END { if (egress && open) found = 1; exit !found }' "$OUT/ha-ci.yaml"; then
  echo "egress: no egress rule may allow 0.0.0.0/0 (ha-ci)" >&2; exit 1
fi
echo "egress: refused without the control plane's addresses; no open 0.0.0.0/0 rule"

# Backups (WP-014b): the in-cluster dev target renders as it is; any external target must be
# encrypted at rest, by `encryption` or a stated bucket policy, or the chart refuses (fails closed).
BK="helm template supportx $CHART --namespace supportx -f $CHART/values-dev.yaml --set postgresql.cnpg.backup.enabled=true"
EXT="--set postgresql.cnpg.backup.endpointURL=https://s3.example.com --set postgresql.cnpg.backup.destinationPath=s3://backups/pg"
sse_lines() { grep -c '^      encryption: ' "$1" || true; }  # the ObjectStore's wal and data lines
# shellcheck disable=SC2086 # the flags are meant to be split
$BK > "$OUT/backup-in-cluster.yaml" || { echo "backups: the in-cluster target must render" >&2; exit 1; }
[ "$(sse_lines "$OUT/backup-in-cluster.yaml")" = 0 ] ||
  { echo "backups: encryption auto requests nothing in this release's SeaweedFS" >&2; exit 1; }
# encryption auto (the default, REQ-SEC-039 AC3): an external target gets AES256 on WAL and data.
# shellcheck disable=SC2086
$BK $EXT > "$OUT/backup-external.yaml" || { echo "backups: an external target must render with auto" >&2; exit 1; }
[ "$(grep -c '^      encryption: AES256$' "$OUT/backup-external.yaml" || true)" = 2 ] ||
  { echo "backups: encryption auto must request AES256 for WAL and base backups off-cluster" >&2; exit 1; }
# shellcheck disable=SC2086
$BK $EXT --set postgresql.cnpg.backup.encryptionByBucketPolicy=true > "$OUT/backup-policy.yaml" ||
  { echo "backups: a stated bucket policy must render" >&2; exit 1; }
[ "$(sse_lines "$OUT/backup-policy.yaml")" = 0 ] ||
  { echo "backups: with a stated bucket policy auto requests nothing (the policy may demand another header)" >&2; exit 1; }
# shellcheck disable=SC2086
if $BK $EXT --set-string postgresql.cnpg.backup.encryption= >/dev/null 2>"$OUT/backup-refused.txt"; then
  echo "backups: an unencrypted external target must be refused" >&2; exit 1
fi
grep -q "encrypted at rest" "$OUT/backup-refused.txt" || { echo "backups: the refusal must say why" >&2; exit 1; }
# shellcheck disable=SC2086
if $BK $EXT --set postgresql.cnpg.backup.encryption=AES128 >/dev/null 2>&1; then
  echo "backups: an unknown encryption value must be refused" >&2; exit 1
fi
# shellcheck disable=SC2086
$BK $EXT --set postgresql.cnpg.backup.encryption=aws:kms >/dev/null || { echo "backups: aws:kms must render" >&2; exit 1; }
echo "backups: in-cluster renders without SSE; external gets AES256 by default, refused only when unencrypted on purpose"

# Local AI (WP-037): off by default; on, every weight file is checked against its pinned sha256
# before the server starts, only the gateway's pods reach the servers, and the GPU node needs its
# device plugin's resource name (no vendor assumed).
[ "$(grep -c 'llm-' "$OUT/single-node.yaml" || true)" = "0" ] || { echo "ai: the model servers must be off by default" >&2; exit 1; }
WEIGHTS="$(grep -c 'sha256sum -c' "$OUT/ai-models.yaml" || true)"
[ "$WEIGHTS" = "2" ] || { echo "ai-models: both CPU servers must check their weights ($WEIGHTS)" >&2; exit 1; }
grep -q "llm-ingress" "$OUT/ai-models.yaml" || { echo "ai-models: the servers need their ingress policy" >&2; exit 1; }
AI_ARGS=""
for entry in "${PROFILES[@]}"; do [ "${entry%%|*}" = ai-models ] && AI_ARGS="${entry#*|}"; done
# shellcheck disable=SC2086 # the flags are meant to be split
if helm template supportx "$CHART" --namespace supportx $AI_ARGS --set ai.gpu.enabled=true >/dev/null 2>&1; then
  echo "ai-gpu: the chart must refuse a GPU node without ai.gpu.resourceName" >&2; exit 1
fi
echo "ai: off by default; weights checked before start; GPU resource required"

# The bundled Temporal needs this release's CloudNativePG cluster: with an external database the
# chart refuses it (run Temporal yourself and set temporal.address).
EXT_ARGS=""
for entry in "${PROFILES[@]}"; do [ "${entry%%|*}" = external-db ] && EXT_ARGS="${entry#*|}"; done
# shellcheck disable=SC2086 # the flags are meant to be split
if helm template supportx "$CHART" --namespace supportx $EXT_ARGS --set temporal.bundled.enabled=true >/dev/null 2>&1; then
  echo "temporal: the chart must refuse the bundled Temporal with an external database" >&2; exit 1
fi
echo "temporal: bundled only on the release's CloudNativePG cluster"

# Transport security (audit row 5; docs/deployment.md). HTTPS at the gateway by default: the app
# routes hang off the HTTPS listener and plain HTTP only redirects (301). The dev profile (the
# local k3d cluster, plain http on supportx.localhost) keeps one HTTP listener and no redirect.
for p in single-node ha; do
  grep -q "name: supportx-https-redirect" "$OUT/$p.yaml" || { echo "$p: no http-to-https redirect" >&2; exit 1; }
  [ "$(grep -c 'protocol: HTTPS' "$OUT/$p.yaml" || true)" = "1" ] || { echo "$p: no HTTPS listener" >&2; exit 1; }
done
grep -q "protocol: HTTPS" "$OUT/dev.yaml" && { echo "dev: plain http on the local cluster only" >&2; exit 1; }
grep -q "supportx-https-redirect" "$OUT/dev.yaml" && { echo "dev: no redirect on the local cluster" >&2; exit 1; }
SN="-f $CHART/values-single-node.yaml"
# shellcheck disable=SC2086 # the flags are meant to be split
if helm template supportx "$CHART" --namespace supportx $SN --set publicUrl=https://supportx.example.com >/dev/null 2>&1; then
  echo "routing: TLS on without a certificate (secretName or issuerRef) must be refused" >&2; exit 1
fi
# shellcheck disable=SC2086
if helm template supportx "$CHART" --namespace supportx $SN --set publicUrl=http://supportx.example.com \
  --set routing.tls.secretName=t >/dev/null 2>&1; then
  echo "routing: TLS on with an http:// publicUrl must be refused" >&2; exit 1
fi
# shellcheck disable=SC2086
ISSUED="$(helm template supportx "$CHART" --namespace supportx $SN --set publicUrl=https://supportx.example.com \
  --set routing.tls.issuerRef.name=corp --set routing.tls.issuerRef.kind=ClusterIssuer \
  --show-only templates/routing.yaml)"
grep -q "kind: Certificate" <<<"$ISSUED" || { echo "routing: issuerRef must render a cert-manager Certificate" >&2; exit 1; }
echo "transport: HTTPS with an http redirect by default; dev plain http; misconfigurations refused"
# TLS 1.2 or newer at Traefik (REQ-SEC-039 AC1): every Traefik HelmChartConfig the repo ships sets
# the `default` TLSOption's floor, the only one the Gateway's HTTPS listener uses (the reasons in
# deploy/k3d/traefik-config.yaml; backend/tests/test_traefik_tls_options.py checks the ciphers).
# The k3d smoke proves the handshake (deploy/k3d/tls-check.sh).
traefik_configs=0
while IFS= read -r f; do
  grep -q '^  name: traefik$' "$f" || continue
  traefik_configs=$((traefik_configs + 1))
  grep -A2 '^    tlsOptions:$' "$f" | grep -q '^        minVersion: VersionTLS12$' ||
    { echo "${f#"$ROOT"/}: tlsOptions.default must set minVersion: VersionTLS12 (REQ-SEC-039)" >&2; exit 1; }
done < <(grep -rl --include='*.yaml' '^kind: HelmChartConfig$' "$ROOT/deploy")
[ "$traefik_configs" -ge 3 ] || { echo "tls: expected 3 or more Traefik configs, found $traefik_configs" >&2; exit 1; }
echo "tls: all $traefik_configs Traefik configs refuse TLS below 1.2"
# Valkey TLS in the HA profiles (values-ha.yaml): servers and sentinels TLS only, the app on
# valkeys:// with the internal CA, the CA's key in no pod; nothing of it without valkeyHa.tls.
for p in ha ha-ci; do
  grep -q 'echo "tls-port 26379"' "$OUT/$p.yaml" || { echo "$p: Valkey's sentinels must speak TLS" >&2; exit 1; }
  grep -q 'echo "port 0"' "$OUT/$p.yaml" || { echo "$p: Valkey must have no plaintext port" >&2; exit 1; }
  grep -q 'value: "valkeys://' "$OUT/$p.yaml" || { echo "$p: the app must use valkeys://" >&2; exit 1; }
  grep -q 'SUPPORTX_VALKEY_TLS_CA_FILE' "$OUT/$p.yaml" || { echo "$p: the app needs the CA" >&2; exit 1; }
  if grep -q 'secretName: supportx-internal-ca}' "$OUT/$p.yaml"; then
    echo "$p: the internal CA Secret is mounted whole (its key): mount ca.crt only" >&2; exit 1
  fi
done
grep -q 'valkeys://\|kind: Issuer' "$OUT/single-node.yaml" && { echo "single-node: no internal TLS without valkeyHa" >&2; exit 1; }
# NATS TLS in the HA profiles: clients and routes, the app on tls:// with the CA; monitoring
# (8222, the probes and the exporter) stays plain http; single-node keeps nats://.
for p in ha ha-ci; do
  grep -q '"tls://supportx-nats-0.supportx-nats-headless:6222"' "$OUT/$p.yaml" || { echo "$p: NATS routes must be TLS" >&2; exit 1; }
  grep -q 'value: "tls://supportx:' "$OUT/$p.yaml" || { echo "$p: the app must use tls:// to NATS" >&2; exit 1; }
  grep -q 'SUPPORTX_NATS_TLS_CA_FILE' "$OUT/$p.yaml" || { echo "$p: the app needs the NATS CA" >&2; exit 1; }
  grep -q '"http_port": 8222' "$OUT/$p.yaml" || { echo "$p: NATS monitoring must stay on http 8222" >&2; exit 1; }
done
grep -q 'value: "nats://supportx:' "$OUT/single-node.yaml" || { echo "single-node: NATS stays nats:// without TLS" >&2; exit 1; }
# PostgreSQL verify-full in the HA profiles: the app, the workers and the migrate Job get
# CloudNativePG's CA (ca.crt only) and the cluster's certificate names the pooler. An external
# database with verification on needs its CA Secret. Dev and single-node: not yet (values files).
for p in ha ha-ci; do
  [ "$(grep -c 'secretName: supportx-pg-ca, items: \[{key: ca.crt' "$OUT/$p.yaml" || true)" -ge 3 ] ||
    { echo "$p: the app, workers and migrate Job need CloudNativePG's CA" >&2; exit 1; }
  grep -q -- '- supportx-pg-pooler.supportx.svc$' "$OUT/$p.yaml" || { echo "$p: the server certificate must name the pooler" >&2; exit 1; }
  grep -q 'SUPPORTX_DATABASE_SSL_ROOT_CERT' "$OUT/$p.yaml" || { echo "$p: no verify-full to PostgreSQL" >&2; exit 1; }
done
grep -q 'SUPPORTX_DATABASE_SSL_ROOT_CERT' "$OUT/single-node.yaml" && { echo "single-node: PostgreSQL verification is HA-first" >&2; exit 1; }
# HA with an external database keeps its files in an external store too: the replicated
# SeaweedFS's metadata lives in the release's own CloudNativePG cluster (D-166).
EXT_TLS="-f $CHART/values-ha.yaml --set publicUrl=https://supportx.example.com --set routing.tls.secretName=t --set postgresql.mode=external --set postgresql.external.host=db.example.com --set temporal.bundled.enabled=false --set temporal.address=temporal.example.com:7233 --set objectStorage.mode=external --set objectStorage.external.endpoint=https://s3.example.com"
# shellcheck disable=SC2086 # the flags are meant to be split
# Refused for that reason, not another one (lane C, #467): the message must name caSecret.
if EXT_ERR="$(helm template supportx "$CHART" --namespace supportx $EXT_TLS 2>&1 >/dev/null)"; then
  echo "postgresql: verify on with an external database and no caSecret must be refused" >&2; exit 1
fi
grep -q 'postgresql.external.caSecret' <<<"$EXT_ERR" ||
  { echo "postgresql: refused, but not for the missing caSecret: $EXT_ERR" >&2; exit 1; }
# Captured first: grep -q stops reading early, and pipefail would then count helm's broken pipe.
# shellcheck disable=SC2086
EXT_OUT="$(helm template supportx "$CHART" --namespace supportx $EXT_TLS --set postgresql.external.caSecret=db-ca)"
grep -q 'secretName: db-ca, items' <<<"$EXT_OUT" || { echo "postgresql: the external CA Secret must be mounted" >&2; exit 1; }
echo "transport: PostgreSQL verify-full in the HA profiles (CloudNativePG's CA, the pooler named); external needs its CA"

HA_ARGS="-f $CHART/values-ha.yaml --set publicUrl=https://supportx.example.com --set routing.tls.secretName=t"
# Your own issuer (on-prem PKI): no CA of the chart's, and the Secret with its root is required.
# shellcheck disable=SC2086 # the flags are meant to be split
if helm template supportx "$CHART" --namespace supportx $HA_ARGS --set internalTls.issuerRef.name=corp >/dev/null 2>&1; then
  echo "internalTls: issuerRef without caSecret must be refused" >&2; exit 1
fi
# shellcheck disable=SC2086
OWN="$(helm template supportx "$CHART" --namespace supportx $HA_ARGS --set internalTls.issuerRef.name=corp \
  --set internalTls.issuerRef.kind=ClusterIssuer --set internalTls.caSecret=corp-ca)"
grep -q "selfSigned" <<<"$OWN" && { echo "internalTls: with your own issuer the chart makes no CA" >&2; exit 1; }
grep -q "secretName: corp-ca, items" <<<"$OWN" || { echo "internalTls: pods must trust caSecret" >&2; exit 1; }
echo "transport: Valkey and NATS TLS in the HA profiles, the internal CA's key in no pod; own issuer works"

# No SeaweedFS usage statistics to the internet (§1.2): every bundled master opts out, the
# single-node `weed server` (-master.telemetry=false) and the HA masters (-telemetry=false).
grep -q -- '- -master.telemetry=false' "$OUT/single-node.yaml" || { echo "single-node: SeaweedFS must not report usage statistics" >&2; exit 1; }
grep -q -- '- -telemetry=false' "$OUT/ha.yaml" || { echo "ha: SeaweedFS masters must not report usage statistics" >&2; exit 1; }
grep -q 'telemetry.url' "$OUT"/*.yaml && { echo "no SeaweedFS telemetry URL in any profile" >&2; exit 1; }

# Air-gapped AI (AI-005, D-197): with ai.weights.source=bundle every model server's weights come
# from the read-only bundle volume, never a download, and the model servers get no egress; the
# chart refuses a bundle source without its volume, and an unknown source.
ai_fail() { echo "ai-bundle: $*" >&2; exit 1; }
AIB="$OUT/ai-bundle.yaml"
servers=$(grep -c '^  name: supportx-llm-\(cpu\|embed\|gpu\)$' "$AIB" || true)
[ "$(grep -c '{name: SOURCE, value: "bundle"}' "$AIB" || true)" -ge 2 ] || ai_fail "every weights container reads the bundle"
[ "$(grep -c '{name: MIRROR, value: ""}' "$AIB" || true)" = "$(grep -c '{name: SOURCE, value: "bundle"}' "$AIB")" ] ||
  ai_fail "a bundle install never has a mirror"
[ "$(grep -c '{name: bundle, mountPath: /bundle, readOnly: true}' "$AIB" || true)" = "$(grep -c '{name: SOURCE, value: "bundle"}' "$AIB")" ] ||
  ai_fail "the bundle is mounted read-only in every weights container"
grep -q 'claimName: supportx-ai-bundle' "$AIB" || ai_fail "the bundle volume is the named claim"
grep -A16 'name: supportx-llm-no-egress$' "$AIB" | grep -q 'egress: \[\]' || ai_fail "the model servers get no egress"
grep -A16 'name: supportx-llm-no-egress$' "$AIB" | grep -q 'values: \[llm-cpu, llm-embed, llm-gpu\]' ||
  ai_fail "the no-egress rule covers every model server"
grep -q 'llm-no-egress' "$OUT/ai-models.yaml" && ai_fail "a mirror install keeps its egress (the download)"
[ "$servers" -ge 1 ] || ai_fail "the profile renders the model servers"
BUNDLE_ARGS=""  # found by name, so adding a profile never shifts it
for entry in "${PROFILES[@]}"; do [ "${entry%%|*}" = ai-bundle ] && BUNDLE_ARGS="${entry#*|}"; done
# shellcheck disable=SC2086 # the flags are meant to be split
if helm template supportx "$CHART" --namespace supportx $BUNDLE_ARGS --set ai.weights.bundle.claimName= >/dev/null 2>&1; then
  ai_fail "the chart must refuse a bundle source without ai.weights.bundle.claimName"
fi
# shellcheck disable=SC2086
if helm template supportx "$CHART" --namespace supportx $BUNDLE_ARGS --set ai.weights.source=download >/dev/null 2>&1; then
  ai_fail "the chart must refuse an unknown ai.weights.source"
fi
# The egress allow-list on, with an `extra` rule for every pod: the model servers stay out of the
# base rule, so `extra` never gives them a route out; every other pod keeps it (D-197).
EGRESS_ON=(--set networkPolicies.egress.enabled=true --set "networkPolicies.egress.kubeApiCidrs={10.0.0.10/32}"
  --set "networkPolicies.egress.extra[0].to[0].ipBlock.cidr=10.9.9.9/32"
  --set "networkPolicies.egress.extra[0].ports[0].port=3128")
# Rendered to files first: awk stopping early must not cut helm's pipe (pipefail).
# shellcheck disable=SC2086
helm template supportx "$CHART" --namespace supportx $BUNDLE_ARGS "${EGRESS_ON[@]}" > "$OUT/ai-bundle-egress.yaml"
base_rule() { awk '/^  name: supportx-egress-base$/{p=1} p&&/^---/{exit} p' "$1"; }
BASE=$(base_rule "$OUT/ai-bundle-egress.yaml")
grep -q '{key: app.kubernetes.io/component, operator: NotIn, values: \[sign-in-addresses, llm-cpu, llm-embed, llm-gpu\]}' <<<"$BASE" ||
  ai_fail "with egress on, the base rule (and its extra) must leave the model servers out"
grep -q '10.9.9.9/32' <<<"$BASE" || ai_fail "the extra rule still reaches every other pod"
helm template supportx "$CHART" --namespace supportx -f "$CHART/values-dev.yaml" "${EGRESS_ON[@]}" > "$OUT/mirror-egress.yaml"
grep -q '{key: app.kubernetes.io/component, operator: NotIn, values: \[sign-in-addresses\]}' <<<"$(base_rule "$OUT/mirror-egress.yaml")" ||
  ai_fail "a mirror install keeps the base rule on every pod but the sign-in address job (D-190)"
# shellcheck disable=SC2086
if helm template supportx "$CHART" --namespace supportx $BUNDLE_ARGS "${EGRESS_ON[@]}" \
  --set "networkPolicies.egress.components.llm-cpu[0].to[0].ipBlock.cidr=10.9.9.9/32" >/dev/null 2>&1; then
  ai_fail "the chart must refuse an egress rule for a model server in bundle mode"
fi
# shellcheck disable=SC2086
if helm template supportx "$CHART" --namespace supportx $BUNDLE_ARGS --set networkPolicies.enabled=false >/dev/null 2>&1; then
  ai_fail "the chart must refuse bundle mode without the network policies"
fi
echo "ai-bundle: weights only from the read-only bundle, no egress for the model servers (whatever egress.extra holds), guards hold"

# Air-gapped (D-038, WP-014c, a Release 1 blocker found 2026-12-06): with the mirror set, every
# image of the app chart, its NATS and Valkey subcharts and their `helm test` pods comes from it,
# none from a public registry or Docker Hub by default. The subcharts read only their globals, so
# the mirror goes in three keys, and a half-set mirror must not render.
MIRROR=(--set images.registry=zot.local --set global.imageRegistry=zot.local --set global.image.registry=zot.local)
airgap_fail() { echo "air-gap: $*" >&2; exit 1; }
for entry in "single-node|-f $CHART/values-single-node.yaml --set publicUrl=https://supportx.example.com --set routing.hostnames={supportx.example.com} --set routing.gateway.tlsSecret=supportx-tls" \
  "ha|-f $CHART/values-ha.yaml --set publicUrl=https://supportx.example.com --set routing.hostnames={supportx.example.com} --set routing.gateway.tlsSecret=supportx-tls"; do
  name="airgap-${entry%%|*}"
  # shellcheck disable=SC2086 # the flags are meant to be split
  args=(${entry#*|})
  helm template supportx "$CHART" --namespace supportx "${args[@]}" "${MIRROR[@]}" > "$OUT/$name.yaml"
  outside=$(grep -E '^[[:space:]]*(- )?image: ' "$OUT/$name.yaml" | sed -E 's/^[[:space:]]*(- )?image: "?//; s/"$//' | grep -v '^zot\.local/' || true)
  [ -z "$outside" ] || airgap_fail "$name: images not from the mirror:"$'\n'"$outside"
done
grep -q 'image: zot.local/nats@sha256:' "$OUT/airgap-single-node.yaml" || airgap_fail "the NATS image must come from the mirror, by digest"
grep -q 'image: zot.local/valkey/valkey:9.1.2@sha256:' "$OUT/airgap-single-node.yaml" || airgap_fail "the Valkey image must come from the mirror, by digest"
SN_ARGS=(-f "$CHART/values-single-node.yaml" --set publicUrl=https://supportx.example.com --set routing.hostnames={supportx.example.com} --set routing.gateway.tlsSecret=supportx-tls)
# The offline bundle's third-party images (WP-014c S3): every image the single-node and HA
# profiles render, backups on and off, is in deploy/release/third-party.lock.json by its index
# digest, and no lock entry is stale. Our own images are pinned by the release run itself.
helm template supportx "$CHART" --namespace supportx "${SN_ARGS[@]}" --set postgresql.cnpg.backup.enabled=true > "$OUT/single-node-backups.yaml"
uv run --project "$ROOT/backend" python "$ROOT/deploy/release/third_party_images.py" check-chart \
  "$OUT/single-node.yaml" "$OUT/single-node-backups.yaml" "$OUT/ha.yaml" "$OUT/backups.yaml" ||
  airgap_fail "a rendered third-party image is not in deploy/release/third-party.lock.json by digest (above)"
for half in "--set images.registry=zot.local" "--set global.imageRegistry=zot.local" "--set global.image.registry=zot.local"; do
  # shellcheck disable=SC2086
  if helm template supportx "$CHART" --namespace supportx "${SN_ARGS[@]}" $half >/dev/null 2>&1; then
    airgap_fail "a mirror in only one key ($half) must not render"
  fi
done
# A trailing slash would render zot.local//nats in the subcharts (they don't trim it): refused.
# shellcheck disable=SC2086
if helm template supportx "$CHART" --namespace supportx "${SN_ARGS[@]}" --set images.registry=zot.local/ --set global.imageRegistry=zot.local/ --set global.image.registry=zot.local/ >/dev/null 2>&1; then
  airgap_fail "a mirror with a trailing slash must not render"
fi
echo "air-gap: every image from the mirror (single-node and HA, helm test pods included), subchart images by digest, a half-set mirror refused"

# The golden file is what an install creates: without `helm test` pods (those run on demand).
GOLDEN="$CHART/tests/golden/single-node.yaml"
SN_ARGS=""  # by name, as above
for entry in "${PROFILES[@]}"; do [ "${entry%%|*}" = single-node ] && SN_ARGS="${entry#*|}"; done
# shellcheck disable=SC2086 # the flags are meant to be split
# The breached-password list ships in the backend image, never in the release (its size: the
# release-size guard above); the Keycloak pod copies it in.
helm template supportx "$CHART" --namespace supportx --skip-tests $SN_ARGS > "$OUT/single-node.installed.yaml"
if grep -q 'supportx-breached.txt: |' "$OUT/single-node.installed.yaml" ||
  tar -tzf "$PKG" | grep -q 'supportx-breached.txt$'; then
  echo "the breached-password list is back in the chart or its render: it ships in the backend image" >&2
  exit 1
fi
if [ "${UPDATE_GOLDEN:-0}" = "1" ]; then
  mkdir -p "$(dirname "$GOLDEN")"
  cp "$OUT/single-node.installed.yaml" "$GOLDEN"
  echo "golden file updated: $GOLDEN"
elif ! diff -u "$GOLDEN" "$OUT/single-node.installed.yaml"; then
  echo "single-node render differs from $GOLDEN: review, then UPDATE_GOLDEN=1 make chart-lint" >&2
  exit 1
fi

# --- The on-prem monitoring chart (WP-014b): its own namespace, its own golden file and budget ---
MON="$ROOT/deploy/helm/supportx-monitoring"
MON_NS=supportx-monitoring
# helm template can't read the control plane's addresses: every profile states them.
MON_API="--set networkPolicies.kubeApiCidrs={10.0.0.10/32}"
MON_PROFILES=(
  "single-node|-f $MON/values-single-node.yaml $MON_API"
  "ha|-f $MON/values-ha.yaml $MON_API"
  "ci|-f $MON/values-ci.yaml $MON_API"
)
mon_fail() { echo "monitoring: $*" >&2; exit 1; }
for entry in "${MON_PROFILES[@]}"; do
  name="monitoring-${entry%%|*}"
  # shellcheck disable=SC2086 # the flags are meant to be split
  args=(${entry#*|})
  echo "== $name"
  helm lint "$MON" --strict --namespace "$MON_NS" "${args[@]}" --quiet
  helm template supportx-monitoring "$MON" --namespace "$MON_NS" "${args[@]}" > "$OUT/$name.yaml"
  if command -v kubeconform >/dev/null 2>&1; then
    cache=()
    if [ -n "${KUBECONFORM_CACHE:-}" ]; then
      mkdir -p "$KUBECONFORM_CACHE"
      cache=(-cache "$KUBECONFORM_CACHE")
    fi
    kubeconform -strict -summary -kubernetes-version "$K8S_VERSION" ${cache[@]+"${cache[@]}"} \
      -schema-location default "$OUT/$name.yaml"
  fi
done
MON_SN="$OUT/monitoring-single-node.yaml"
# Its own release-size guard (the same Secret limit as above; this chart is small, so a jump
# means data that belongs elsewhere was added).
MON_BUDGET=250000
MON_PKG="$(helm package "$MON" -d "$OUT" | awk '{print $NF}')"
for name in single-node ha ci; do
  size=$(( ($(wc -c <"$MON_PKG") + $(gzip -c "$OUT/monitoring-$name.yaml" | wc -c)) * 4 / 3 ))
  [ "$size" -le "$MON_BUDGET" ] || mon_fail "$name: the Helm release would be about $size bytes (budget $MON_BUDGET)"
done
echo "monitoring: release size about $size bytes (budget $MON_BUDGET)"
# The open-source VictoriaMetrics image, by tag and digest; no ClusterRole; the rules shipped.
grep -q 'image: docker.io/victoriametrics/victoria-metrics:v[0-9.]*@sha256:[0-9a-f]\{64\}$' "$MON_SN" ||
  mon_fail "VictoriaMetrics must be the open-source image pinned by tag and digest"
grep -q 'enterprise' "$MON_SN" && mon_fail "no -enterprise image"
grep -q '^kind: Cluster\(Role\|RoleBinding\)$' "$OUT"/monitoring-*.yaml && mon_fail "no ClusterRole in this chart (namespaced Roles only)"
[ "$(grep -c '^kind: Role$' "$MON_SN")" = 2 ] || mon_fail "a discovery Role in the release namespace and the CloudNativePG namespace"
for rules in "$MON"/files/rules/*.yaml; do
  grep -q "^  $(basename "$rules"): |" "$MON_SN" || mon_fail "$(basename "$rules") missing from the rules ConfigMap"
done
grep -qE '^  name: .*(vmalert|alertmanager)' "$OUT"/monitoring-*.yaml && mon_fail "no vmalert or Alertmanager before A1/A3"
# Refusals: no kube API addresses under helm template, the kubelet job (needs a ClusterRole), a
# missing digest and an -enterprise tag.
MON_BASE=(--namespace "$MON_NS" -f "$MON/values-single-node.yaml")
# shellcheck disable=SC2086 # the flags are meant to be split
helm template m "$MON" "${MON_BASE[@]}" >/dev/null 2>&1 && mon_fail "must refuse without networkPolicies.kubeApiCidrs under helm template"
# shellcheck disable=SC2086
helm template m "$MON" "${MON_BASE[@]}" $MON_API --set scrape.jobs.kubelet.enabled=true >/dev/null 2>&1 &&
  mon_fail "must refuse the kubelet job (no ClusterRole yet)"
# shellcheck disable=SC2086
helm template m "$MON" "${MON_BASE[@]}" $MON_API --set images.victoriaMetrics.digest= >/dev/null 2>&1 &&
  mon_fail "must refuse an image without a digest"
# shellcheck disable=SC2086
helm template m "$MON" "${MON_BASE[@]}" $MON_API --set images.victoriaMetrics.tag=v1.157.0-enterprise >/dev/null 2>&1 &&
  mon_fail "must refuse an -enterprise image"
# Air-gapped (D-038, WP-014c): with the mirror set, nothing is pulled from a public registry.
# shellcheck disable=SC2086
helm template supportx-monitoring "$MON" "${MON_BASE[@]}" $MON_API --set images.registry=zot.local > "$OUT/monitoring-airgap.yaml"
grep -n 'docker\.io\|quay\.io\|ghcr\.io' "$OUT/monitoring-airgap.yaml" && mon_fail "images.registry=zot.local leaves a public registry reference"
grep -q 'image: zot.local/victoriametrics/victoria-metrics:' "$OUT/monitoring-airgap.yaml" || mon_fail "the mirror must replace the registry"
echo "monitoring: OSS image by digest, namespaced Roles only, rules shipped, refusals hold, air-gap clean"
# The Python checks below run in the backend's locked environment (PyYAML); CI's chart job sets
# it up before this script.
command -v uv >/dev/null 2>&1 || { echo "chart-lint: uv is required (the backend's environment)" >&2; exit 1; }
# Every rule has a severity, a summary and a runbook section.
uv run --project "$ROOT/backend" python "$ROOT/deploy/scripts/check-alert-rules.py"
# No secret as a literal env value in any profile's pods (lane A, #764): the monitoring chart's
# discovery Roles, and anyone else who may read pods, see env values in the pod spec.
SECRET_ENV_FILES=()
for entry in "${PROFILES[@]}"; do SECRET_ENV_FILES+=("$OUT/${entry%%|*}.yaml"); done
for entry in "${MON_PROFILES[@]}"; do SECRET_ENV_FILES+=("$OUT/monitoring-${entry%%|*}.yaml"); done
uv run --project "$ROOT/backend" python "$ROOT/deploy/scripts/check-secret-env.py" "${SECRET_ENV_FILES[@]}"
MON_GOLDEN="$MON/tests/golden/single-node.yaml"
MON_SN_ARGS="${MON_PROFILES[0]#*|}"
# shellcheck disable=SC2086 # the flags are meant to be split
helm template supportx-monitoring "$MON" --namespace "$MON_NS" --skip-tests $MON_SN_ARGS > "$OUT/monitoring-single-node.installed.yaml"
if [ "${UPDATE_GOLDEN:-0}" = "1" ]; then
  mkdir -p "$(dirname "$MON_GOLDEN")"
  cp "$OUT/monitoring-single-node.installed.yaml" "$MON_GOLDEN"
  echo "golden file updated: $MON_GOLDEN"
elif ! diff -u "$MON_GOLDEN" "$OUT/monitoring-single-node.installed.yaml"; then
  echo "monitoring single-node render differs from $MON_GOLDEN: review, then UPDATE_GOLDEN=1 make chart-lint" >&2
  exit 1
fi

echo "chart OK (rendered manifests in $OUT)"
