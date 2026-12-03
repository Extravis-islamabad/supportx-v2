#!/usr/bin/env bash
# The sign-in address job's key pair (D-190, #579 part 2; lane C's rules), in a directory:
#
#   sign-in-key.sh DIR                  make the first pair (refused if one exists)
#   sign-in-key.sh DIR --import FILE    use an operator's own P-256 private key (PEM) instead
#   sign-in-key.sh DIR --rotate         step 1: a new key, staged; its public half ADDED to the JWKS
#   sign-in-key.sh DIR --switch         step 2: the staged key becomes the job's key
#   sign-in-key.sh DIR --retire         step 3: the JWKS keeps only the job's current key
#
# DIR holds private-key.pem (the job's; 0600), next-key.pem (staged during a rotation; 0600) and
# jwks.json (public keys only, each with its RFC 7638 thumbprint as kid). Each rotation step is
# safe alone: the JWKS never loses the key the job signs with, so a re-run can't lock it out.
# Never prints a private key: stdout is the public JWKS only. Needs openssl and python3 (standard
# library). deploy/scripts/secrets.sh calls it; backend/tests/test_sign_in_key_script.py tests it.
set -euo pipefail
umask 077

DIR="${1:?usage: sign-in-key.sh DIR [--import FILE|--rotate|--switch|--retire]}"
STEP="${2:-}"
KEY="$DIR/private-key.pem"
NEXT="$DIR/next-key.pem"
JWKS="$DIR/jwks.json"
mkdir -p "$DIR"

new_key() {  # a fresh P-256 private key, PKCS#8 PEM, into $1 (0600)
  openssl ecparam -name prime256v1 -genkey -noout 2>/dev/null |
    openssl pkcs8 -topk8 -nocrypt -out "$1" 2>/dev/null
  chmod 600 "$1"
}

public_jwk() {  # the public JWK of private key $1 (x, y from the uncompressed point)
  openssl ec -in "$1" -pubout -outform DER 2>/dev/null | tail -c 64 | python3 -c '
import base64, hashlib, json, sys
point = sys.stdin.buffer.read()
b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
core = {"crv": "P-256", "kty": "EC", "x": b64(point[:32]), "y": b64(point[32:])}
kid = b64(hashlib.sha256(json.dumps(core, sort_keys=True, separators=(",", ":")).encode()).digest())
print(json.dumps({**core, "kid": kid, "alg": "ES256", "use": "sig"}, sort_keys=True))'
}

write_jwks() {  # jwks.json from the JWKs given as arguments (duplicates by kid dropped)
  python3 -c '
import json, sys
seen, keys = set(), []
for raw in sys.argv[1:]:
    key = json.loads(raw)
    if key["kid"] not in seen:
        seen.add(key["kid"])
        keys.append(key)
print(json.dumps({"keys": keys}, sort_keys=True))' "$@" >"$JWKS"
}

add_to_jwks() {  # jwks.json plus the JWK given (bash 3.2 friendly: no arrays)
  python3 -c '
import json, sys
path, new = sys.argv[1], json.loads(sys.argv[2])
keys = json.load(open(path))["keys"]
if new["kid"] not in {k["kid"] for k in keys}:
    keys.append(new)
json.dump({"keys": keys}, open(path, "w"), sort_keys=True)' "$JWKS" "$1"
}

case "$STEP" in
  "" | --import)
    if [ -e "$KEY" ]; then
      echo "sign-in key: a key already exists in $DIR; use --rotate to add one" >&2
      exit 3
    fi
    if [ "$STEP" = --import ]; then
      source_key="${3:?--import needs a PEM file}"
      openssl pkcs8 -topk8 -nocrypt -in "$source_key" -out "$KEY" 2>/dev/null
      chmod 600 "$KEY"
      openssl ec -in "$KEY" -noout -text 2>/dev/null | grep -q 'prime256v1' ||
        { rm -f "$KEY"; echo "sign-in key: the imported key must be EC P-256" >&2; exit 4; }
    else
      new_key "$KEY"
    fi
    write_jwks "$(public_jwk "$KEY")"
    ;;
  --rotate)
    [ -e "$KEY" ] || { echo "sign-in key: nothing to rotate in $DIR" >&2; exit 3; }
    [ -e "$NEXT" ] && { echo "sign-in key: a rotation is already staged; --switch it first" >&2; exit 3; }
    new_key "$NEXT"
    add_to_jwks "$(public_jwk "$NEXT")"
    ;;
  --switch)
    [ -e "$NEXT" ] || { echo "sign-in key: no staged key; --rotate first" >&2; exit 3; }
    mv "$NEXT" "$KEY"
    ;;
  --retire)
    [ -e "$NEXT" ] && { echo "sign-in key: a staged key isn't switched in yet" >&2; exit 3; }
    write_jwks "$(public_jwk "$KEY")"
    ;;
  *)
    echo "sign-in key: unknown step $STEP" >&2
    exit 2
    ;;
esac
cat "$JWKS"
