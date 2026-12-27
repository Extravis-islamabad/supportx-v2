#!/usr/bin/env bash
# Service log lines printed into a CI job log or a CI artifact, warnings and errors only, redacted.
#
# The repository is public, so every job log and artifact is too (the coordinator, 12-11): a
# failure step never prints a service log whole, and never Keycloak's (it can echo client secrets
# and the test passwords). This keeps only lines that say warning, error, fatal, panic or a
# traceback, each cut to 400 characters, at most the last 200, and then REDACTS what could be a
# credential in them (lane C's review of #879): a URL's login and query string (an OAuth
# callback's `code` and `state`), `password|secret|token|code|key` values, `Bearer` tokens and
# JWTs. `--redact` redacts every line given, without the warnings filter (the sign-in lines).
#
# A traceback adds one summary line per exception in it (PLAT-flake-1: the first line of a
# worker_failed said nothing): its type and the frame it was raised in, as `file:line in function`.
# Never its message text or its source line, which can carry data (the repository is public).
#
#   deploy/scripts/ci-log-lines.sh api.log relay.log
#   docker logs --tail=500 nats 2>&1 | deploy/scripts/ci-log-lines.sh
#   grep -E 'auth/callback' api.log | deploy/scripts/ci-log-lines.sh --redact
set -uo pipefail

pattern='\[(warning|error|critical)[] ]|"level": ?"(warn|warning|error|critical|fatal)"|level=(warn|warning|error|fatal)|\b(WARN|WARNING|ERROR|FATAL|PANIC|CRITICAL)\b|\[(WRN|ERR|FTL)\]|Traceback|Exception'

# Perl (on every runner and developer machine): the same regexes everywhere. \x22 \x27 are quotes.
REDACT=$(cat <<'PERL'
s#(\b[a-z][a-z0-9+.-]*://)[^/\s@\x22\x27]+@#$1<redacted>@#gi;
s#\?[^\s\x22\x27<>]*#?<redacted>#g;
s#\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]+#$1 <redacted>#gi;
s#\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}(?:\.[A-Za-z0-9_-]*)?#<redacted-jwt>#g;
s#(\b(?:[A-Za-z0-9_]*(?:password|passwd|secret|token|api[_-]?key|credential)[A-Za-z0-9_]*|code|auth_code|state)\b[\x22\x27]?\s*[=:]\s*[\x22\x27]?)[^\s\x22\x27&,;}]+#$1<redacted>#gi;
PERL
)

redact() {
  perl -pe "$REDACT"
}

# Per traceback: `traceback: <Type> at <file>:<line> in <function>` for each exception in it (a
# chained one has several). The type is a dotted name only, the file is cut to its last three
# parts, the function a bare identifier: nothing else from the lines is printed.
tracebacks() {
  perl -ne '
    if (/^\s*File "([^"]+)", line (\d+), in ([A-Za-z_<>][\w<>]*)\s*$/) {
      my @parts = split m{/}, $1;
      my $file = join "/", @parts[($#parts > 1 ? $#parts - 2 : 0) .. $#parts];
      $frame = "$file:$2 in $3"; next;
    }
    if (defined $frame && /^([A-Za-z_][\w.]*)(?::|\s*$)/) {
      print "traceback: $1 at $frame\n"; undef $frame;
    }
  ' "$@" | tail -n 20
}

if [ "${1:-}" = "--redact" ]; then
  shift
  cut -c1-400 | tail -n 200 | redact
  exit 0
fi

if [ "$#" -gt 0 ]; then
  for file in "$@"; do
    [ -f "$file" ] || continue
    echo "== $file (warnings and errors)"
    grep -aE "$pattern" "$file" | cut -c1-400 | tail -n 200 | redact
    tracebacks "$file"
  done
else
  grep -aE "$pattern" | cut -c1-400 | tail -n 200 | redact
fi
exit 0
