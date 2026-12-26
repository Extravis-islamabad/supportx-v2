# syntax=docker/dockerfile:1.10
# SupportX backend image (WP-014): one image, several roles chosen by the command:
#   api        uvicorn app.main:create_app --factory          (Core API + BFF, D-009)
#   relay      python -m workers.outbox_relay
#   consumers  python -m workers.consumers
#   fanout     python -m workers.realtime_fanout
#   migrate    python -m tooling.db_bootstrap ... && alembic upgrade head   (Helm hook Job)
#
# Targets: `runtime` (the default, last stage) is the API and every worker; `worker` adds Pango and
# the `pdf` dependency group (WeasyPrint) for report PDFs and runs the consumers worker; `worker-test`
# adds the test tools to `worker` so CI runs the PDF tests in the real production setup. WeasyPrint
# is never in the API image (D-100 D8).
#
# INTERNAL / DEV BUILD (D-038, decision D8): plain CPython, source included. It must never be
# given to a customer; customer bundles require the Nuitka-compiled build (ADR-009, WP-013).
# Pinned by digest (the tag moves when Docker Hub rebuilds the slim image). Refresh it when the
# slim image is rebuilt: `docker buildx imagetools inspect python:3.12.15-slim-trixie`.
ARG PYTHON_IMAGE=python:3.12.15-slim-trixie@sha256:a0f57064cbdcd6285fa45f51237ab0b35ea8ebaed06a1f5973e89e19dfb86704
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.12.19

FROM ${UV_IMAGE} AS uv

# WP-014c S2: the pinned licence core wheel, only in release builds (the release workflow passes
# `--build-context licence=<dir>`); empty otherwise, so public and dev images have no core.
FROM scratch AS licence

FROM ${PYTHON_IMAGE} AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /app
# Dependencies first: this layer is reused until the lockfile changes.
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project

FROM build AS build-pdf
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --group pdf --no-install-project

FROM build AS build-pdf-test
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --group pdf --no-install-project

# Report PDFs (D-100 D8): Pango/HarfBuzz for WeasyPrint; fonts are bundled with the app, not installed.
FROM ${PYTHON_IMAGE} AS worker
ARG VERSION=0.0.0-dev
ARG REVISION=unknown
LABEL org.opencontainers.image.title="supportx-worker" \
      org.opencontainers.image.description="SupportX v2 consumers worker with PDF rendering. INTERNAL/DEV BUILD - not for customer distribution (Nuitka build required, ADR-009)." \
      org.opencontainers.image.vendor="Extravis" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}" \
      org.opencontainers.image.source="https://github.com/Extravis-islamabad/supportx-v2" \
      org.opencontainers.image.licenses="LicenseRef-Extravis-Proprietary" \
      com.extravis.supportx.distribution="internal-dev-only"
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SUPPORTX_DISTRIBUTION=internal-dev-only
# Debian security fixes published after the base image (e.g. apt CVE-2026-109518), as the web
# image does with apk: the image gate fails on fixable HIGH/CRITICAL findings.
RUN apt-get update \
 && apt-get -y upgrade --no-install-recommends \
 && apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system --gid 10001 supportx \
 && useradd --system --uid 10001 --gid supportx --home-dir /app --shell /usr/sbin/nologin supportx
WORKDIR /app
COPY --from=build-pdf /opt/venv /opt/venv
# The licence core (WP-014c S2): installed only when the release build passes the pinned wheel,
# checked against deploy/licence-core.lock; nothing happens in public and dev builds.
COPY --chown=root:root deploy/licence-core.lock deploy/release/install_licence_core.py /opt/supportx/
COPY --from=licence / /tmp/licence/
RUN /opt/venv/bin/python /opt/supportx/install_licence_core.py /tmp/licence \
      /opt/supportx/licence-core.lock \
      "$(/opt/venv/bin/python -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')" \
 && rm -rf /tmp/licence
COPY --chown=root:root backend/alembic.ini ./
COPY --chown=root:root backend/app ./app
COPY --chown=root:root backend/workers ./workers
COPY --chown=root:root backend/migrations ./migrations
COPY --chown=root:root backend/tooling ./tooling
# The label dictionary is generated, never committed (D-127): `make generated` before the build.
RUN test -f app/shared/labels/resources.json -a -f app/shared/labels/tokens.json \
 || { echo "resources.json or tokens.json missing: run make generated before building images (D-127)" >&2; exit 1; }
ARG RELEASE_DATE=
RUN if [ -n "$RELEASE_DATE" ]; then \
      printf '%s\n' "$RELEASE_DATE" | grep -Eq '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' \
      && sed -i "s/^RELEASE_DATE: str | None = None$/RELEASE_DATE: str | None = \"$RELEASE_DATE\"/" app/build_info.py \
      && grep -q "^RELEASE_DATE: str | None = \"$RELEASE_DATE\"$" app/build_info.py; \
    fi
# The on-prem bundle build only (WP-014c, ADR-057): the installation always reads its signed
# licence file. A build constant in app/build_info.py, never an environment variable.
ARG LICENCE_FILE_REQUIRED=
RUN if [ "$LICENCE_FILE_REQUIRED" = "1" ]; then \
      sed -i "s/^LICENCE_FILE_REQUIRED: bool = False$/LICENCE_FILE_REQUIRED: bool = True/" app/build_info.py \
      && grep -q "^LICENCE_FILE_REQUIRED: bool = True$" app/build_info.py; \
    elif [ -n "$LICENCE_FILE_REQUIRED" ]; then echo "LICENCE_FILE_REQUIRED must be 1 or empty" >&2; exit 1; \
    fi
RUN python -m compileall -q app workers migrations tooling
USER 10001:10001
EXPOSE 9464
CMD ["python", "-m", "workers.consumers"]

# CI only: the worker image plus pytest, to prove PDFs render in the image that ships them.
FROM worker AS worker-test
USER root
COPY --from=build-pdf-test /opt/venv /opt/venv
COPY --chown=root:root backend/pyproject.toml ./
USER 10001:10001
ENV SUPPORTX_REQUIRE_PDF_TESTS=1
# Exactly the PDF test files, never whole folders: pytest imports every module it collects, and
# the image has no backend/conftest.py or top-level tests/ (nightly run 42993721634). The list
# is held to every `pytest.mark.pdf` file by tests/test_pdf_image_tests.py.
CMD ["python", "-m", "pytest", "-m", "pdf", "--no-cov", "-p", "no:cacheprovider", "-q", "app/modules/analytics/tests/test_report_pdf.py", "app/shared/tests/test_pdf.py", "app/modules/assets/tests/test_labels_pdf.py"]

FROM ${PYTHON_IMAGE} AS runtime
ARG VERSION=0.0.0-dev
ARG REVISION=unknown
# The release's date (YYYY-MM-DD), set by the release pipeline (WP-014c). Written into
# app/build_info.py below, never an environment variable (an operator could override that, lane
# C's #833 review): the licence's maintenance_until is held against it. Empty in dev images.
ARG RELEASE_DATE=
LABEL org.opencontainers.image.title="supportx-backend" \
      org.opencontainers.image.description="SupportX v2 API and workers. INTERNAL/DEV BUILD - not for customer distribution (Nuitka build required, ADR-009)." \
      org.opencontainers.image.vendor="Extravis" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}" \
      org.opencontainers.image.source="https://github.com/Extravis-islamabad/supportx-v2" \
      org.opencontainers.image.licenses="LicenseRef-Extravis-Proprietary" \
      com.extravis.supportx.distribution="internal-dev-only"
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SUPPORTX_DISTRIBUTION=internal-dev-only
# Debian security fixes published after the base image (e.g. apt CVE-2026-109518), as the web
# image does with apk: the image gate fails on fixable HIGH/CRITICAL findings.
RUN apt-get update \
 && apt-get -y upgrade --no-install-recommends \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system --gid 10001 supportx \
 && useradd --system --uid 10001 --gid supportx --home-dir /app --shell /usr/sbin/nologin supportx
WORKDIR /app
COPY --from=build /opt/venv /opt/venv
# The licence core (WP-014c S2): installed only when the release build passes the pinned wheel,
# checked against deploy/licence-core.lock; nothing happens in public and dev builds.
COPY --chown=root:root deploy/licence-core.lock deploy/release/install_licence_core.py /opt/supportx/
COPY --from=licence / /tmp/licence/
RUN /opt/venv/bin/python /opt/supportx/install_licence_core.py /tmp/licence \
      /opt/supportx/licence-core.lock \
      "$(/opt/venv/bin/python -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')" \
 && rm -rf /tmp/licence
COPY --chown=root:root backend/alembic.ini ./
COPY --chown=root:root backend/app ./app
COPY --chown=root:root backend/workers ./workers
COPY --chown=root:root backend/migrations ./migrations
COPY --chown=root:root backend/tooling ./tooling
# Keycloak's breached-password list (REQ-SEC-005, D-089 D2): 456 KB, too big for the Helm release
# (a release is one Secret, at most 1 MiB), so it ships here and the Keycloak pod copies it in.
COPY --chown=root:root deploy/helm/supportx/files/keycloak/password-blacklists/supportx-breached.txt /opt/supportx/keycloak/password-blacklists/
# The label dictionary is generated, never committed (D-127): `make generated` before the build.
RUN test -f app/shared/labels/resources.json -a -f app/shared/labels/tokens.json \
 || { echo "resources.json or tokens.json missing: run make generated before building images (D-127)" >&2; exit 1; }
# Byte-compile at build time: the root filesystem is read-only at run time.
RUN if [ -n "$RELEASE_DATE" ]; then \
      printf '%s\n' "$RELEASE_DATE" | grep -Eq '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' \
      && sed -i "s/^RELEASE_DATE: str | None = None$/RELEASE_DATE: str | None = \"$RELEASE_DATE\"/" app/build_info.py \
      && grep -q "^RELEASE_DATE: str | None = \"$RELEASE_DATE\"$" app/build_info.py; \
    fi
# The on-prem bundle build only (WP-014c, ADR-057): the installation always reads its signed
# licence file. A build constant in app/build_info.py, never an environment variable.
ARG LICENCE_FILE_REQUIRED=
RUN if [ "$LICENCE_FILE_REQUIRED" = "1" ]; then \
      sed -i "s/^LICENCE_FILE_REQUIRED: bool = False$/LICENCE_FILE_REQUIRED: bool = True/" app/build_info.py \
      && grep -q "^LICENCE_FILE_REQUIRED: bool = True$" app/build_info.py; \
    elif [ -n "$LICENCE_FILE_REQUIRED" ]; then echo "LICENCE_FILE_REQUIRED must be 1 or empty" >&2; exit 1; \
    fi
RUN python -m compileall -q app workers migrations tooling
USER 10001:10001
EXPOSE 8000 9464
# --proxy-headers trusts X-Forwarded-For only from FORWARDED_ALLOW_IPS (the chart sets it to the
# gateway's network): never "*", which let any client choose its own address (rate limits, audit).
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--no-server-header"]
