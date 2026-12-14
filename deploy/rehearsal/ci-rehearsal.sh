#!/usr/bin/env bash
# The POC install rehearsal, CONNECTED (Haider 12-11: the POC server has internet during the
# install), on a CI runner, in the customer's order (the coordinator, with lane B):
#
#   ci-rehearsal.sh bundle    stage a bundle as release.yml does (the prerequisites, k3s, our
#                             three images as OCI layouts with values-images.yaml, the chart, the
#                             installer folder), write its manifest with build_bundle.py, and sign
#                             it with a THROWAWAY cosign key made on this runner
#   ci-rehearsal.sh verify    supportx-install verify --key <the throwaway public key>: the
#                             customer's command with another key (verify has no default key, so
#                             nothing test-only ships in the installer)
#   ci-rehearsal.sh install   init → up → up again, run from the bundle's own installer folder as root
#                             (lane B's #907); `up --licence-mode subscription` (a dev build)
#   ci-rehearsal.sh licence   activation-request → sign → import-licence: never in CI (only the
#                             private repo's licence-draft signs); proven in the ONE manual
#                             rehearsal on the real release, with Haider signing
#   ci-rehearsal.sh tenant    first-tenant; its one-time password masked before anything prints it
#   ci-rehearsal.sh smoke     helm test, and ClamAV Ready on online signatures (scanning on)
#   ci-rehearsal.sh journeys  the browser smoke on the customer host (needs first-tenant)
#   ci-rehearsal.sh finish    shred the keys and print the report: any step skipped, failed or
#                             pending ends it INCOMPLETE (a failed job), never green
#
# Keys: made in $RUNNER_TEMP/rehearsal-keys (0700), never printed, never uploaded, shredded by
# `finish`. Heavy: dispatch only (cluster.yml `only: rehearsal`), within the queue limits.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
LOCK="$ROOT/deploy/release/third-party.lock.json"
ARCH=amd64
NS=supportx
HOST=supportx.localhost
WORK="${RUNNER_TEMP:-/tmp}"
BUNDLE="$WORK/bundle/supportx-0.0.0-rehearsal-$ARCH"
STAGE="$WORK/rehearsal-stage"
KEYS="$WORK/rehearsal-keys"
STATUS="$WORK/rehearsal-status"
VERSION="0.0.0-rehearsal"
TAG="${IMAGE_TAG:-rehearsal}"
REGISTRY=localhost  # port 80: image_values.py takes no port in a repository (trial 6)
# The official registry image, pinned by digest (registry 3.0.0, 2025).
REGISTRY_IMAGE="docker.io/library/registry:3.0.0@sha256:6c5666b861f3505b116bb9aa9b25175e71210414bd010d92035ff64018f9457e"
python() { uv run --project "$ROOT/backend" python "$@"; }
# The customer runs the installer from the bundle's own folder (lane B: it carries every module),
# through its wrapper, exactly as they would: run directly, Python wrote __pycache__ INTO the
# bundle and verify refused it (trial 2, run 48824255973), a real customer bug the wrapper fixes.
installer() { "$BUNDLE/installer/supportx-install" "$@"; }
as_root() { sudo -E env "PATH=$PATH" "$BUNDLE/installer/supportx-install" "$@"; }

# Whether supportx-install has this command (argparse lists them as {verify,init,...}).
has() { installer --help 2>/dev/null | grep -qE "[{,]$1[,}]"; }
record() { printf '%s\t%s\t%s\n' "$1" "$2" "${3:-}" >>"$STATUS"; }  # state, step, why
skipped() {
  record skipped "$1" "$2"
  echo "::warning title=Rehearsal step skipped::$1: $2"
}
failed() {
  record failed "$1" "$2"
  echo "::error title=Rehearsal step failed::$1: $2"
}

bundle() {
  echo "::warning title=NOT an Extravis-signed bundle::throwaway key made on this runner, CI rehearsal only"
  mkdir -p "$STAGE/prereqs" "$STAGE/k3s"
  # The prerequisite charts and k3s, checked against the lock BEFORE staging, as release.yml does.
  jq -r '.prereqs[] | "\(.name) \(.repository) \(.version)"' "$LOCK" |
    while read -r name repo version; do
      helm pull "$name" --repo "$repo" --version "$version" --destination "$STAGE/prereqs"
    done
  python "$ROOT/deploy/release/third_party_images.py" check-prereqs "$STAGE/prereqs"
  local version url file
  version=$(jq -r '.k3s.version' "$LOCK")
  url="https://github.com/k3s-io/k3s/releases/download/${version/+/%2B}"
  for file in $(jq -r --arg a "$ARCH" '.k3s.arch[$a] | .binary.name, .airgap.name' "$LOCK"); do
    curl -fsSL --retry 3 -o "$STAGE/k3s/$file" "$url/$file"
  done
  curl -fsSL --retry 3 -o "$STAGE/k3s/install.sh" "$(jq -r '.k3s.install_sh.url' "$LOCK")"
  python "$ROOT/deploy/release/third_party_images.py" verify-k3s "$STAGE/k3s" "$ARCH"
  # Our three images, built here (CI stands in for the release images), pushed to a THROWAWAY
  # registry on this runner, so the release's own staging pulls them exactly as it pulls the
  # release images (plain HTTP on loopback: see registry below).
  (cd "$ROOT" && make chart-deps >/dev/null && make images IMAGE_TAG="$TAG")
  registry
  : >"$STAGE/refs.txt"
  local key image
  for key in backend worker web; do
    image="$REGISTRY/supportx-onprem-$key"
    docker tag "supportx-$key:$TAG" "$image:$TAG"
    docker push -q "$image:$TAG" >/dev/null
    docker inspect --format '{{range .RepoDigests}}{{println .}}{{end}}' "$image:$TAG" |
      grep "^$REGISTRY/" | head -n 1 >>"$STAGE/refs.txt"
  done
  cat "$STAGE/refs.txt"
  # The release's own staging (lane B's stage_bundle.sh, release.yml calls it too): the layouts
  # cannot drift (the coordinator, after trial 4).
  (cd "$ROOT" && bash deploy/release/stage_bundle.sh "$BUNDLE" "$ARCH" "$VERSION" \
    "$STAGE/refs.txt" "$STAGE/prereqs" "$STAGE/k3s")
  # Needed only while staging: it holds port 80, which k3s needs (init's port check, trial 7).
  docker rm -f sx-rehearsal-registry >/dev/null
  (
    umask 077
    mkdir -p "$KEYS"
    openssl rand -hex 24 >"$KEYS/pass"
    export COSIGN_PASSWORD
    COSIGN_PASSWORD="$(cat "$KEYS/pass")"
    cd "$KEYS"
    cosign generate-key-pair --output-key-prefix rehearsal >/dev/null 2>&1
    cosign sign-blob --yes --key "$KEYS/rehearsal.key" --use-signing-config=false \
      --tlog-upload=false --bundle "$BUNDLE/manifest.sigstore.json" "$BUNDLE/manifest.json" >/dev/null 2>&1
  )
  du -sh "$BUNDLE"
  # Read-only from here, as a customer's mounted media often is: any step that writes into the
  # bundle (a __pycache__, a temp file) fails, as it would on site (the coordinator).
  chmod -R a-w "$BUNDLE"
  record ok bundle "release.yml's stage_bundle.sh, signed with a throwaway key, read-only"
}

# A throwaway registry for our images on this runner's loopback only. Plain HTTP: oras and
# Docker both use HTTP for localhost by themselves (trial 5: a TLS registry answered oras's
# http://localhost request with 400), and nothing leaves the runner.
registry() {
  # Docker Hub timed out once (trial 17): three tries before giving up.
  local try
  for try in 1 2 3; do
    docker pull -q "$REGISTRY_IMAGE" >/dev/null && break
    [ "$try" -lt 3 ] || { echo "bundle: could not pull the throwaway registry image" >&2; exit 1; }
    sleep 15
  done
  docker run -d --name sx-rehearsal-registry -p "127.0.0.1:80:5000" "$REGISTRY_IMAGE" >/dev/null
  local _
  for _ in $(seq 30); do
    curl -fsS "http://$REGISTRY/v2/" >/dev/null 2>&1 && return 0
    sleep 1
  done
  echo "bundle: the throwaway registry did not start" >&2
  exit 1
}

verify() {
  installer verify --bundle "$BUNDLE" --key "$KEYS/rehearsal.pub"
  record ok verify
}

install() {
  if ! has init || ! has up; then
    skipped init "not in this installer yet (lane B's #907)"
    skipped up "not in this installer yet (lane B's #907)"
    return 0
  fi
  if as_root init --bundle "$BUNDLE" --key "$KEYS/rehearsal.pub" --host "$HOST" \
    --self-signed --mode online --backup-local --preflight-floor ci; then
    record ok init "CI floor (rehearsal bundle) and backup on this server: CI only"
  else
    failed init "exit $? (its own lines above name the step)"
    return 0
  fi
  if as_root up --licence-mode subscription; then
    record ok up "subscription mode, dev build"
  else
    failed up "exit $? (its own lines above name the rollout)"
    return 0
  fi
  # The re-run a customer makes after an upgrade or a retry (lane B's #916, the coordinator
  # 12-13): the first up started ClamAV with kubectl scale, so this one must hand .spec.replicas
  # back to helm, upgrade, then scale again, all on the CI floor.
  local out="$WORK/rehearsal-up2.txt" code=0
  as_root up --licence-mode subscription 2>&1 | tee "$out" || code=$?  # pipefail: up's exit
  if [ "$code" -ne 0 ]; then
    failed up-again "exit $code (its own lines above name the step)"
  elif grep -q "clamav replicas: back to helm" "$out"; then
    record ok up-again "re-run on a scaled install: replicas handed back to helm, then scaled"
  else
    failed up-again "passed, but never handed ClamAV's replicas back to helm"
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
    skipped first-tenant "not in this installer yet (lane B)"
    return 0
  fi
  if ! grep -q $'^ok\tup' "$STATUS" 2>/dev/null; then
    skipped first-tenant "up did not finish"
    return 0
  fi
  local out password code=0
  out="$(as_root first-tenant --name "Rehearsal" --slug rehearsal \
    --admin-email admin@rehearsal.example --admin-first-name Rehearsal --admin-last-name Admin \
    --org-domain rehearsal.example --json)" || code=$?
  password="$(jq -r '.one_time_password // empty' <<<"$out" 2>/dev/null || true)"
  if [ -n "$password" ]; then
    echo "::add-mask::$password"  # before anything else can print it (the repo is public)
    {
      echo "SUPPORTX_REHEARSAL_ADMIN=admin@rehearsal.example"
      echo "SUPPORTX_REHEARSAL_PASSWORD=$password"
    } >>"${GITHUB_ENV:-/dev/null}"
  fi
  jq 'del(.one_time_password)' <<<"$out" 2>/dev/null || true
  if [ "$code" -eq 0 ] && [ -n "$password" ]; then
    record ok first-tenant
  else
    failed first-tenant "exit $code (its steps above name what failed)"
  fi
}

smoke() {
  export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
  if ! grep -q $'^ok\tup' "$STATUS" 2>/dev/null; then
    skipped smoke "nothing installed"
    return 0
  fi
  if sudo -E helm test supportx -n "$NS" --timeout 10m; then
    record ok "helm test"
  else
    failed "helm test" "see its output above"
  fi
  # Connected, ClamAV fetches its own signatures: its pod must become Ready (scanning on).
  if sudo -E kubectl -n "$NS" rollout status statefulset/supportx-clamav --timeout=20m; then
    record ok "clamav ready (online signatures)"
  else
    failed "clamav ready (online signatures)" "not Ready after 20 minutes"
  fi
}

# The browser smoke on the customer host (frontend/e2e/tests/poc-rehearsal.spec.ts): the first
# admin's sign-in with the one-time password and its change, an incident, a file scanned, sign-out
# and sign-in again, and the portal's sign-in page. No trace, video or screenshot (the password).
journeys() {
  if ! grep -q $'^ok\tfirst-tenant' "$STATUS" 2>/dev/null; then
    skipped "browser journeys" "need first-tenant (sign-in, incident, scanned upload, portal sign-in page)"
    return 0
  fi
  grep -q " $HOST$" /etc/hosts || echo "127.0.0.1 $HOST" | sudo tee -a /etc/hosts >/dev/null
  # Playwright's --with-deps runs apt as root, and Ubuntu's needrestart then restarted
  # k3s.service mid-run, taking Keycloak and the gateway down while the test signed in
  # (run 49018788981, 12-12). List only: never restart services here. Set in needrestart's own
  # config, since its environment variables don't pass through Playwright's sudo.
  if [ -d /etc/needrestart/conf.d ]; then
    echo "\$nrconf{restart} = 'l';" | sudo tee /etc/needrestart/conf.d/90-supportx-rehearsal.conf >/dev/null
  fi
  (
    cd "$ROOT/frontend"
    pnpm --filter @supportx/e2e exec playwright install --with-deps chromium >/dev/null
    # Its own config: no dev-stack global setup or teardown (trial 15), no trace, one try.
    SUPPORTX_CONSOLE_URL="https://$HOST" pnpm --filter @supportx/e2e exec playwright test \
      --config playwright.rehearsal.config.ts --reporter=line
  ) && record ok "browser journeys" || failed "browser journeys" "see the Playwright lines above"
}

finish() {
  docker rm -f sx-rehearsal-registry >/dev/null 2>&1 || true
  if [ -d "$KEYS" ]; then
    find "$KEYS" -type f -exec shred -u {} + 2>/dev/null || true
    rm -rf "$KEYS"
  fi
  # A phase that stopped before recording anything (the bundle) still shows in the report.
  [ -s "$STATUS" ] || record failed bundle "stopped before it finished (its step above says why)"
  echo "== POC rehearsal (connected)"
  column -t -s $'\t' "$STATUS" 2>/dev/null || cat "$STATUS"
  if grep -qE $'^(skipped|failed|pending)\t' "$STATUS"; then
    echo "::error title=Rehearsal INCOMPLETE::licence path NOT exercised: subscription mode, dev build; see the table for every step skipped, failed or pending"
    exit 1
  fi
}

case "${1:-}" in
  bundle) bundle ;;
  verify) verify ;;
  install) install ;;
  licence) licence ;;
  tenant) tenant ;;
  smoke) smoke ;;
  journeys) journeys ;;
  finish) finish ;;
  *)
    echo "usage: $0 bundle|verify|install|licence|tenant|smoke|journeys|finish" >&2
    exit 2
    ;;
esac
