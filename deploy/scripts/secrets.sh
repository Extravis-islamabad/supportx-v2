#!/usr/bin/env bash
# Create the Kubernetes Secrets the supportx chart expects, with fresh random values (WP-014).
#
#   deploy/scripts/secrets.sh [namespace]      (default namespace: supportx)
#
# Never overwrites: an existing Secret is left exactly as it is, because its passwords are already
# inside the databases (CLAUDE.md rule h). Values are hex, so they are safe inside URLs. Nothing is
# printed or written to disk. Used by `make deploy-dev`, CI and, until the installer exists
# (WP-014c), single-node evaluation installs.
#
# No value is ever on a command line: every process's argv is readable by every user on the server
# (ps, /proc/<pid>/cmdline). Values are made by shell builtins and command substitutions, travel to
# kubectl on stdin as a manifest or a merge patch, and the trace stays off even under `bash -x`.
# Needs a kubectl with `patch --patch-file` (the bundle's k3s v1.36.5 has it).
{ set +x; } 2>/dev/null
set -euo pipefail

NAMESPACE="supportx"
SIGN_IN_KEY_STEP=""  # --rotate-sign-in-key | --switch-sign-in-key | --retire-sign-in-key
SIGN_IN_KEY_IMPORT=""  # --sign-in-key-file FILE: bring your own P-256 private key
while [ $# -gt 0 ]; do
  case "$1" in
    --rotate-sign-in-key) SIGN_IN_KEY_STEP=--rotate ;;
    --switch-sign-in-key) SIGN_IN_KEY_STEP=--switch ;;
    --retire-sign-in-key) SIGN_IN_KEY_STEP=--retire ;;
    --sign-in-key-file) SIGN_IN_KEY_IMPORT="${2:?--sign-in-key-file needs a file}"; shift ;;
    -*) echo "secrets.sh: unknown option $1" >&2; exit 2 ;;
    *) NAMESPACE="$1" ;;
  esac
  shift
done
APP_SECRET="supportx-app"
KEYCLOAK_DB_SECRET="supportx-db-keycloak"
# The sign-in address job's Keycloak account (D-190): signed-JWT client auth, no shared secret.
# Its PRIVATE key is its own Secret, mounted into that job alone (signInAddresses.secret); its
# PUBLIC JWKS is a ConfigMap the realm Job reads (signInAddresses.jwks). Made here, by the operator
# before install, as every other platform secret (helm template, GitOps and air-gapped work).
ADDRESSES_SECRET="supportx-sign-in-addresses"
ADDRESSES_JWKS="supportx-sign-in-addresses-jwks"
# The HA SeaweedFS filers' database role (D-166, objectStorage.seaweedfs.ha): created everywhere,
# read only with that on. CloudNativePG's managed role takes its password from it.
FILER_DB_SECRET="supportx-db-seaweedfs-filer"

rand() { openssl rand -hex "${1:-32}"; }
# Audit anchor-signing key (WP-018, ADR-027): "<key id>:<base64 32-byte Ed25519 seed>".
signing_key() { printf 'k%s:%s' "$(date -u +%Y%m%d)" "$(openssl rand -base64 32)"; }
# Files key ring (WP-022, ADR-028): "<key id>:<base64 32 random bytes>". Back it up with the other
# secrets: losing it loses every stored file (docs/architecture/files.md).
files_keys() { printf 'k%s:%s' "$(date -u +%Y%m%d)" "$(openssl rand -base64 32)"; }
# SeaweedFS S3 identity (WP-018): the access key pair the app uses, as SeaweedFS's s3.json.
s3_config() {
  printf '{"identities":[{"name":"supportx","credentials":[{"accessKey":"%s","secretKey":"%s"}],"actions":["Admin","Read","Write","List","Tagging"]}]}' "$1" "$2"
}

# Reads `key<TAB>value` lines on stdin. secret_json NAME [TYPE] prints a whole Secret; with
# --patch it prints a merge patch of its stringData only. kubectl encodes stringData itself.
secret_json() {
  python3 -c '
import json, sys
args = sys.argv[1:]
data = {}
for line in sys.stdin.read().splitlines():
    key, sep, value = line.partition("\t")
    if not sep or not key or not value:
        sys.exit("secrets.sh: a key without a value")
    data[key] = value
if args[0] == "--patch":
    print(json.dumps({"stringData": data}))
else:
    print(json.dumps({"apiVersion": "v1", "kind": "Secret", "metadata": {"name": args[0]},
                      "type": args[1], "stringData": data}))
' "$@"
}
# create_secret NAME [TYPE] < key/value lines
create_secret() {
  secret_json "$1" "${2:-Opaque}" | kubectl -n "$NAMESPACE" create -f - >/dev/null
}

kubectl get namespace "$NAMESPACE" >/dev/null 2>&1 || kubectl create namespace "$NAMESPACE" >/dev/null

S3_ACCESS="$(rand 12)"
S3_SECRET="$(rand 24)"

if kubectl -n "$NAMESPACE" get secret "$APP_SECRET" >/dev/null 2>&1; then
  # Existing values are never changed. Keys added by later work packages are filled in once.
  add_missing() {
    if [ -z "$(kubectl -n "$NAMESPACE" get secret "$APP_SECRET" -o "jsonpath={.data.$1}")" ]; then
      printf '%s\t%s\n' "$1" "$2" | secret_json --patch |
        kubectl -n "$NAMESPACE" patch secret "$APP_SECRET" --type merge --patch-file /dev/stdin >/dev/null
      echo "secret $NAMESPACE/$APP_SECRET: added $1"
    fi
  }
  if [ -z "$(kubectl -n "$NAMESPACE" get secret "$APP_SECRET" -o 'jsonpath={.data.s3-access-key}')" ]; then
    add_missing s3-access-key "$S3_ACCESS"
    add_missing s3-secret-key "$S3_SECRET"
    add_missing seaweedfs-s3-config "$(s3_config "$S3_ACCESS" "$S3_SECRET")"
  fi
  add_missing audit-signing-key "$(signing_key)"
  add_missing files-keys "$(files_keys)"
  add_missing keycloak-identity-secret "$(rand 24)"
  add_missing keycloak-realm-secret "$(rand 24)"
  add_missing keycloak-events-client-secret "$(rand 24)"  # supportx-events (view-events only)
  add_missing keycloak-federation-secret "$(rand 24)"  # used only with directory.ldap.enabled
  add_missing temporal-db-password "$(rand 24)"  # used only with temporal.bundled.enabled
  # API keys' own HMAC key (audit row 26). Keys made before it move to it on their next call
  # while session-secret stays (docs/api/keys.md).
  add_missing api-key-secret "$(rand 32)"
  add_missing addresses-db-password "$(rand 24)"  # the sign-in address job's own role (D-190)
  add_missing platform-audit-writer-db-password "$(rand 24)"  # the realm Job's (ADR-054)
  echo "secret $NAMESPACE/$APP_SECRET exists: existing values left unchanged"
else
  {
    printf 'app-db-password\t%s\n' "$(rand 24)"
    printf 'migrator-db-password\t%s\n' "$(rand 24)"
    printf 'relay-db-password\t%s\n' "$(rand 24)"
    printf 'session-secret\t%s\n' "$(rand 32)"
    printf 'api-key-secret\t%s\n' "$(rand 32)"
    printf 'addresses-db-password\t%s\n' "$(rand 24)"
    printf 'platform-audit-writer-db-password\t%s\n' "$(rand 24)"
    printf 'centrifugo-token-secret\t%s\n' "$(rand 32)"
    printf 'centrifugo-api-key\t%s\n' "$(rand 24)"
    printf 'oidc-console-secret\t%s\n' "$(rand 24)"
    printf 'oidc-portal-secret\t%s\n' "$(rand 24)"
    printf 'keycloak-admin-password\t%s\n' "$(rand 16)"
    printf 'keycloak-identity-secret\t%s\n' "$(rand 24)"
    printf 'keycloak-realm-secret\t%s\n' "$(rand 24)"
    printf 'keycloak-events-client-secret\t%s\n' "$(rand 24)"
    printf 'keycloak-federation-secret\t%s\n' "$(rand 24)"
    printf 'temporal-db-password\t%s\n' "$(rand 24)"
    printf 'nats-password\t%s\n' "$(rand 24)"
    printf 'valkey-password\t%s\n' "$(rand 24)"
    printf 's3-access-key\t%s\n' "$S3_ACCESS"
    printf 's3-secret-key\t%s\n' "$S3_SECRET"
    printf 'seaweedfs-s3-config\t%s\n' "$(s3_config "$S3_ACCESS" "$S3_SECRET")"
    printf 'audit-signing-key\t%s\n' "$(signing_key)"
    printf 'files-keys\t%s\n' "$(files_keys)"
  } | create_secret "$APP_SECRET"
  echo "secret $NAMESPACE/$APP_SECRET created"
fi

if kubectl -n "$NAMESPACE" get secret "$KEYCLOAK_DB_SECRET" >/dev/null 2>&1; then
  echo "secret $NAMESPACE/$KEYCLOAK_DB_SECRET exists: left unchanged"
else
  printf 'username\tkeycloak\npassword\t%s\n' "$(rand 24)" | create_secret "$KEYCLOAK_DB_SECRET" kubernetes.io/basic-auth
  echo "secret $NAMESPACE/$KEYCLOAK_DB_SECRET created"
fi

if kubectl -n "$NAMESPACE" get secret "$FILER_DB_SECRET" >/dev/null 2>&1; then
  echo "secret $NAMESPACE/$FILER_DB_SECRET exists: left unchanged"
else
  printf 'username\tseaweedfs_filer\npassword\t%s\n' "$(rand 24)" | create_secret "$FILER_DB_SECRET" kubernetes.io/basic-auth
  echo "secret $NAMESPACE/$FILER_DB_SECRET created"
fi

# The key pair (deploy/scripts/sign-in-key.sh): never regenerated without a rotation step, and a
# rotation only ever adds a key to the JWKS first, so a re-run can't lock the job out.
KEYDIR="$(umask 077; mktemp -d)"
trap 'rm -rf "$KEYDIR"' EXIT
apply_sign_in_key() {
  kubectl -n "$NAMESPACE" create secret generic "$ADDRESSES_SECRET" \
    --from-file=private-key.pem="$KEYDIR/private-key.pem" \
    $( [ -e "$KEYDIR/next-key.pem" ] && printf -- '--from-file=next-key.pem=%s' "$KEYDIR/next-key.pem" ) \
    --dry-run=client -o yaml | kubectl apply -f - >/dev/null
  kubectl -n "$NAMESPACE" create configmap "$ADDRESSES_JWKS" --from-file=jwks.json="$KEYDIR/jwks.json" \
    --dry-run=client -o yaml | kubectl apply -f - >/dev/null
}
if kubectl -n "$NAMESPACE" get secret "$ADDRESSES_SECRET" >/dev/null 2>&1; then
  if [ -z "$SIGN_IN_KEY_STEP" ]; then
    echo "secret $NAMESPACE/$ADDRESSES_SECRET exists: left unchanged (rotate with --rotate-sign-in-key)"
  else
    kubectl -n "$NAMESPACE" get secret "$ADDRESSES_SECRET" -o jsonpath='{.data.private-key\.pem}' |
      base64 -d >"$KEYDIR/private-key.pem"
    next="$(kubectl -n "$NAMESPACE" get secret "$ADDRESSES_SECRET" -o jsonpath='{.data.next-key\.pem}')"
    [ -n "$next" ] && printf '%s' "$next" | base64 -d >"$KEYDIR/next-key.pem"
    kubectl -n "$NAMESPACE" get configmap "$ADDRESSES_JWKS" -o jsonpath='{.data.jwks\.json}' >"$KEYDIR/jwks.json"
    bash "$(dirname "$0")/sign-in-key.sh" "$KEYDIR" "$SIGN_IN_KEY_STEP" >/dev/null
    apply_sign_in_key
    echo "sign-in key: $SIGN_IN_KEY_STEP done; run a Helm upgrade so the realm Job registers the JWKS"
  fi
else
  if [ -n "$SIGN_IN_KEY_IMPORT" ]; then
    bash "$(dirname "$0")/sign-in-key.sh" "$KEYDIR" --import "$SIGN_IN_KEY_IMPORT" >/dev/null
  else
    bash "$(dirname "$0")/sign-in-key.sh" "$KEYDIR" >/dev/null
  fi
  apply_sign_in_key
  echo "secret $NAMESPACE/$ADDRESSES_SECRET and configmap $NAMESPACE/$ADDRESSES_JWKS created"
fi
