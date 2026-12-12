#!/usr/bin/env bash
# Stage ONE architecture's offline bundle (WP-014c): the release's own layout, by construction.
#
#   deploy/release/stage_bundle.sh <root> <arch> <version> <refs file> <prereqs dir> <k3s dir> [<sbom dir>]
#
# release.yml calls it for each architecture after checking the prerequisite charts and the k3s
# files against deploy/release/third-party.lock.json; the CI rehearsal (lane A) calls the same
# script, with refs from a throwaway local registry, so the two layouts cannot drift (the
# coordinator, after lane A's trial 4: secrets.sh's sign-in-key.sh was missing from the bundle).
# Run from the repository root. Writes the manifest last (build_bundle.py); signing is the
# caller's. Every path the installer reads from the bundle is staged here
# (deploy/installer/tests/test_install.py checks it).
set -euo pipefail
root="$1" arch="$2" version="$3" refs="$4" prereqs="$5" k3s="$6" sbom="${7:-}"
mkdir -p "$root/images" "$root/charts/prereqs" "$root/sbom" "$root/installer" "$root/k3s"
python3 deploy/release/third_party_layout.py stage "$root" "$arch"
cp "$prereqs"/*.tgz "$root/charts/prereqs/"
python3 deploy/release/third_party_images.py prereqs-index > "$root/charts/prereqs/index.json"
cp "$k3s/"* "$root/k3s/"
while read -r ref; do
  name=${ref##*/}; name=${name%%@*}
  oras cp --recursive --to-oci-layout "$ref" "$root/images/oci:$name"
  if [ -n "$sbom" ]; then cp "$sbom/$name-$arch.cdx.json" "$root/sbom/"; fi
done < "$refs"
python3 deploy/release/image_values.py "$refs" > "$root/charts/values-images.yaml"
helm package deploy/helm/supportx --destination "$root/charts" > /dev/null
# The installer is one folder, run by path: every module, and the Secrets script with every
# script it runs beside itself.
cp deploy/installer/supportx-install deploy/installer/*.py "$root/installer/"
cp deploy/scripts/secrets.sh deploy/scripts/sign-in-key.sh "$root/installer/"
# k3s's Traefik with the Gateway API provider on (deployment.md, "Bundled Traefik"): init puts it
# in k3s's manifests folder; without it every route answers a bare 404 (lane A's trial 18).
cp deploy/k3d/traefik-config.yaml "$root/installer/traefik-config.yaml"
cp deploy/release/THIRD-PARTY-NOTICES "$root/THIRD-PARTY-NOTICES"
cp deploy/licence-core.lock "$root/"
python3 deploy/release/build_bundle.py "$root" "$version"
