# syntax=docker/dockerfile:1
# A small, non-root image: a uv-managed CPython and the locked virtual environment on a distroless
# runtime with no shell or package manager. See docs/IMAGE.md and docs/adr/005-build-the-image-once-and-promote-it.md.
# Both base images are pinned by digest; Dependabot updates the FROM lines.

FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979 AS builder
# The Python minor version; a contract test keeps it equal to .python-version. The patch release is the
# newest one the pinned uv knows, downloaded and checksum-verified by uv.
ARG PYTHON_VERSION=3.15
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_INSTALL_DIR=/opt/python \
    UV_PYTHON_PREFERENCE=only-managed \
    UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /build
RUN --mount=type=cache,target=/root/.cache/uv \
    uv python install "${PYTHON_VERSION}" \
    && cd /opt/python/cpython-*-linux-*-gnu \
    && rm -rf include share lib/pkgconfig lib/itcl* lib/tcl* lib/tk* lib/thread* lib/libtcl* \
        lib/python3*/test lib/python3*/idlelib lib/python3*/tkinter lib/python3*/turtledemo \
        lib/python3*/ensurepip lib/python3*/site-packages/pip* lib/python3*/lib-dynload/_tkinter*
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-dev --no-install-project --python "${PYTHON_VERSION}"
COPY pyproject.toml uv.lock ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable --python "${PYTHON_VERSION}"

FROM gcr.io/distroless/cc-debian13:latest@sha256:d3060f1f46d2e4b2e11b5dfc1244df4402ec9f3e3cc2ecca5eae6bd1ee76890a AS runtime
ARG APP_NAME=unknown
ARG APP_DESCRIPTION=unknown
ARG SOURCE_URL=unknown
ARG BUILD_VERSION=DEV-SNAPSHOT
ARG BUILD_SHA=unknown
ARG BUILD_DATE=unknown
LABEL org.opencontainers.image.title="${APP_NAME}" \
      org.opencontainers.image.description="${APP_DESCRIPTION}" \
      org.opencontainers.image.version="${BUILD_VERSION}" \
      org.opencontainers.image.revision="${BUILD_SHA}" \
      org.opencontainers.image.created="${BUILD_DATE}" \
      org.opencontainers.image.source="${SOURCE_URL}" \
      org.opencontainers.image.licenses="MIT"
ENV PATH=/opt/venv/bin:/usr/local/bin:/usr/bin:/bin \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=8080 \
    BUILD_VERSION=${BUILD_VERSION} \
    BUILD_SHA=${BUILD_SHA} \
    BUILD_DATE=${BUILD_DATE}
COPY --from=builder /opt/python /opt/python
COPY --from=builder /opt/venv /opt/venv
USER 65534:65534
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 CMD ["python", "-m", "app.probe"]
CMD ["python", "-m", "app"]
