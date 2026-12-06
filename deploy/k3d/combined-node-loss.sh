#!/usr/bin/env bash
# The combined node-loss test (the PG node-loss failover fix, 2026-12) on the four-node k3d
# cluster with values-ha.yaml: one node holding BOTH PostgreSQL's primary and the Valkey master
# is lost, the case that turned nightlies 45407944540 and 47020531675 red by chance. Here it is
# placed on purpose and measured:
#   1. sign in as a dev user through the BFF and save a preference (a real write);
#   2. wait until the release has settled (ha-lib.sh cluster_settled) and Sentinel too; the
#      Valkey master is handed to the pod on the database primary's node (Sentinel's hand-over);
#      cluster DNS must survive that node;
#   3. stop the node (k3d node stop), as a node that loses power;
#   4. the same session writes again within COMBINED_WRITE_BUDGET seconds of the stop. A
#      background watcher records when CloudNativePG promoted a standby and when the live
#      sentinels named a new master, so the log says where the time went;
#   5. the node starts again: three ready database instances, the old master a replica, Sentinel
#      settled, the session writes, and the whole release settled for the next step.
# The measured time-to-write is printed as a GitHub notice and in the job summary. The budget is
# a first, generous value: it gets tightened from measured runs (the coordinator, 2026-12-06).
# Whatever happens, the stopped node is started again and replica priorities restored (trap).
# Needs: make cluster-up-ha deploy-ha. Prints no secret.
set -euo pipefail

NAMESPACE="${SUPPORTX_NAMESPACE:-supportx}"
PUBLIC_URL="${SUPPORTX_PUBLIC_URL:-http://supportx.localhost:8080}"
PG_CLUSTER="${SUPPORTX_PG_CLUSTER:-supportx-pg}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
USER_NAME="tech@demo.test"
COOKIES="$(mktemp)"  # the session's Cookie header, mode 600
BODY="$(mktemp)"     # the last API answer
STOPPED=""
WATCH=""                  # the background watcher's PID while the node is down
WATCH_TRACE="$(mktemp)"   # its lines: "<what> <seconds after the stop>"
# Seconds from the stop until the same session writes again. Measured 86, 50 and 57 s in the
# three proof runs of 2026-12-06 (PostgreSQL promoted after 36-44 s); 120 keeps about 40% over
# the worst. Tighten again from the printed measurements as nightlies add more.
COMBINED_WRITE_BUDGET="${COMBINED_WRITE_BUDGET:-120}"
SETTLE_BUDGET=600            # before the stop: the previous step's node has just come back
FAILOVER_REQUEST_TIMEOUT=20  # each write's limit: a pooled connection to the lost primary stalls ~10.1 s
# shellcheck source=deploy/k3d/ha-lib.sh
. "$ROOT/deploy/k3d/ha-lib.sh"
stop_watch() {
  [ -n "$WATCH" ] || return 0
  pkill -P "$WATCH" 2>/dev/null || true
  kill "$WATCH" 2>/dev/null || true
  wait "$WATCH" 2>/dev/null || true
  WATCH=""
}
cleanup() {
  stop_watch
  rm -f "$COOKIES" "$BODY" "$SETTLE_REASON" "$PHASES" "$WATCH_TRACE"
  restore_replica_priorities
  # Never leave a node stopped (a local cluster is reused, and the next step runs on it).
  if [ -n "$STOPPED" ]; then
    echo "starting $STOPPED again (cleanup)"
    k3d node start "$STOPPED" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

# While the node is down, every 2 s: has a standby been promoted, have the live sentinels named a
# new master? Each first time goes to the trace with its second after the stop. A diagnostic,
# never a check: it cannot fail the test.
watch_failovers() {  # watch_failovers <old primary> <old master> <stopped node> <stop's SECONDS>
  local old_primary="$1" old_master="$2" stopped="$3" at="$4" pg_done="" valkey_done="" pod named
  set +e
  while [ -z "$pg_done" ] || [ -z "$valkey_done" ]; do
    if [ -z "$pg_done" ]; then
      named="$(pg '{.status.currentPrimary}' 2>/dev/null)"
      if [ -n "$named" ] && [ "$named" != "$old_primary" ]; then
        pg_done=1
        echo "postgresql_promoted $((SECONDS - at)) $named" >> "$WATCH_TRACE"
      fi
    fi
    if [ -z "$valkey_done" ]; then
      for pod in $VALKEY_PODS; do
        [ "$(node_of "$pod" 2>/dev/null)" = "$stopped" ] && continue
        named="$(master_of "$pod")"
        if [ -n "$named" ] && [ "$named" != "$old_master" ]; then
          valkey_done=1
          echo "valkey_promoted $((SECONDS - at)) $named" >> "$WATCH_TRACE"
        fi
        break
      done
    fi
    sleep 2
  done
}
rejoined() {  # rejoined <old master>: a replica again, and exactly one master
  local pod masters=0
  [ "$(role_of "$1")" = slave ] || return 1
  for pod in $VALKEY_PODS; do
    [ "$(role_of "$pod")" = master ] && masters=$((masters + 1))
  done
  [ "$masters" = 1 ]
}
watched() {  # watched <what>: "<seconds>s (<new name>)", or "not seen"
  awk -v w="$1" '$1 == w { printf "%ss (%s)", $2, $3; found = 1; exit } END { if (!found) printf "not seen" }' "$WATCH_TRACE"
}
report() {  # report <line>: in the log, as a GitHub notice, and in the job summary
  echo "== MEASURED: $1"
  if [ -n "${GITHUB_ACTIONS:-}" ]; then
    echo "::notice title=Combined node loss (PostgreSQL primary + Valkey master)::$1"
    [ -n "${GITHUB_STEP_SUMMARY:-}" ] && echo "- Combined node loss: $1" >> "$GITHUB_STEP_SUMMARY"
  fi
  return 0
}

echo "== sign in as $USER_NAME through the BFF; save a preference"
sign_in "$USER_NAME"
save_locale null || { echo "the write failed before any node was stopped"; exit 1; }
echo "signed in; the write works"

wait_cluster_settled "$SETTLE_BUDGET" || { kubectl -n "$NAMESPACE" get pods -o wide; exit 1; }
wait_settled 60 || exit 1
primary="$(pg '{.status.currentPrimary}')"
node="$(node_of "$primary")"
case "$node" in
  *agent*) ;;
  *) echo "the primary $primary is on $node, not an agent: the server taint is missing"; exit 1 ;;
esac
# Both on one node, never by chance: the Valkey master goes to the pod on the primary's node.
valkey_master_on "$node" || { echo "could not put the Valkey master on $node"; exit 1; }
master="$(master_of supportx-valkey-0)"
[ "$(node_of "$master")" = "$node" ] || { echo "the Valkey master $master is not on $node"; exit 1; }
dns_guard "$node" || exit 1

echo "== stop $node (PostgreSQL primary $primary and Valkey master $master; also on it:" \
  "$(kubectl -n "$NAMESPACE" get pods --field-selector "spec.nodeName=$node" -o name | sed 's#pod/##' | tr '\n' ' '))"
STOPPED="$node"
k3d node stop "$node"
stopped_at=$SECONDS
watch_failovers "$primary" "$master" "$node" "$stopped_at" </dev/null >/dev/null 2>&1 &
WATCH=$!

if ! until_ok "$COMBINED_WRITE_BUDGET" with_api_timeout "$FAILOVER_REQUEST_TIMEOUT" save_locale '"ar"' >/dev/null; then
  stop_watch
  report "the session did NOT write again within ${COMBINED_WRITE_BUDGET}s of the stop (PostgreSQL promoted after $(watched postgresql_promoted), Valkey after $(watched valkey_promoted))"
  echo "last answer: $(head -c 300 "$BODY")"
  show_write_trace
  exit 1
fi
took=$((SECONDS - stopped_at))
sleep 2  # the watcher's last round, when the write came back before it saw both promotions
stop_watch
report "the session wrote again ${took}s after the node with both the PostgreSQL primary and the Valkey master stopped (budget ${COMBINED_WRITE_BUDGET}s; PostgreSQL promoted after $(watched postgresql_promoted), Valkey after $(watched valkey_promoted); $(last_request))"
show_write_trace

echo "== $node starts again"
k3d node start "$node"
STOPPED=""
kubectl wait --for=condition=Ready "node/$node" --timeout=300s
took="$(until_ok 600 three_ready)" ||
  { echo "the database did not get back to three ready instances: $(pg '{.status.phase}')"; exit 1; }
echo "three ready database instances after ${took}s; primary $(pg '{.status.currentPrimary}')"
kubectl -n "$NAMESPACE" wait --for=condition=Ready "pod/$master" --timeout=300s
took="$(until_ok 300 rejoined "$master")" ||
  { echo "$master is $(role_of "$master" || true), not a replica with one master, within 300 s of its node's return"; exit 1; }
echo "$master is a replica again after ${took}s; one master"
wait_settled 300 || exit 1
write_after_return || { echo "the session did not write again within 30 s of the node's return (ingress ready first)"; exit 1; }
# Settled for the next step (objects-node-loss.sh).
wait_cluster_settled "$SETTLE_BUDGET" || { kubectl -n "$NAMESPACE" get pods -o wide; exit 1; }
echo "combined node-loss test passed: the database and Valkey failed over together, the session kept writing"
