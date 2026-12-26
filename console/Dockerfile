# SquadOps Console — Multi-stage build
# Fetches Continuum shell at pinned ref, builds SvelteKit shell + plugin UIs,
# then assembles a Python runtime image serving everything.

# ── Stage 0: Fetch Continuum source ──────────────────────────────────────────
FROM alpine/git:latest AS continuum-source

ARG CONTINUUM_GIT_URL
ARG CONTINUUM_REF

RUN set -e && \
    git init /continuum && \
    cd /continuum && \
    git remote add origin "${CONTINUUM_GIT_URL}" && \
    echo "Fetching ref: ${CONTINUUM_REF}" && \
    git fetch --depth 1 origin "${CONTINUUM_REF}" && \
    git checkout FETCH_HEAD && \
    echo "Resolved ${CONTINUUM_REF} → $(git rev-parse HEAD)" && \
    git rev-parse HEAD > /continuum/.resolved_sha

# ── Stage 1: Build SvelteKit shell ───────────────────────────────────────────
# Both Node stages build on the evaluator's base, by release and digest: node:20-slim was a moving tag on a
# release past its end of life (#3631). test_console_image.py keeps the stages and CI's plugin build on it.
FROM node:24.24.0-bookworm-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8 AS shell-builder

COPY --from=continuum-source /continuum/web /build/web
WORKDIR /build/web
RUN --mount=type=cache,target=/root/.npm npm ci && npm run build

# ── Stage 2: Build plugin UIs ────────────────────────────────────────────────
FROM node:24.24.0-bookworm-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8 AS plugin-builder

# Copy all plugin UI directories
COPY console/continuum-plugins/ /plugins-src/

WORKDIR /plugins-src
RUN --mount=type=cache,target=/root/.npm \
    set -e && \
    for plugin_dir in squadops.*/ui; do \
        if [ -d "${plugin_dir}" ]; then \
            echo "Building plugin UI: ${plugin_dir}" && \
            cd "/plugins-src/${plugin_dir}" && \
            npm ci && \
            npm run build && \
            cd /plugins-src; \
        fi; \
    done

# ── Stage 3: Python runtime ─────────────────────────────────────────────────
FROM python:3.12-slim AS runtime

WORKDIR /app

# Install Continuum Python package (pinned, immutable)
COPY --from=continuum-source /continuum /tmp/continuum
RUN --mount=type=cache,target=/root/.cache/pip pip install /tmp/continuum && rm -rf /tmp/continuum

# Install console application dependencies
COPY console/app/requirements.txt ./requirements.txt
RUN --mount=type=cache,target=/root/.cache/pip pip install -r requirements.txt

# Copy console application code
COPY console/app/main.py ./main.py
COPY console/app/auth_bff.py ./auth_bff.py
COPY console/app/session_store.py ./session_store.py

# Copy built SvelteKit shell and inject config.js loader
COPY --from=shell-builder /build/web/build ./web/build/
RUN sed -i 's|</head>|<script src="/config.js"></script></head>|' ./web/build/index.html

# Copy plugin Python code + built UIs
# Each plugin gets: __init__.py, plugin.toml, and dist/ (built JS)
COPY console/continuum-plugins/ /tmp/plugins-src/
COPY --from=plugin-builder /plugins-src/ /tmp/plugins-built/

RUN set -e && \
    mkdir -p ./plugins && \
    for plugin_dir in /tmp/plugins-src/squadops.*/; do \
        plugin_name=$(basename "${plugin_dir}") && \
        mkdir -p "./plugins/${plugin_name}" && \
        # Copy Python code and manifest
        cp -r "${plugin_dir}__init__.py" "./plugins/${plugin_name}/" 2>/dev/null || true && \
        cp -r "${plugin_dir}plugin.toml" "./plugins/${plugin_name}/" 2>/dev/null || true && \
        # Copy built dist from plugin-builder stage
        if [ -d "/tmp/plugins-built/${plugin_name}/dist" ]; then \
            cp -r "/tmp/plugins-built/${plugin_name}/dist" "./plugins/${plugin_name}/"; \
        fi; \
    done && \
    rm -rf /tmp/plugins-src /tmp/plugins-built

# The commit the image was built from (#80's source hash, `-dirty` from a modified tree), readable
# with `docker inspect` as the other images' is (#3532). Last, so that a new commit rebuilds none of
# the layers above. The deploy script passes it: the compose file's build has no such argument.
ARG SOURCE_HASH=unknown
LABEL org.opencontainers.image.revision="${SOURCE_HASH}"

EXPOSE 4040

HEALTHCHECK --interval=30s --timeout=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:4040/health')"

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "4040"]
