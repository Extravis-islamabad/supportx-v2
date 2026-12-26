#!/usr/bin/env bash
# Waits until the console (:5173) and the portal (:5174) dev servers answer on 127.0.0.1, and the
# console on a tenant address, before a CI job starts Playwright (PLAT-e2e-1). Fails the step
# otherwise, printing what listens on the two ports and the servers' warnings, never a log whole.
#
# Why 127.0.0.1: Vite with no host binds to whatever `localhost` resolves to first, which is ::1
# alone on some machines (reproduced on macOS 12-23: [::1]:5999 listening, 127.0.0.1 refused).
# `localhost` still worked there, as curl, Chromium and Node try both families, but the Playwright
# container pins demo.localhost to 127.0.0.1 (playwright-in-image/run.sh), so the tenant-address
# journey got ECONNREFUSED 127.0.0.1:5173 in ~100 ms while every other spec passed (Stack smoke
# 51128979138 job 157894520717, #1050, 12-22; #1070, 12-23). The workflows start both servers
# with `--host 127.0.0.1`, and this probes the same address the container uses.
#
#   (cd frontend && nohup pnpm --filter @supportx/console dev --host 127.0.0.1 > ../console.log 2>&1 &)
#   (cd frontend && nohup pnpm --filter @supportx/portal dev --host 127.0.0.1 > ../portal.log 2>&1 &)
#   deploy/scripts/ci-vite-ready.sh
set -uo pipefail

ATTEMPTS="${CI_VITE_READY_ATTEMPTS:-60}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

probe() {
  curl -fsS --max-time 5 http://127.0.0.1:5173/api/v1/ready >/dev/null &&
    curl -fsS --max-time 5 http://127.0.0.1:5174/api/v1/ready >/dev/null &&
    # The tenant address the container uses, resolved the same way: 127.0.0.1 only.
    curl -fsS --max-time 5 --resolve demo.localhost:5173:127.0.0.1 \
      http://demo.localhost:5173/api/v1/ready >/dev/null
}

for _ in $(seq 1 "$ATTEMPTS"); do
  probe 2>/dev/null && { echo "console, portal and demo.localhost answer on 127.0.0.1"; exit 0; }
  sleep 2
done

echo "::error title=dev servers not ready::the console or the portal does not answer on 127.0.0.1 (or demo.localhost:5173)"
probe # once more, with curl's own error shown
echo "== listening on :5173 and :5174"
(ss -ltnH 2>/dev/null || netstat -an 2>/dev/null) | grep -E '[:.]517[34]\b' || echo "(nothing)"
for log in console.log portal.log; do
  [ -f "$log" ] || { echo "== $log: missing"; continue; }
  echo "== $log (Vite's address lines)"
  grep -E 'VITE v|Local:|Network:' "$log" | "$here/ci-log-lines.sh" --redact
done
"$here/ci-log-lines.sh" console.log portal.log
exit 1
