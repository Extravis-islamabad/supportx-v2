#!/usr/bin/env bash
# Refuse to push unless every named GHCR package exists and is private (WP-014c S2, D-038).
#
#   deploy/release/require_private.sh supportx-onprem-backend supportx-onprem-worker ...
#
# Runs before EVERY push in release.yml (coordinator's condition 2). Packages of a public
# repository are created public on their first push, and our images carry the repository as
# `org.opencontainers.image.source`, so a package that does not exist yet is refused too: the
# product owner creates each one private beforehand (docs/deployment.md, "Release pipeline").
# Anything but an exact "private" (public, internal, not found, no access, an API error) refuses.
# Needs GH_TOKEN with packages: read. A point-in-time check: the runbook's monthly check covers
# a later change of visibility (lane C).
set -euo pipefail

owner="Extravis-islamabad"  # fixed: no environment variable can point the check elsewhere
[ "$#" -gt 0 ] || { echo "require_private: no package named" >&2; exit 2; }
for package in "$@"; do
  case "$package" in
    supportx-onprem-*) ;;
    *) echo "require_private: $package is not a release package" >&2; exit 1 ;;
  esac
  visibility=$(gh api "/orgs/$owner/packages/container/$package" --jq .visibility 2>/dev/null) \
    || visibility="unknown (not found or no access)"
  if [ "$visibility" != "private" ]; then
    echo "require_private: refusing to push: $package is $visibility, not private" >&2
    exit 1
  fi
  echo "require_private: $package is private"
done
