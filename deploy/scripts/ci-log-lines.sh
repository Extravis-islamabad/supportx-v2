#!/usr/bin/env bash
# Warnings and errors only, from service logs printed into a CI job log.
#
# The repository is public, so every job log is too (the coordinator, 12-11): a failure step
# never prints a service log whole, and never Keycloak's (it can echo client secrets and the
# test passwords). This keeps only lines that say warning, error, fatal, panic or a traceback,
# each cut to 400 characters, at most the last 200. Reads the files given, else stdin.
#
#   deploy/scripts/ci-log-lines.sh api.log relay.log
#   docker logs --tail=500 nats 2>&1 | deploy/scripts/ci-log-lines.sh
set -uo pipefail

pattern='\[(warning|error|critical)[] ]|"level": ?"(warn|warning|error|critical|fatal)"|level=(warn|warning|error|fatal)|\b(WARN|WARNING|ERROR|FATAL|PANIC|CRITICAL)\b|\[(WRN|ERR|FTL)\]|Traceback|Exception'

if [ "$#" -gt 0 ]; then
  for file in "$@"; do
    [ -f "$file" ] || continue
    echo "== $file (warnings and errors)"
    grep -aE "$pattern" "$file" | cut -c1-400 | tail -n 200
  done
else
  grep -aE "$pattern" | cut -c1-400 | tail -n 200
fi
exit 0
