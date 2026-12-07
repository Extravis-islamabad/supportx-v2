# Shared by the HA cluster tests (node-loss.sh, valkey-node-loss.sh, combined-node-loss.sh);
# sourced, never run. Each test sets NAMESPACE, PUBLIC_URL, ROOT, PG_CLUSTER, COOKIES (the
# session's Cookie header, mode 600) and BODY (the last API answer) first. Prints no secret: the Valkey password stays inside the pods
# (REDISCLI_AUTH from the container's own environment, as in ha-smoke.sh).
# shellcheck shell=bash

VALKEY_PODS="supportx-valkey-0 supportx-valkey-1 supportx-valkey-2"
SETTLE_REASON="$(mktemp)"  # why the last sentinel_settled said no

sign_in() {  # sign_in <user>: a session through the BFF (ha_login.py), its cookies in $COOKIES
  local realm="$ROOT/deploy/helm/supportx/files/keycloak/dev/supportx-realm.json"
  HA_LOGIN_PASSWORD="$(jq -r --arg u "$1" '.users[] | select(.username == $u) | .credentials[0].value' "$realm")" \
    uv run --project "$ROOT/backend" python "$ROOT/deploy/k3d/ha_login.py" "$PUBLIC_URL" "$1" "$COOKIES"
}
# The last request's timings (curl's own): name lookup, connect, first byte, total, and the limit
# it had.
PHASES="$(mktemp)"
# Each request's limit in seconds. 10 by default; a failover write gets more through
# with_api_timeout: a pooled server connection to the lost primary stalls about 10.1 s before
# PgBouncer's tcp_user_timeout (10 s) drops it, and then the request still answers 200 (nightly
# 47020531675 gave up at exactly 10 s on such writes).
API_TIMEOUT=10
with_api_timeout() {  # with_api_timeout <seconds> <command...>: the command's requests get that limit
  local API_TIMEOUT="$1"  # dynamic scope: api() below sees it while the command runs
  shift
  "$@"
}
api() {  # api METHOD PATH [curl args...]: prints the status; the body goes to $BODY
  local method="$1" path="$2" out
  shift 2
  out="$(curl -s -m "$API_TIMEOUT" -X "$method" -o "$BODY" \
    -w '%{http_code} %{time_namelookup} %{time_connect} %{time_starttransfer} %{time_total}' \
    -H "Cookie: $(cat "$COOKIES")" -H 'X-SupportX-Client: console' "$@" \
    "$PUBLIC_URL/api/v1$path" || true)"  # -w writes even when curl gives up (status 000)
  echo "${out#* } $API_TIMEOUT" > "$PHASES"
  echo "${out%% *}"
}
last_request() {  # how long the last request took and its limit (after a write that succeeded)
  awk 'NF == 5 { printf "the last request took %.1fs (limit %ss)", $4, $5 }' "$PHASES" 2>/dev/null
}
WRITE_TRACE="$(mktemp)"  # each failed write attempt: when, which step, its status and code
write_failed() {  # write_failed <step> <status>: one trace line (never a body's data)
  local code phases
  code="$(jq -r '.code // empty' "$BODY" 2>/dev/null | head -c 60)"
  # Where the time went (curl gives up at the request's limit and reports 000): a slow name
  # lookup or connect is the network's; a connect in time and no first byte is the API taking
  # that long.
  phases="$(awk 'NF == 5 {
    # curl reports 0 for a phase it never finished, so a 0 before a long total says which.
    w = "nothing"
    if ($1 >= 2) w = "the name lookup"
    else if ($2 == 0 && $4 >= $5 - 1) w = "the name lookup or the connect, never done"
    else if ($2 - $1 >= 2) w = "the connect"
    else if ($3 == 0 && $4 >= $5 - 1) w = "the API, no answer"
    else if ($3 - $2 >= 2) w = "the API"
    printf "waited on %s: lookup %.1fs, connect %.1fs, first byte %.1fs, total %.1fs of %ss", w, $1, $2, $3, $4, $5
  }' "$PHASES" 2>/dev/null)"
  echo "t+${SECONDS}s $1 -> $2${code:+ ($code)}${phases:+ [$phases]}" >> "$WRITE_TRACE"
  return 1
}
show_write_trace() {  # the attempts' story, each change once (a slow or failed write says why)
  [ -s "$WRITE_TRACE" ] || return 0
  echo "write attempts (step -> status, changes only):"
  # The same step, status and wait once (the timings themselves vary every attempt).
  awk '{key=$0; sub(/^[^ ]+ /, "", key); sub(/: lookup .*$/, "", key)} key!=last {print "  "$0; last=key}' \
    "$WRITE_TRACE" | tail -n 30
  : > "$WRITE_TRACE"
}
save_locale() {  # save_locale <"ar" | null>: 0 once the API stored it
  local value="$1" status me_id csrf version
  status="$(api GET /auth/me)"
  [ "$status" = 200 ] || write_failed "GET /auth/me" "$status" || return 1
  me_id="$(jq -r .user.id "$BODY")"
  csrf="$(jq -r .csrf_token "$BODY")"
  status="$(api GET "/users/$me_id")"
  [ "$status" = 200 ] || write_failed "GET /users/<me>" "$status" || return 1
  version="$(jq -r .version "$BODY")"
  status="$(api PATCH "/users/$me_id" -H 'Content-Type: application/json' \
    -H "If-Match: \"$version\"" -H "X-CSRF-Token: $csrf" -d "{\"ui_locale\": $value}")"
  [ "$status" = 200 ] || write_failed "PATCH /users/<me>" "$status" || return 1
  [ "$(jq -c .ui_locale "$BODY")" = "$value" ] || write_failed "PATCH /users/<me>" "200, not stored"
}
until_ok() {  # until_ok <seconds> <command...>: retry every 3 s; the seconds it took
  local limit="$1" started=$SECONDS
  shift
  while ! "$@" 2>/dev/null; do
    [ $((SECONDS - started)) -ge "$limit" ] && return 1
    sleep 3
  done
  echo $((SECONDS - started))
}
node_of() { kubectl -n "$NAMESPACE" get pod "$1" -o jsonpath='{.spec.nodeName}'; }

# After a stopped node is back: the ingress copy on it is Ready again, and the session writes
# within 30 s. A node that just rejoined can drop a request or two before its kube-proxy rules
# and its Traefik copy are in sync (Cluster run 43232617611: the first write after the return
# got no answer while that node's Traefik was still 0/1). Where the drop happens: k3d's front
# load balancer (nginx in the serverlb container) sends to every node, health-checked or not;
# inside the cluster ServiceLB forwards each node's port to the Traefik Service and kube-proxy
# only picks ready copies. A real install's external load balancer must health-check each
# node's ingress port (docs/deployment.md, "Front load balancer"); the test allows the same
# settling window, bounded at 30 s, and prints what it took.
write_after_return() {  # write_after_return: 0 when the session writes again
  kubectl -n kube-system wait --for=condition=Ready pod -l app.kubernetes.io/name=traefik \
    --timeout=120s >/dev/null || return 1
  local took
  took="$(until_ok 30 save_locale null)" || return 1
  echo "the session wrote again ${took} s after the node's ingress was ready"
}

# valkey-cli inside a pod's container (valkey: port 6379, sentinel: 26379), bounded in time.
vcli() {  # vcli <pod> <valkey|sentinel> <args...>
  local pod="$1" container="$2" port=6379
  shift 2
  [ "$container" = sentinel ] && port=26379
  # The chart's own vcli (its common.sh): the password from the pod's environment, never on a
  # command line, and the internal CA when Valkey TLS is on (audit row 5), so these checks work
  # with TLS on or off.
  # shellcheck disable=SC2016 # expanded inside the container: the password never leaves it
  kubectl -n "$NAMESPACE" exec --request-timeout=10s "$pod" -c "$container" -- sh -c \
    '. /scripts/common.sh; vcli -p "$0" "$@"' "$port" "$@" \
    2>/dev/null | tr -d '\r'
}
# SENTINEL master / replicas print flat "key" / "value" lines; one field of the master, or one
# line per replica: "<ip> <flags>".
sentinel_field() {  # sentinel_field <pod> <field>
  vcli "$1" sentinel SENTINEL master supportx | awk -v k="$2" 'prev == k { print; exit } { prev = $0 }'
}
sentinel_replicas() {  # sentinel_replicas <pod>
  vcli "$1" sentinel SENTINEL replicas supportx | awk '
    function emit() { if (ip != "") print ip " " flags }
    prev == "name" { emit(); ip = ""; flags = "" }
    prev == "ip" { ip = $0 }
    prev == "flags" { flags = $0 }
    { prev = $0 }
    END { emit() }'
}
master_of() {  # master_of <pod>: the master's pod name, as that pod's sentinel names it
  vcli "$1" sentinel SENTINEL get-master-addr-by-name supportx | head -n 1 | cut -d. -f1
}
role_of() { vcli "$1" valkey info replication | sed -n 's/^role://p'; }

# Settled: every listed sentinel knows the other two sentinels, names the same master, healthy,
# and lists exactly two replicas, none down or disconnected. Before a node is stopped, Sentinel then
# has a quorum and a replica good enough to promote. Why it is not settled goes to $SETTLE_REASON.
sentinel_settled() {  # sentinel_settled [pods...] (default: all three)
  local pods="${*:-$VALKEY_PODS}" pod master="" this flags others replicas listed healthy
  for pod in $pods; do
    this="$(master_of "$pod")"
    flags="$(sentinel_field "$pod" flags)"
    others="$(sentinel_field "$pod" num-other-sentinels)"
    replicas="$(sentinel_replicas "$pod")"
    listed="$(echo "$replicas" | grep -c . || true)"
    healthy="$(echo "$replicas" | grep -v -e '^$' -e 's_down' -e 'o_down' -e 'disconnected' | grep -c . || true)"
    if [ -z "$this" ] || [ "$flags" != master ] || [ "$others" != 2 ] || [ "$listed" != 2 ] || [ "$healthy" != 2 ] ||
      { [ -n "$master" ] && [ "$this" != "$master" ]; }; then
      echo "$pod's sentinel: master ${this:-none} (flags ${flags:-none}), other sentinels ${others:-?}, replicas $listed ($healthy healthy): $(echo "$replicas" | tr '\n' ';')" > "$SETTLE_REASON"
      return 1
    fi
    master="$this"
  done
  echo "settled: master $master" > "$SETTLE_REASON"
}
wait_settled() {  # wait_settled <seconds> [pods...]: fails with the reason
  local limit="$1" took
  shift
  if took="$(until_ok "$limit" sentinel_settled "$@")"; then
    echo "Sentinel settled after ${took}s ($(cat "$SETTLE_REASON"))"
  else
    echo "Sentinel did not settle within ${limit}s: $(cat "$SETTLE_REASON")" >&2
    return 1
  fi
}

# Cluster DNS must outlive the node about to stop (Cluster run 43082299609): a node holding a
# CoreDNS copy may go only when another ready copy runs elsewhere (deploy/k3s/cluster-dns-ha.sh).
dns_guard() {  # dns_guard <node>
  local pods on_node ready
  pods="$(kubectl -n kube-system get pods -l k8s-app=kube-dns -o json | jq -r '.items[]
    | select(.metadata.deletionTimestamp == null)
    | select(any(.status.conditions[]?; .type == "Ready" and .status == "True"))
    | .spec.nodeName')"
  ready="$(echo "$pods" | grep -c . || true)"
  on_node="$(echo "$pods" | grep -cxF "$1" || true)"
  if [ "$on_node" -gt 0 ] && [ "$ready" -lt 2 ]; then
    echo "$1 holds a CoreDNS copy and only $ready ready copies run: stopping it would stop cluster DNS (run deploy/k3s/cluster-dns-ha.sh)" >&2
    kubectl -n kube-system get pods -l k8s-app=kube-dns -o wide >&2 || true
    return 1
  fi
  echo "cluster DNS: $ready ready copies; $on_node on $1"
}

# --- The database and the whole release, settled before a node is stopped --------------------
pg() { kubectl -n "$NAMESPACE" get "clusters.postgresql.cnpg.io/$PG_CLUSTER" -o "jsonpath=$1"; }
three_ready() { [ "$(pg '{.status.readyInstances}')" = 3 ]; }
dns_nodes() {  # the nodes of ready, non-terminating CoreDNS pods, one per line
  kubectl -n kube-system get pods -l k8s-app=kube-dns -o json | jq -r '[.items[]
    | select(.metadata.deletionTimestamp == null)
    | select(any(.status.conditions[]?; .type == "Ready" and .status == "True"))
    | .spec.nodeName] | unique | .[]'
}
dns_two_nodes() { [ "$(dns_nodes | grep -c .)" -ge 2 ]; }
# Every Deployment and StatefulSet of the release with all its copies ready, updated and (for a
# Deployment) available, and no extra copy still going: "<kind>/<name> ready/wanted" per one not
# there yet. The poolers (CloudNativePG's Deployment), the API and Keycloak are among them.
unsettled_workloads() {
  kubectl -n "$NAMESPACE" get deployments,statefulsets -o json | jq -r '.items[]
    | (.spec.replicas // 1) as $want
    | select($want > 0)
    | select((.status.readyReplicas // 0) < $want
        or (.status.updatedReplicas // 0) < $want
        or (.kind == "Deployment" and (.status.availableReplicas // 0) < $want)
        or (.status.replicas // 0) > $want)
    | "\(.kind | ascii_downcase)/\(.metadata.name) \(.status.readyReplicas // 0)/\($want)"'
}
# Settled: three ready database instances, cluster DNS on two nodes and every workload whole.
# Nightlies 45407944540 and 47020531675 stopped the primary's node while the previous step's
# returned node was still starting its API, Keycloak, a database instance and NATS copies, so
# the failover met copies that were never there. Why it is not settled goes to $SETTLE_REASON.
cluster_settled() {
  local pending
  three_ready || { echo "database: $(pg '{.status.readyInstances}' || true)/3 ready instances" > "$SETTLE_REASON"; return 1; }
  dns_two_nodes || { echo "cluster DNS ready on fewer than two nodes" > "$SETTLE_REASON"; return 1; }
  pending="$(unsettled_workloads)" || { echo "workloads unreadable" > "$SETTLE_REASON"; return 1; }
  [ -z "$pending" ] || { echo "not ready yet: $(echo "$pending" | tr '\n' ' ')" > "$SETTLE_REASON"; return 1; }
  echo "settled: three database instances, DNS on two nodes, every workload ready" > "$SETTLE_REASON"
}
wait_cluster_settled() {  # wait_cluster_settled <seconds>: fails with the reason
  local took
  if took="$(until_ok "$1" cluster_settled)"; then
    echo "release settled after ${took}s ($(cat "$SETTLE_REASON"))"
  else
    echo "the release did not settle within ${1}s: $(cat "$SETTLE_REASON")" >&2
    return 1
  fi
}

# --- The Valkey master's place (Sentinel's hand-over) -------------------------------------
is_master() { [ "$(master_of supportx-valkey-0 || true)" = "$1" ]; }
valkey_ready() {
  kubectl -n "$NAMESPACE" wait --for=condition=Ready pod -l app.kubernetes.io/component=valkey \
    --timeout=5s >/dev/null
}
restore_replica_priorities() {  # cleanup after a hand-over that did not finish
  local pod
  for pod in $VALKEY_PODS; do vcli "$pod" valkey CONFIG SET replica-priority 100 >/dev/null 2>&1 || true; done
}
# Hand the master to <target>, deterministically: every other replica gets replica-priority 0
# (never promoted) for the hand-over; Sentinel reads it from their INFO within 10 s.
hand_master_to() {  # hand_master_to <current master> <target>
  local pod tries
  for tries in 1 2 3; do
    for pod in $VALKEY_PODS; do
      [ "$pod" = "$1" ] || [ "$pod" = "$2" ] && continue
      vcli "$pod" valkey CONFIG SET replica-priority 0 >/dev/null
    done
    sleep 12
    vcli "$1" sentinel SENTINEL FAILOVER supportx >/dev/null || true
    if until_ok 60 is_master "$2" >/dev/null; then break; fi
    echo "hand-over to $2 not done (try $tries; the master is $(master_of supportx-valkey-0 || true))"
    [ "$tries" = 3 ] && return 1
    set -- "$(master_of supportx-valkey-0 || true)" "$2"
  done
  for pod in $VALKEY_PODS; do vcli "$pod" valkey CONFIG SET replica-priority 100 >/dev/null; done
  # The new master and the demoted pod pass ready.sh's gate in their new roles first.
  until_ok 120 valkey_ready >/dev/null || { echo "Valkey pods not Ready after the hand-over"; return 1; }
  wait_settled 60
}
# The master off <node> (node-loss.sh: only the database's failover is under test) or on it
# (combined-node-loss.sh: both at once, on purpose). Sentinel must have settled first.
valkey_master_off() {  # valkey_master_off <node>
  local master pod target=""
  master="$(master_of supportx-valkey-0 || true)"
  [ -n "$master" ] || { echo "the sentinels name no master" >&2; return 1; }
  if [ "$(node_of "$master")" != "$1" ]; then
    echo "Valkey master $master is on $(node_of "$master"), not on $1"
    return 0
  fi
  for pod in $VALKEY_PODS; do
    [ "$pod" != "$master" ] && [ "$(node_of "$pod")" != "$1" ] && { target="$pod"; break; }
  done
  [ -n "$target" ] || { echo "no Valkey pod off $1 to take the master" >&2; return 1; }
  echo "== the Valkey master $master shares $1: Sentinel hands it to $target"
  hand_master_to "$master" "$target" || return 1
  [ "$(node_of "$(master_of supportx-valkey-0 || true)")" != "$1" ]
}
valkey_master_on() {  # valkey_master_on <node>
  local master pod target=""
  master="$(master_of supportx-valkey-0 || true)"
  [ -n "$master" ] || { echo "the sentinels name no master" >&2; return 1; }
  for pod in $VALKEY_PODS; do [ "$(node_of "$pod")" = "$1" ] && target="$pod"; done
  [ -n "$target" ] || { echo "no Valkey pod on $1" >&2; return 1; }
  if [ "$master" = "$target" ]; then
    echo "Valkey master $master is on $1 already"
    return 0
  fi
  echo "== Sentinel hands the Valkey master from $master to $target (on $1)"
  hand_master_to "$master" "$target" || return 1
  is_master "$target"
}
