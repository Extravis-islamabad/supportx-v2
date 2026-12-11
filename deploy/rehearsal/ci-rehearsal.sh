#!/usr/bin/env bash
# The POC install rehearsal, CONNECTED (Haider 12-11: the POC server has internet during the
# install), on a CI runner, in the customer's order (the coordinator, with lane B):
#
#   ci-rehearsal.sh bundle <dir>    stage what a release bundle carries (ci-airgap.sh prepare: our
#                                   three images built here, the chart, the prerequisites), write
#                                   its manifest with the release's own build_bundle.py, and sign
#                                   it with a THROWAWAY cosign key made on this runner
#   ci-rehearsal.sh verify <dir>    supportx-install verify --key <the throwaway public key>: the
#                                   customer's command with another key (verify has no default key,
#                                   so nothing test-only ships in the installer)
#   ci-rehearsal.sh install <dir>   init → up (lane B's commands once they exist; until then the
#                                   proven by-hand install of ci-airgap.sh, recorded as such)
#   ci-rehearsal.sh licence         activation-request → sign → import-licence: never in CI (only
#                                   the private repo's licence-draft signs), proven in the ONE
#                                   manual rehearsal on the real release with Haider signing
#   ci-rehearsal.sh tenant          first-tenant (lane B); its one-time password is masked first
#   ci-rehearsal.sh smoke           helm test, ClamAV ready on online signatures, and the browser
#                                   journeys on the customer host once a tenant exists
#   ci-rehearsal.sh finish          the report; any step skipped or failed ends it INCOMPLETE (a
#                                   failed job), never green
#
# Keys: made in $RUNNER_TEMP/rehearsal-keys (0700), never printed, never uploaded, shredded by
# `finish`. Heavy: dispatch only (cluster.yml `only: rehearsal`), within the queue limits.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
NS=supportx
HOST=supportx.localhost
WORK="${RUNNER_TEMP:-/tmp}"
KEYS="$WORK/rehearsal-keys"
STATUS="$WORK/rehearsal-status"
VERSION="0.0.0-rehearsal"
python() { uv run --project "$ROOT/backend" python "$@"; }
installer() { python3 "$ROOT/deploy/installer/supportx_install.py" "$@"; }

# Whether supportx-install has this command yet (argparse lists them as {verify,signatures,...}).
has() { installer --help 2>/dev/null | grep -qE "[{,]$1[,}]"; }
record() { printf '%s\t%s\t%s\n' "$1" "$2" "${3:-}" >>"$STATUS"; }  # state, step, why
skipped() {
  record skipped "$1" "$2"
  echo "::warning title=Rehearsal step skipped::$1: $2"
}

bundle() {
  local dir="$1"
  echo "::warning title=NOT an Extravis-signed bundle::throwaway key made on this runner, CI rehearsal only"
  bash "$ROOT/deploy/airgap/ci-airgap.sh" prepare "$dir"
  python "$ROOT/deploy/release/build_bundle.py" "$dir" "$VERSION"
  (
    umask 077
    mkdir -p "$KEYS"
    openssl rand -hex 24 >"$KEYS/pass"
    export COSIGN_PASSWORD
    COSIGN_PASSWORD="$(cat "$KEYS/pass")"
    cd "$KEYS"
    cosign generate-key-pair --output-key-prefix rehearsal >/dev/null 2>&1
    cosign sign-blob --yes --key "$KEYS/rehearsal.key" --use-signing-config=false \
      --tlog-upload=false --bundle "$dir/manifest.sigstore.json" "$dir/manifest.json" >/dev/null 2>&1
  )
  record ok bundle "signed with a throwaway key"
}

verify() {
  local dir="$1"
  installer verify --bundle "$dir" --key "$KEYS/rehearsal.pub"
  record ok verify
}

install() {
  local dir="$1"
  if has init && has up; then
    installer init --bundle "$dir" --host "$HOST" --self-signed --mode online --backup-local
    record ok init "backup on this server (--backup-local): CI only"
    installer up --licence-mode subscription
    record ok up "subscription mode, dev build"
  else
    skipped init "not built yet (lane B)"
    skipped up "not built yet (lane B)"
    bash "$ROOT/deploy/airgap/ci-airgap.sh" install "$dir"  # the proven by-hand install
    record ok "install (by hand)" "ci-airgap.sh install, connected"
  fi
}

licence() {
  local step
  for step in activation-request sign import-licence; do
    skipped "$step" "licence path NOT exercised: subscription mode, dev build (manual rehearsal)"
  done
}

tenant() {
  if ! has first-tenant; then
    skipped first-tenant "not built yet (lane B)"
    return 0
  fi
  local out password
  out="$(installer first-tenant --name "Rehearsal" --slug rehearsal \
    --admin-email admin@rehearsal.example --org-domain rehearsal.example --json)"
  password="$(jq -r '.one_time_password // empty' <<<"$out")"
  [ -n "$password" ] || {
    echo "tenant: first-tenant gave no one-time password" >&2
    exit 1
  }
  echo "::add-mask::$password"  # before anything else can print it (the repo is public)
  {
    echo "SUPPORTX_REHEARSAL_ADMIN=admin@rehearsal.example"
    echo "SUPPORTX_REHEARSAL_PASSWORD=$password"
  } >>"${GITHUB_ENV:-/dev/null}"
  jq 'del(.one_time_password)' <<<"$out"
  record ok first-tenant
}

smoke() {
  export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
  helm test supportx -n "$NS" --timeout 10m
  record ok "helm test"
  # Connected, ClamAV fetches its own signatures: its pod must become Ready (scanning on).
  if kubectl -n "$NS" rollout status statefulset/supportx-clamav --timeout=20m; then
    record ok "clamav ready (online signatures)"
  else
    record failed "clamav ready (online signatures)" "not Ready after 20 minutes"
  fi
  if grep -q $'^ok\tfirst-tenant' "$STATUS" 2>/dev/null; then
    record pending "browser journeys" "run by the workflow's Playwright step"
  else
    skipped "browser journeys" "need first-tenant (sign-in, incident, scanned upload, portal sign-out and sign-in)"
  fi
}

finish() {
  [ -d "$KEYS" ] && find "$KEYS" -type f -exec shred -u {} + 2>/dev/null
  rm -rf "$KEYS"
  echo "== POC rehearsal (connected)"
  column -t -s $'\t' "$STATUS" 2>/dev/null || cat "$STATUS"
  if grep -qE $'^(skipped|failed|pending)\t' "$STATUS"; then
    echo "::error title=Rehearsal INCOMPLETE::licence path NOT exercised: subscription mode, dev build; see the table for every step skipped or failed"
    exit 1
  fi
}

case "${1:-}" in
  bundle) bundle "${2:?dir}" ;;
  verify) verify "${2:?dir}" ;;
  install) install "${2:?dir}" ;;
  licence) licence ;;
  tenant) tenant ;;
  smoke) smoke ;;
  finish) finish ;;
  *)
    echo "usage: $0 bundle|verify|install <dir> | licence|tenant|smoke|finish" >&2
    exit 2
    ;;
esac
