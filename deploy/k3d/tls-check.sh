#!/usr/bin/env bash
# REQ-SEC-039 AC1: the HTTPS entry point refuses TLS 1.1 and accepts TLS 1.2 (docs/deployment.md,
# "TLS"). Three handshakes with openssl s_client, each judged by its exit code and the TLS alert
# number, never by localised text:
#   1. TLS 1.1 only        -> refused with alert 70 (protocol_version)
#   2. TLS 1.2             -> handshake completes, TLSv1.2 negotiated
#   3. TLS 1.2, a cipher outside the list (RSA key exchange, CBC) -> refused with alert 40
#      (handshake_failure)
# A client that cannot offer TLS 1.1 at all (some OpenSSL/LibreSSL builds) proves nothing, so
# that case exits 2 ("inconclusive"), never 0.
#
#   bash deploy/k3d/tls-check.sh                      # k3d/k3s: Traefik's websecure, port-forwarded
#   bash deploy/k3d/tls-check.sh supportx.example.com:443 [server-name]   # any HTTPS endpoint
#
# With no target it port-forwards kube-system/svc/traefik:443 (the websecure entry point every
# HTTPS route uses). The dev profile serves no HTTPS route, but Traefik still completes the
# handshake there with its `default` TLS option and answers 404, which is all this test needs.
# Exit: 0 all three as expected, 1 a check failed, 2 inconclusive (no TLS 1.1 client here).
set -euo pipefail

TARGET="${1:-}"
SNI="${2:-${TLS_CHECK_SERVER_NAME:-supportx.localhost}}"
LOCAL_PORT="${TLS_CHECK_LOCAL_PORT:-18443}"
PF_PID=""

PF_LOG=""
cleanup() {
  [ -n "$PF_PID" ] && kill "$PF_PID" 2>/dev/null
  [ -n "$PF_LOG" ] && rm -f "$PF_LOG"
  true
}
trap cleanup EXIT

command -v openssl >/dev/null || { echo "tls-check: openssl is required" >&2; exit 2; }

if [ -z "$TARGET" ]; then
  PF_LOG="$(mktemp)"
  kubectl -n kube-system port-forward svc/traefik "$LOCAL_PORT:443" >"$PF_LOG" 2>&1 &
  PF_PID=$!
  for _ in $(seq 1 30); do
    grep -q "Forwarding from" "$PF_LOG" && break
    kill -0 "$PF_PID" 2>/dev/null || { cat "$PF_LOG" >&2; echo "tls-check: port-forward to Traefik failed" >&2; exit 1; }
    sleep 1
  done
  grep -q "Forwarding from" "$PF_LOG" || { cat "$PF_LOG" >&2; echo "tls-check: port-forward not ready" >&2; exit 1; }
  TARGET="127.0.0.1:$LOCAL_PORT"
fi
echo "tls-check: $TARGET (server name $SNI), $(openssl version)"

OUT=""
RC=0
handshake() {  # handshake <s_client flags...>: sets OUT (stdout+stderr) and RC
  set +e
  OUT="$(openssl s_client -connect "$TARGET" -servername "$SNI" "$@" </dev/null 2>&1)"
  RC=$?
  set -e
}
# The server's alert, by number (OpenSSL: "SSL alert number 70"; LibreSSL names it
# "alert protocol version", matched as a fallback).
alert_is() {  # alert_is <number> <name>
  grep -Eq "alert number $1([^0-9]|$)|alert $2" <<<"$OUT"
}
# The client refused locally before sending anything: no protocol or cipher it may offer.
local_refusal() {
  grep -Eqi "no protocols available|unsupported protocol|no cipher match|unknown option" <<<"$OUT" &&
    ! alert_is 70 "protocol version"
}

failed=0
inconclusive=0

echo "== 1. TLS 1.1 only must be refused (alert 70, protocol_version)"
# @SECLEVEL=0: OpenSSL 3 will not offer TLS 1.1 at its default level, which would make the
# refusal ours instead of the server's.
handshake -tls1_1 -cipher 'DEFAULT:@SECLEVEL=0'
if [ "$RC" -eq 0 ] && grep -q "TLSv1\.1" <<<"$OUT"; then
  echo "FAIL: the server accepted TLS 1.1"; failed=1
elif alert_is 70 "protocol version"; then
  echo "ok: refused with protocol_version (exit $RC)"
elif local_refusal; then
  echo "INCONCLUSIVE: this openssl cannot offer TLS 1.1 (exit $RC); run the check elsewhere"
  inconclusive=1
else
  echo "FAIL: no protocol_version alert (exit $RC)"; failed=1
fi
[ "$failed$inconclusive" = "00" ] || sed 's/^/    /' <<<"$OUT" | tail -n 15

echo "== 2. TLS 1.2 must be accepted"
handshake -tls1_2
if [ "$RC" -eq 0 ] && grep -Eq "Protocol *: *TLSv1\.2|, TLSv1\.2," <<<"$OUT"; then
  echo "ok: $(grep -Eo 'Cipher is [A-Z0-9_-]+' <<<"$OUT" | head -1)"
else
  echo "FAIL: TLS 1.2 handshake did not complete (exit $RC)"; failed=1
  sed 's/^/    /' <<<"$OUT" | tail -n 15
fi

echo "== 3. TLS 1.2 with a cipher outside the list (AES128-SHA) must be refused (alert 40)"
handshake -tls1_2 -cipher 'AES128-SHA:@SECLEVEL=0'
if [ "$RC" -eq 0 ] && ! alert_is 40 "handshake failure"; then
  echo "FAIL: the server accepted AES128-SHA"; failed=1
  sed 's/^/    /' <<<"$OUT" | tail -n 15
elif alert_is 40 "handshake failure"; then
  echo "ok: refused with handshake_failure (exit $RC)"
elif local_refusal; then
  echo "INCONCLUSIVE: this openssl cannot offer AES128-SHA (exit $RC)"; inconclusive=1
else
  echo "FAIL: no handshake_failure alert (exit $RC)"; failed=1
  sed 's/^/    /' <<<"$OUT" | tail -n 15
fi

if [ "$failed" -ne 0 ]; then
  echo "tls-check: FAILED"; exit 1
fi
if [ "$inconclusive" -ne 0 ]; then
  echo "tls-check: INCONCLUSIVE"; exit 2
fi
echo "tls-check: TLS 1.1 refused, TLS 1.2 accepted, weak cipher refused"
