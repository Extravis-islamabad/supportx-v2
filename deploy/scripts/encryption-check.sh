#!/usr/bin/env bash
# Encryption at rest of an installed release (REQ-SEC-039 AC3; docs/deployment.md, "Encryption at
# rest check"). A thin wrapper: the checks live in encryption-check.py (standard library only).
#
#   bash deploy/scripts/encryption-check.sh [--strict] [--json PATH] [--namespace NS] [--release R] [--no-job]
#
# Reports and exits 0 whatever it finds; it never refuses an install. --strict exits 1 on any
# "NOT encrypted". On a k3s appliance run it as root on the node, so it can see the disks under
# the local-path volumes. Needs kubectl and helm with access to the release.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
# On a developer machine through the backend's uv environment (Python 3.12); on an appliance
# host, which has no backend environment, the system python3 (3.11 or newer).
if command -v uv >/dev/null 2>&1 && [ -f "$ROOT/backend/pyproject.toml" ]; then
  exec uv run --quiet --project "$ROOT/backend" python "$HERE/encryption-check.py" "$@"
fi
exec python3 "$HERE/encryption-check.py" "$@"
