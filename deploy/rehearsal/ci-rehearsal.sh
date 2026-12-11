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
#   ci-rehearsal.sh install   init → up, run from the bundle's own installer folder as root
#                             (lane B's #907); `up --licence-mode subscription` (a dev build)
#   ci-rehearsal.sh licence   activation-request → sign → import-licence: never in CI (only the
#                             private repo's licence-draft signs); proven in the ONE manual
#                             rehearsal on the real release, with Haider signing
#   ci-rehearsal.sh tenant    first-tenant; its one-time password masked before anything prints it
#   ci-rehearsal.sh smoke     helm test, and ClamAV Ready on online signatures (scanning on)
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
REGISTRY=localhost:5000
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
  # release images (oras over TLS: a throwaway certificate, trusted on this runner only).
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

# A throwaway registry for our images, TLS with a certificate made and trusted on this runner.
registry() {
  local certs="$STAGE/registry-certs"
  mkdir -p "$certs"
  openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj "/CN=localhost" \
    -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" \
    -keyout "$certs/tls.key" -out "$certs/tls.crt" >/dev/null 2>&1
  sudo install -D -m 0644 "$certs/tls.crt" "/etc/docker/certs.d/$REGISTRY/ca.crt"
  sudo install -m 0644 "$certs/tls.crt" /usr/local/share/ca-certificates/sx-rehearsal-registry.crt
  sudo update-ca-certificates >/dev/null
  docker run -d --name sx-rehearsal-registry -p "127.0.0.1:5000:5000" \
    -v "$certs:/certs:ro" -e REGISTRY_HTTP_TLS_CERTIFICATE=/certs/tls.crt \
    -e REGISTRY_HTTP_TLS_KEY=/certs/tls.key "$REGISTRY_IMAGE" >/dev/null
  local _
  for _ in $(seq 30); do
    curl -fsS "https://$REGISTRY/v2/" >/dev/null 2>&1 && return 0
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
    --admin-email admin@rehearsal.example --org-domain rehearsal.example --json)" || code=$?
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
  if grep -q $'^ok\tfirst-tenant' "$STATUS"; then
    record pending "browser journeys" "the Playwright smoke spec comes with first-tenant"
  else
    skipped "browser journeys" "need first-tenant (sign-in, incident, scanned upload, portal sign-out and sign-in)"
  fi
}

finish() {
  docker rm -f sx-rehearsal-registry >/dev/null 2>&1 || true
  if [ -d "$KEYS" ]; then
    find "$KEYS" -type f -exec shred -u {} + 2>/dev/null || true
    rm -rf "$KEYS"
  fi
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
  finish) finish ;;
  *)
    echo "usage: $0 bundle|verify|install|licence|tenant|smoke|finish" >&2
    exit 2
    ;;
esac
