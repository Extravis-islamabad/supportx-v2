#!/usr/bin/env bash
# The egress-blocked install proof (WP-014c S3c acceptance), on a CI runner, in four phases:
#
#   ci-airgap.sh prepare <dir>   online: everything the bundle carries for amd64, staged and checked
#                                against deploy/release/third-party.lock.json, plus our three images
#                                built here (CI stands in for the signed release images)
#   ci-airgap.sh block           outbound traffic of root (k3s, containerd) and of every pod is
#                                dropped, except loopback and the cluster's own ranges; set BEFORE
#                                k3s starts. The runner's agent (its own user) keeps its link.
#   ci-airgap.sh install <dir>   k3s from the tarball, every image imported into containerd, the
#                                prerequisite charts in their order, then the single-node chart
#   ci-airgap.sh prove <dir>     one pod per third-party image starts from its pinned index digest
#                                (imagePullPolicy Never), helm test passes, and a pod's
#                                `curl https://example.com` fails
#
# Lane B's installer (`init`/`up`) replaces the install phase once it exists; until then these are
# the same steps by hand. Heavy: dispatch, nightly or full-ci only (cluster.yml), never the queue.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
LOCK="$ROOT/deploy/release/third-party.lock.json"
ARCH=amd64
NS=supportx
POD_CIDR=10.42.0.0/16
SERVICE_CIDR=10.43.0.0/16
TAG="${IMAGE_TAG:-airgap}"
python() { uv run --project "$ROOT/backend" python "$@"; }

prepare() {
  local dir="$1"
  mkdir -p "$dir/charts/prereqs" "$dir/k3s" "$dir/images"
  python "$ROOT/deploy/release/third_party_layout.py" stage "$dir" "$ARCH"
  jq -r '.prereqs[] | "\(.name) \(.repository) \(.version)"' "$LOCK" |
    while read -r name repo version; do
      helm pull "$name" --repo "$repo" --version "$version" --destination "$dir/charts/prereqs"
    done
  python "$ROOT/deploy/release/third_party_images.py" check-prereqs "$dir/charts/prereqs"
  python "$ROOT/deploy/release/third_party_images.py" prereqs-index > "$dir/charts/prereqs/index.json"
  local version url
  version=$(jq -r '.k3s.version' "$LOCK")
  url="https://github.com/k3s-io/k3s/releases/download/${version/+/%2B}"
  for file in $(jq -r --arg a "$ARCH" '.k3s.arch[$a] | .binary.name, .airgap.name' "$LOCK"); do
    curl -fsSL --retry 3 -o "$dir/k3s/$file" "$url/$file"
  done
  curl -fsSL --retry 3 -o "$dir/k3s/install.sh" "$(jq -r '.k3s.install_sh.url' "$LOCK")"
  python "$ROOT/deploy/release/third_party_images.py" verify-k3s "$dir/k3s" "$ARCH"
  (cd "$ROOT" && make chart-deps >/dev/null && make images IMAGE_TAG="$TAG") # a make argument: the Makefile's IMAGE_TAG := dev beats the environment
  docker save "supportx-backend:$TAG" "supportx-worker:$TAG" "supportx-web:$TAG" > "$dir/images/ours.tar"
  helm package "$ROOT/deploy/helm/supportx" --destination "$dir/charts" >/dev/null
  tar -C "$dir/images/third-party/oci" -cf "$dir/images/third-party.tar" .
  du -sh "$dir/images/third-party" "$dir/k3s" "$dir/charts" "$dir/images/ours.tar"
  # The Temporal namespace Job bounds each CLI call with `timeout` (the CLI has none; one call hung
  # for the whole deadline, runs 48492290897 and 48496899900). Without it the Job falls back to
  # unbounded calls, so the image we bundle must have it (lane B, #869).
  local tools
  tools="$(jq -r '.. | objects | select(has("ref")?) | select(.ref | test("/temporalio/admin-tools:"))
    | "\(.ref | sub(":[^:/]+$"; ""))@\(.digest)"' "$LOCK" | head -n 1)"
  [ -n "$tools" ] || { echo "prepare: no admin-tools image in the lock" >&2; exit 1; }
  docker run --rm --platform "linux/$ARCH" --entrypoint /bin/sh "$tools" -c 'command -v timeout' ||
    { echo "prepare: $tools has no timeout command (the Temporal namespace Job needs it)" >&2; exit 1; }
  # The virus databases a customer would bring (item 80: never in the bundle, so beside it):
  # fetched now, while online, with the documented script (the official image's freshclam), and
  # loaded after the offline install with `supportx-install signatures`, the customer's real path.
  local sigs="$dir.clamav-db"
  mkdir -p "$sigs"
  bash "$ROOT/deploy/scripts/clamav-signatures.sh" fetch "$sigs"  # the documented customer step
  ls -l "$sigs"
}

block() {
  # Root's own traffic (k3s pulling images, containerd) and every pod's (FORWARD) may reach only
  # loopback and the cluster's ranges. Everything else is dropped, so a missing image or a chart
  # reaching for the internet fails instead of quietly downloading.
  for chain in OUTPUT FORWARD; do
    sudo iptables -N SX-AIRGAP-"$chain" 2>/dev/null || sudo iptables -F SX-AIRGAP-"$chain"
    sudo iptables -A SX-AIRGAP-"$chain" -o lo -j RETURN
    sudo iptables -A SX-AIRGAP-"$chain" -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN
    sudo iptables -A SX-AIRGAP-"$chain" -d "$POD_CIDR" -j RETURN
    sudo iptables -A SX-AIRGAP-"$chain" -d "$SERVICE_CIDR" -j RETURN
    sudo iptables -A SX-AIRGAP-"$chain" -d 127.0.0.0/8 -j RETURN
    sudo iptables -A SX-AIRGAP-"$chain" -j DROP
  done
  sudo iptables -I OUTPUT 1 -m owner --uid-owner 0 -j SX-AIRGAP-OUTPUT
  sudo iptables -I FORWARD 1 -j SX-AIRGAP-FORWARD
  # A pod's own traffic, before any filter chain: k3s inserts its own ACCEPT rules at the top of
  # FORWARD once it starts, above ours, so a pod reached example.com (airgap run 48442165547).
  # The raw table sees every packet first and k3s writes nothing there: from the pod network,
  # only private addresses and loopback are allowed. That also lets a pod reach anything on the
  # private network the node sits on: fine for this proof (it is about the internet), never a
  # firewall. CI-ONLY (the coordinator): these rules are this proof's harness, never advice for
  # a customer's network; deployment.md says how a site blocks egress.
  sudo iptables -t raw -N SX-AIRGAP-PODS 2>/dev/null || sudo iptables -t raw -F SX-AIRGAP-PODS
  # Private ranges, not just the node's address: kubelet probes and API calls come from the
  # node's real address (not always `hostname -I`'s first), and with no conntrack in raw the
  # pods' replies to them must pass (run 48452632938: startup probes timed out). The proof is
  # about the internet, so every private range stays open and every public one is dropped.
  for allowed in 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 127.0.0.0/8; do
    sudo iptables -t raw -A SX-AIRGAP-PODS -d "$allowed" -j RETURN
  done
  sudo iptables -t raw -A SX-AIRGAP-PODS -j DROP
  sudo iptables -t raw -I PREROUTING 1 -s "$POD_CIDR" -j SX-AIRGAP-PODS
  # Proof the block holds for root before anything is installed.
  if sudo curl -fsS --max-time 10 -o /dev/null https://example.com; then
    echo "air-gap: root still reaches the internet" >&2
    exit 1
  fi
  echo "egress blocked for root and pods"
}

install_all() {
  local dir="$1" binary airgap
  binary=$(jq -r --arg a "$ARCH" '.k3s.arch[$a].binary.name' "$LOCK")
  airgap=$(jq -r --arg a "$ARCH" '.k3s.arch[$a].airgap.name' "$LOCK")
  sudo install -m 0755 "$dir/k3s/$binary" /usr/local/bin/k3s
  sudo mkdir -p /var/lib/rancher/k3s/agent/images
  sudo cp "$dir/k3s/$airgap" /var/lib/rancher/k3s/agent/images/
  sudo INSTALL_K3S_SKIP_DOWNLOAD=true INSTALL_K3S_EXEC="--write-kubeconfig-mode=644" \
    sh "$dir/k3s/install.sh"
  export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
  for _ in $(seq 60); do kubectl get nodes 2>/dev/null | grep -q ' Ready' && break; sleep 5; done
  # Lane B's contract: the partial index (this arch's image only) imports with --platform.
  sudo k3s ctr -n k8s.io images import --platform "linux/$ARCH" "$dir/images/third-party.tar"
  sudo k3s ctr -n k8s.io images import "$dir/images/ours.tar"
  local count i entry
  count=$(jq length "$dir/charts/prereqs/index.json")
  for ((i = 0; i < count; i++)); do
    entry=$(jq -c ".[$i]" "$dir/charts/prereqs/index.json")
    local -a sets=()
    while read -r kv; do sets+=(--set-json "$kv"); done < <(jq -r '.values | to_entries[] | "\(.key)=\(.value | tojson)"' <<<"$entry")
    helm upgrade --install "$(jq -r .release <<<"$entry")" "$dir/charts/prereqs/$(jq -r .chart <<<"$entry")" \
      --namespace "$(jq -r .namespace <<<"$entry")" --create-namespace --wait --timeout 10m "${sets[@]}"
    for deploy in $(jq -r '.wait[]' <<<"$entry"); do
      kubectl -n "$(jq -r .namespace <<<"$entry")" rollout status "deploy/$deploy" --timeout=5m
    done
  done
  bash "$ROOT/deploy/scripts/secrets.sh" "$NS"
  kubectl -n "$NS" get secret supportx-tls >/dev/null 2>&1 || {
    openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=supportx.localhost" \
      -keyout /tmp/tls.key -out /tmp/tls.crt >/dev/null 2>&1
    kubectl -n "$NS" create secret tls supportx-tls --cert /tmp/tls.crt --key /tmp/tls.key
  }
  local -a release=(
    "$dir"/charts/supportx-*.tgz -n "$NS"
    -f "$ROOT/deploy/helm/supportx/values-single-node.yaml"
    --set publicUrl=https://supportx.localhost --set 'routing.hostnames={supportx.localhost}'
    --set routing.gateway.tlsSecret=supportx-tls
    --set images.backend.repository=docker.io/library/supportx-backend --set "images.backend.tag=$TAG"
    --set images.worker.repository=docker.io/library/supportx-worker --set "images.worker.tag=$TAG"
    --set images.web.repository=docker.io/library/supportx-web --set "images.web.tag=$TAG"
    --set images.backend.pullPolicy=Never --set images.worker.pullPolicy=Never
    --set images.web.pullPolicy=Never
  )
  # As an operator would (deployment.md): install with no ClamAV pod (replicas 0) and --wait, so
  # the post-install hooks run once their database and Keycloak are up (without --wait they ran
  # at once and the sign-in addresses hook found no database, run 48463691779); then start its
  # pod with kubectl, never a second helm upgrade: every upgrade restarts the API (its pods wait
  # for that revision's migrate Job), more than this node holds next to ClamAV (runs
  # 48469649053, 48476310759). ClamAV then waits for its signatures, never Ready before them.
  # The Temporal namespace Job's own words, kept as it runs: its pod is deleted at its deadline,
  # taking its log (runs 48492290897, 48534997714 failed there and left nothing to read).
  # The Temporal server's own state too (#898's run 48785776936: the Job waited its whole
  # deadline and nothing said why the server never answered): its pod's phase, readiness,
  # restarts and last exit, and its warnings and errors only, redacted (public logs).
  # A Temporal start its startup probe gave up on (PLAT-flake-2) is restarted: the stuck
  # container's own log is then kept once, its warnings and errors only, through
  # ci-log-lines.sh (the coordinator's #997 review), so the start that never served can be
  # read, not only that it was replaced.
  # PLAT-flake-2 diagnostics (the coordinator, 2026-12-16): once the namespace Job has waited
  # 2 min, find WHICH layer cuts it off from a serving Temporal (the gRPC probe proved the
  # server serves). Once, IPs, names and outcomes only, through ci-log-lines.sh (public logs):
  #   the frontend Service's endpoints and the temporal pod's IP; from a throwaway pod labelled
  #   like the Job and from an unlabelled one, the Service name resolved (DNS), a health call by
  #   name (DNS + Service + policy) and by the pod's IP (policy only); and the NetworkPolicies,
  #   names, types and pod selectors only, with both pods' component labels.
  diagnose_temporal_path() {
    local image pod_ip endpoints
    image=$(kubectl -n "$NS" get pods -l app.kubernetes.io/component=temporal-namespace \
      -o jsonpath='{.items[0].spec.containers[0].image}' 2>/dev/null || true)
    pod_ip=$(kubectl -n "$NS" get pods -l app.kubernetes.io/component=temporal \
      -o jsonpath='{.items[0].status.podIP}' 2>/dev/null || true)
    endpoints=$(kubectl -n "$NS" get endpoints supportx-temporal-frontend \
      -o jsonpath='{.subsets[*].addresses[*].ip}' 2>/dev/null || true)
    echo "temporal path: pod ip=${pod_ip:-none} service endpoints=${endpoints:-none}"
    # Round 2 (the first red showed: DNS ok, the pod IP reachable, the Service name not): the
    # Service's address and ports, and whether kube-proxy programmed its NAT rules on the node.
    local cluster_ip
    cluster_ip=$(kubectl -n "$NS" get service supportx-temporal-frontend \
      -o jsonpath='{.spec.clusterIP}' 2>/dev/null || true)
    echo "temporal path: service cluster ip=${cluster_ip:-none}" \
      "port=$(kubectl -n "$NS" get service supportx-temporal-frontend -o jsonpath='{.spec.ports[*].port}/{.spec.ports[*].targetPort}' 2>/dev/null || true)" \
      "endpoint ports=$(kubectl -n "$NS" get endpoints supportx-temporal-frontend -o jsonpath='{.subsets[*].ports[*].port}' 2>/dev/null || true)" \
      "endpointslice ready=$(kubectl -n "$NS" get endpointslices -l kubernetes.io/service-name=supportx-temporal-frontend -o jsonpath='{.items[*].endpoints[*].conditions.ready}' 2>/dev/null || true)" \
      "container ports=$(kubectl -n "$NS" get pods -l app.kubernetes.io/component=temporal -o jsonpath='{range .items[0].spec.containers[*].ports[*]}{.name}:{.containerPort} {end}' 2>/dev/null || true)"
    if [ -n "$cluster_ip" ]; then
      echo "temporal path: iptables nat rules for the cluster ip=$(sudo iptables-save -t nat 2>/dev/null | grep -c -- "$cluster_ip" || true)" \
        "nft rules=$(sudo nft list ruleset 2>/dev/null | grep -c -- "$cluster_ip" || true)" \
        "kube-proxy mode=$(sudo grep -ho 'proxy-mode[= ][a-z]*' /etc/rancher/k3s/config.yaml 2>/dev/null || echo default)"
    fi
    # Round 3: what CoreDNS forwards non-cluster names to, and its errors (no names of people).
    echo "temporal path: coredns forward=$(kubectl -n kube-system get configmap coredns -o jsonpath='{.data.Corefile}' 2>/dev/null | grep -oE 'forward [^{]*' | head -1)"
    echo "temporal path: coredns errors (last 10):"
    kubectl -n kube-system logs -l k8s-app=kube-dns --tail=200 2>/dev/null \
      | grep -iE 'error|timeout|i/o|refused' | tail -10 | cut -c1-200 || true
    echo "temporal path: k3s proxy and sync lines (last 25):"
    sudo journalctl -u k3s --no-pager -o cat 2>/dev/null \
      | grep -iE 'proxier|iptables-restore|nftables|syncProxyRules|Failed to sync|network policy|netpol' \
      | tail -25 | cut -c1-240 || true
    kubectl -n "$NS" get networkpolicy -o jsonpath='{range .items[*]}policy {.metadata.name} types={.spec.policyTypes} selector={.spec.podSelector}{"\n"}{end}' \
      2>/dev/null || true
    kubectl -n "$NS" get pods -l 'app.kubernetes.io/component in (temporal,temporal-namespace)' \
      -o jsonpath='{range .items[*]}pod {.metadata.name} component={.metadata.labels.app\.kubernetes\.io/component}{"\n"}{end}' \
      2>/dev/null || true
    [ -n "$image" ] || { echo "temporal path: no namespace Job pod to copy"; return 0; }
    local probe='t=""; command -v timeout >/dev/null 2>&1 && t="timeout 15"
      if getent hosts supportx-temporal-frontend >/dev/null 2>&1 || nslookup supportx-temporal-frontend >/dev/null 2>&1; then echo "dns ok"; else echo "dns FAILED"; fi
      if $t temporal operator cluster health --address supportx-temporal-frontend:7233 >/dev/null 2>&1; then echo "by name ok"; else echo "by name FAILED"; fi
      if [ -n "$POD_IP" ] && $t temporal operator cluster health --address "$POD_IP:7233" >/dev/null 2>&1; then echo "by pod ip ok"; else echo "by pod ip FAILED"; fi
      if [ -n "$CLUSTER_IP" ] && $t temporal operator cluster health --address "$CLUSTER_IP:7233" >/dev/null 2>&1; then echo "by cluster ip ok"; else echo "by cluster ip FAILED"; fi
      fqdn="supportx-temporal-frontend.$NS_NAME.svc.cluster.local."
      if $t temporal operator cluster health --address "$fqdn:7233" >/dev/null 2>&1; then echo "by fqdn ok"; else echo "by fqdn FAILED"; fi
      grep -E "^(search|options)" /etc/resolv.conf | sed "s/^/resolv: /"
      start=$(date +%s); nslookup -type=TXT "_grpc_config.supportx-temporal-frontend" >/dev/null 2>&1; echo "txt lookup took $(( $(date +%s) - start ))s"
      start=$(date +%s); getent ahosts "supportx-temporal-frontend.invalid-search-probe" >/dev/null 2>&1; echo "unknown name lookup took $(( $(date +%s) - start ))s"'
    local which labels
    for which in job-labelled unlabelled; do
      labels="app.kubernetes.io/name=temporal-path-check"
      [ "$which" = job-labelled ] && labels="app.kubernetes.io/instance=supportx,app.kubernetes.io/component=temporal-namespace"
      echo "temporal path from a $which pod:"
      # Non-root like the Job's own pod, so a restricted pod-security namespace admits it.
      local overrides
      overrides=$(printf '{"spec":{"securityContext":{"runAsNonRoot":true,"runAsUser":1000,"runAsGroup":1000,"seccompProfile":{"type":"RuntimeDefault"}},"containers":[{"name":"temporal-path-%s","securityContext":{"allowPrivilegeEscalation":false,"capabilities":{"drop":["ALL"]}}}]}}' "$which")
      kubectl -n "$NS" run "temporal-path-$which" --rm -i --restart=Never --quiet \
        --image="$image" --image-pull-policy=IfNotPresent --labels="$labels" \
        --override-type=strategic --overrides="$overrides" --env="POD_IP=$pod_ip" --env="CLUSTER_IP=$cluster_ip" --env="NS_NAME=$NS" --command -- sh -c "$probe" 2>&1 |
        sed "s/^/  $which: /" || true
    done
  }
  ( shown_previous=""; diagnosed=""; waited=0
    while sleep 30; do
      waited=$((waited + 30))
      if [ -z "$diagnosed" ] && [ "$waited" -ge 120 ] && kubectl -n "$NS" get pods \
        -l app.kubernetes.io/component=temporal-namespace -o jsonpath='{.items[0].status.phase}' \
        2>/dev/null | grep -q Running; then
        diagnosed=1
        diagnose_temporal_path 2>&1 | "$ROOT/deploy/scripts/ci-log-lines.sh" --redact || true
      fi
      restarted=$(kubectl -n "$NS" get pods -l app.kubernetes.io/component=temporal \
        -o jsonpath='{.items[0].status.containerStatuses[0].restartCount}' 2>/dev/null || true)
      if [ -z "$shown_previous" ] && [ "${restarted:-0}" -gt 0 ] 2>/dev/null; then
        shown_previous=1
        echo "temporal server restarted ($restarted): the stuck start's warnings and errors"
        kubectl -n "$NS" logs -l app.kubernetes.io/component=temporal --previous --tail=500 \
          --prefix 2>/dev/null | "$ROOT/deploy/scripts/ci-log-lines.sh" || true
      fi
      kubectl -n "$NS" logs -l app.kubernetes.io/component=temporal-namespace --tail=2 \
        --prefix 2>/dev/null | "$ROOT/deploy/scripts/ci-log-lines.sh" --redact || true
      kubectl -n "$NS" get pods -l app.kubernetes.io/component=temporal -o jsonpath='{range .items[*]}temporal server {.metadata.name}: {.status.phase} ready={.status.containerStatuses[0].ready} restarts={.status.containerStatuses[0].restartCount} last={.status.containerStatuses[0].lastState.terminated.reason} waiting={.status.containerStatuses[0].state.waiting.reason}{"\n"}{end}' \
        2>/dev/null | "$ROOT/deploy/scripts/ci-log-lines.sh" --redact || true
      kubectl -n "$NS" logs -l app.kubernetes.io/component=temporal --tail=200 --prefix \
        2>/dev/null | "$ROOT/deploy/scripts/ci-log-lines.sh" | tail -n 3 || true
    done ) &
  local watch=$!
  local rc=0
  helm upgrade --install supportx "${release[@]}" --set clamav.replicas=0 --wait --timeout 20m || rc=$?
  kill "$watch" 2>/dev/null || true
  [ "$rc" -eq 0 ] || exit "$rc"
  kubectl -n "$NS" scale statefulset/supportx-clamav --replicas=1
  # Not `--wait`: ClamAV has no signatures yet and waits for them (not Ready, by design), as
  # on a customer's first offline install. Every other workload must be ready.
  local workload
  # Each one waited for, and any that fails is named in words with a non-zero exit (the
  # coordinator: without --wait the install itself must wait; lane B's `up` does the same).
  for workload in $(kubectl -n "$NS" get deploy,statefulset -o name | grep -v clamav); do
    kubectl -n "$NS" rollout status "$workload" --timeout=15m || {
      echo "install: $workload did not become ready (see kubectl -n $NS describe $workload)" >&2
      exit 1
    }
  done
  echo "install: every workload is ready except ClamAV, which waits for its signatures"
  # ClamAV is up and waiting: its freshclam container runs, clamd is not Ready.
  local pod="" running="" ready
  # Scaled up seconds ago (run 48502697896 checked one second after, before the pod existed):
  # wait up to ten minutes for its freshclam container to run, which the installer also needs.
  for _ in $(seq 1 120); do
    pod=$(kubectl -n "$NS" get pods -l app.kubernetes.io/component=clamav -o name | head -n 1)
    [ -n "$pod" ] && running=$(kubectl -n "$NS" get "$pod" -o jsonpath='{.status.containerStatuses[?(@.name=="freshclam")].state.running.startedAt}')
    [ -n "$running" ] && break
    sleep 5
  done
  ready=$(kubectl -n "$NS" get "$pod" -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}')
  echo "ClamAV before its signatures: freshclam running since ${running:-never}, Ready=$ready"
  [ -n "$running" ] && [ "$ready" != "True" ] || {
    echo "air-gap: ClamAV should be running and waiting for signatures" >&2
    exit 1
  }
  # The customer's step: load the databases (offline), then clamd starts on them and is Ready.
  python "$ROOT/deploy/installer/supportx_install.py" signatures --dir "$dir.clamav-db" \
    --namespace "$NS"
  kubectl -n "$NS" rollout status statefulset/supportx-clamav --timeout=20m
  echo "install: ClamAV is Ready on the loaded signatures"
}

prove() {
  local dir="$1" failed=0 ref digest name
  export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
  kubectl create namespace airgap-proof --dry-run=client -o yaml | kubectl apply -f -
  # Each third-party image starts from the digest the chart pins, with pulling forbidden: a
  # missing or unresolvable image is ErrImageNeverPull, never a download.
  while read -r ref digest; do
    name="img-$(sha256sum <<<"$ref" | cut -c1-10)"
    kubectl -n airgap-proof run "$name" --image="${ref%:*}@$digest" --image-pull-policy=Never \
      --restart=Never --command -- /bin/sh -c true >/dev/null 2>&1 ||
      kubectl -n airgap-proof run "$name" --image="${ref%:*}@$digest" --image-pull-policy=Never \
        --restart=Never >/dev/null
  done < <(jq -r '.[] | "\(.ref) \(.digest)"' "$dir/images/third-party/index.json")
  sleep 20
  while read -r name reason; do
    case "$reason" in
      ErrImageNeverPull | ImagePullBackOff | ErrImagePull | InvalidImageName)
        echo "air-gap: $name could not start from its bundled image ($reason)" >&2
        failed=1
        ;;
    esac
  done < <(kubectl -n airgap-proof get pods -o jsonpath='{range .items[*]}{.metadata.name}{" "}{.status.containerStatuses[0].state.waiting.reason}{"\n"}{end}')
  helm test supportx -n "$NS" --logs --filter '!name=supportx-valkey-test-auth-existing' || failed=1
  # Fail closed (lane B): the block's three rules must be in place before anything is proved,
  # so a skipped or lost rule can never pass for "no egress".
  local rule
  for rule in "-t raw -C PREROUTING -s $POD_CIDR -j SX-AIRGAP-PODS" \
    "-C FORWARD -j SX-AIRGAP-FORWARD" \
    "-C OUTPUT -m owner --uid-owner 0 -j SX-AIRGAP-OUTPUT"; do
    # shellcheck disable=SC2086 # the rule is split into iptables' own words on purpose
    if ! sudo iptables $rule 2>/dev/null; then
      echo "air-gap: the block rule is missing: iptables $rule" >&2
      failed=1
    fi
  done
  # Scope (lane B): the proof covers root's traffic and every pod's, to the internet: private
  # addresses stay open (see block()), so it does not show pods are kept off the site's own LAN.
  # OUTPUT drops only uid 0 on
  # purpose: the runner's own user (and the host's DNS resolver it depends on) must keep the
  # job's link to GitHub. So a host-network process running as non-root is not covered; SupportX
  # runs none, and k3s's own components run as root.
  # From a pod, and from a host-network pod (the node's address, covered by OUTPUT as root):
  # each must reach the cluster's API service (it has a network at all) and must not reach an
  # internet address, by IP so a missing DNS answer cannot pass for a block.
  local nats probe how
  nats=docker.io/library/nats@"$(jq -r '.[] | select(.ref | contains("nats:")) | .digest' "$dir/images/third-party/index.json")"
  # The probe says its verdict in words, and only "BLOCKED" passes: never kubectl's exit code
  # alone, which a kubectl that dropped the container's code would turn into a silent pass.
  # First that the probe has a network at all (else "blocked" proves nothing), then the internet.
  # A pod checks the cluster's API Service; on the host's network the honest check is the node's
  # own API server, and the probe runs as root, the user the host's block holds (the runner's own
  # agent must keep its connection; run 48549144040's host probe checked the Service VIP instead).
  local probe_pod='if ! nc -z -w 5 10.43.0.1 443; then echo NO-NETWORK; elif nc -z -w 5 1.1.1.1 443; then echo REACHED; else echo BLOCKED; fi'
  # Root, checked in its own words (lane B): run as anyone else, the root-only block would not
  # apply and the verdict would mean nothing, so a policy that changed the user must fail it.
  local probe_host='if [ "$(id -u)" != 0 ]; then echo NOT-ROOT; elif ! nc -z -w 5 127.0.0.1 6443; then echo NO-NETWORK; elif nc -z -w 5 1.1.1.1 443; then echo REACHED; else echo BLOCKED; fi'
  for how in pod host; do
    local overrides='{}' probe="$probe_pod"
    if [ "$how" = host ]; then
      overrides='{"spec":{"hostNetwork":true,"securityContext":{"runAsUser":0,"runAsNonRoot":false}}}'
      probe="$probe_host"
    fi
    local said
    said=$(kubectl -n airgap-proof run "egress-$how" --image="$nats" --image-pull-policy=Never \
      --restart=Never --rm -i --overrides="$overrides" --command -- sh -c "$probe" 2>&1 || true)
    # A whole line, never a substring (lane B): the probe's own text contains BLOCKED, so an
    # error that echoed the command must not pass. Its last verdict line decides.
    local verdict
    verdict=$(printf '%s\n' "$said" | grep -xE 'BLOCKED|REACHED|NO-NETWORK|NOT-ROOT' | tail -n 1 || true)
    case $verdict in
      BLOCKED) echo "egress from a $how: refused, as it must be" ;;
      NO-NETWORK) echo "air-gap: the $how probe has no network, so it proves nothing: $said" >&2; failed=1 ;;
      REACHED) echo "air-gap: a $how reached the internet (1.1.1.1:443)" >&2; failed=1 ;;
      NOT-ROOT) echo "air-gap: the $how probe did not run as root, so the host block was not tested" >&2; failed=1 ;;
      *) echo "air-gap: the $how probe did not run: $said" >&2; failed=1 ;;
    esac
  done
  return "$failed"
}

case "${1:-}" in
  prepare) prepare "${2:?dir}" ;;
  block) block ;;
  install) install_all "${2:?dir}" ;;
  prove) prove "${2:?dir}" ;;
  *)
    echo "usage: $0 prepare|block|install|prove <dir>" >&2
    exit 2
    ;;
esac
