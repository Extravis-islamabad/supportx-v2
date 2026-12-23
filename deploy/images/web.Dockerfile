# syntax=docker/dockerfile:1.10
# SupportX web image (WP-014): the console at / and the portal at /portal/ as static files.
# Everything is same-origin (D-009): /api and /connection are routed to other services by the
# gateway, so the bundles need no runtime configuration.
# INTERNAL / DEV BUILD (D-038): not for customer distribution until the release pipeline (WP-014c).
ARG NODE_IMAGE=node:24.22.1-alpine3.24
# Mainline 1.31.7, pinned by digest: stable 1.30.6 carries six fixable HIGH/CRITICAL nginx CVEs
# (CVE-2026-113425, -118899, -121810, -123007, -123633, -123634) and no stable 1.30.7 image is
# published yet. 1.31.7 has none of them, and the image gate below passes on it.
# 2026-11-24: move back to the stable line once 1.30.7 or later is published. Checked at each
# Monday re-check (docs/PROGRESS.md, Open items).
ARG NGINX_IMAGE=nginxinc/nginx-unprivileged:1.31.7-alpine3.24@sha256:b5047b9b76845eac124358373c6852377c52e4b05834a47647e955dd91cb8f1e

FROM ${NODE_IMAGE} AS build
WORKDIR /src
RUN corepack enable
COPY frontend/ ./frontend/
COPY tsconfig.base.json .prettierrc.json ./
# The API types are generated, never committed (D-127): `make generated` before the build (CI
# and `make images` do). The build stays offline: nothing is generated or fetched here.
RUN test -f frontend/packages/api-client/src/schema.ts \
 || { echo "schema.ts missing: run make generated before building images (D-127)" >&2; exit 1; }
WORKDIR /src/frontend
RUN --mount=type=cache,target=/root/.local/share/pnpm/store \
    CI=true pnpm install --frozen-lockfile \
 && pnpm --filter @supportx/console --filter @supportx/portal build
# The mobile scanner's reader (Haider 12-21): the console serves its OWN copy of zxing-wasm's
# WebAssembly, never a CDN's (air-gapped installs). Exactly one emitted file, byte for byte the
# installed package's (deploy/sbom/web-bundled.cdx.json names its hash). `find`, not a glob: an
# unmatched glob would stay a literal word and the check would pass on nothing (lane B).
RUN set -eu; \
    wasm=$(find apps/console/dist -type f -name 'zxing_reader-*.wasm'); \
    count=$(printf '%s' "$wasm" | grep -c . || true); \
    [ "$count" -eq 1 ] || { echo "the console must emit exactly one zxing_reader wasm, found $count" >&2; exit 1; }; \
    own="$(readlink -f packages/ui/node_modules/zxing-wasm)/dist/reader/zxing_reader.wasm"; \
    [ "$(sha256sum "$wasm" | cut -d' ' -f1)" = "$(sha256sum "$own" | cut -d' ' -f1)" ] \
      || { echo "the emitted zxing_reader wasm is not the installed package's" >&2; exit 1; }

FROM ${NGINX_IMAGE} AS runtime
ARG VERSION=0.0.0-dev
ARG REVISION=unknown
LABEL org.opencontainers.image.title="supportx-web" \
      org.opencontainers.image.description="SupportX v2 console and portal (static). INTERNAL/DEV BUILD - not for customer distribution." \
      org.opencontainers.image.vendor="Extravis" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}" \
      org.opencontainers.image.source="https://github.com/Extravis-islamabad/supportx-v2" \
      org.opencontainers.image.licenses="LicenseRef-Extravis-Proprietary" \
      com.extravis.supportx.distribution="internal-dev-only"
# Security fixes published after the base image (e.g. brotli-libs CVE-2026-111497), then back to
# the unprivileged user below. The image gate fails on fixable HIGH/CRITICAL findings.
USER root
RUN apk upgrade --no-cache
COPY deploy/images/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /src/frontend/apps/console/dist /usr/share/nginx/html/
COPY --from=build /src/frontend/apps/portal/dist /usr/share/nginx/html/portal/
# The unprivileged base already runs as nginx (101); stated so scanners and readers see it.
USER 101
EXPOSE 8080
