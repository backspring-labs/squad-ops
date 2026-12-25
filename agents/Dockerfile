# SquadOps Agent Container
#
# Unified Dockerfile for all agent roles using ports & adapters architecture.
# Role is specified via AGENT_ROLE build arg.
#
# Stage 1: Validate build configuration
# Stage 2: Runtime image with installed squadops package
#
# Usage:
#   docker build --build-arg AGENT_ROLE=lead -t squadops-lead -f agents/Dockerfile .
#   docker build --build-arg AGENT_ROLE=dev -t squadops-dev -f agents/Dockerfile .
#

# The one Node a product is built, tested and judged on (#3631), by release and digest: the evaluator's
# base and the console's (tests/unit/architecture/test_one_node.py keeps them equal). A role takes it
# by naming `node` in its pinned-tools.txt.
FROM node:24.24.0-bookworm-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8 AS node

# Stage 1: Build validation
FROM python:3.12-slim AS builder
WORKDIR /build

# Install build dependencies
RUN --mount=type=cache,target=/root/.cache/pip pip install pyyaml

# Copy source code
COPY src/ ./src/
COPY adapters/ ./adapters/
COPY scripts/dev/build_agent.py ./scripts/build_agent.py

# Validate agent build (new architecture mode)
ARG AGENT_ROLE=lead
ARG GIT_COMMIT
RUN python scripts/build_agent.py ${AGENT_ROLE}


# Stage 2: Runtime image
FROM python:3.12-slim
WORKDIR /app
ENV SQUADOPS_BASE_PATH=/app

# Build arguments
ARG AGENT_ROLE=lead
ARG BUILD_HASH=unknown
ARG GIT_COMMIT=unknown

# Labels for traceability
LABEL squadops.build_hash="${BUILD_HASH}"
LABEL squadops.git_commit="${GIT_COMMIT}"
LABEL squadops.role="${AGENT_ROLE}"

# Set runtime environment
ENV SQUADOPS_AGENT_ROLE=${AGENT_ROLE}

# Install system dependencies
RUN apt-get update && apt-get install -y \
    curl \
    gcc \
    python3-dev \
    && rm -rf /var/lib/apt/lists/*

# Copy dependency files FIRST (for better layer caching)
COPY pyproject.toml ./
COPY requirements/ ./requirements/

# Install dependencies (this layer is cached when requirements don't change)
# BuildKit cache mount preserves pip download cache across builds
RUN --mount=type=cache,target=/root/.cache/pip pip install -r requirements/agent.lock

# Copy agent configuration (instances for role-specific config + per-role extras)
COPY agents/instances/ ./agents/instances/

# Install per-role extras (e.g., pytest for QA agent)
RUN --mount=type=cache,target=/root/.cache/pip \
    if [ -f "agents/instances/${AGENT_ROLE}/requirements.txt" ]; then \
      pip install -r "agents/instances/${AGENT_ROLE}/requirements.txt"; \
    fi

# Install per-role system (apt) extras — the system-level analog of the pip
# step above. A role declares its native packages in
# agents/instances/<role>/system-packages.txt (comments and blank lines ignored);
# the role name is NOT hardcoded here, so a new build-capable role (or a renamed
# one) is a data change, not a Dockerfile edit (#306).
RUN sys_pkgs="agents/instances/${AGENT_ROLE}/system-packages.txt"; \
    if [ -f "$sys_pkgs" ]; then \
      pkgs="$(grep -vE '^\s*#|^\s*$' "$sys_pkgs")"; \
      if [ -n "$pkgs" ]; then \
        apt-get update && apt-get install -y --no-install-recommends $pkgs \
        && rm -rf /var/lib/apt/lists/*; \
      fi; \
    fi

# Install per-role pinned tools: a tool taken as one release and checked against a pinned digest
# (#3339). A role declares them in agents/instances/<role>/pinned-tools.txt, one name per line
# (comments and blank lines ignored), and each name has its installer here:
# - `node` (Node.js with npm, npx and corepack) is copied from the official image above (#3631).
#   Debian's package stays on Node 20, which upstream stopped fixing on 2026-04-30.
# - `lune` is scripts/dev/install_lune.py: one version, the sha256 of each platform's archive,
#   and a refusal of any download that differs.
# A name with no installer fails the build, loudly, rather than shipping a skipped check.
COPY scripts/dev/install_lune.py ./scripts/install_lune.py
RUN --mount=type=bind,from=node,source=/usr/local,target=/node \
    pinned="agents/instances/${AGENT_ROLE}/pinned-tools.txt"; \
    if [ -f "$pinned" ]; then \
      for tool in $(grep -vE '^\s*#|^\s*$' "$pinned"); do \
        case "$tool" in \
          lune) python scripts/install_lune.py --dest /usr/local/bin || exit 1 ;; \
          node) mkdir -p /usr/local/lib/node_modules \
            && (cd /node/bin && cp -a node nodejs npm npx corepack /usr/local/bin/) \
            && (cd /node/lib/node_modules && cp -a npm corepack /usr/local/lib/node_modules/) \
            && node --version && npm --version || exit 1 ;; \
          *) echo "no installer for the pinned tool '$tool'" >&2; exit 1 ;; \
        esac; \
      done; \
    fi

# Install per-role npm globals — the Node analog of the apt step above (#939). A role
# declares them in agents/instances/<role>/npm-global-packages.txt (`name@version`, one
# per line; comments and blank lines ignored). npm itself comes with `node`, above, so a
# role that lists an npm global without naming node in pinned-tools.txt fails here, loudly,
# at build time rather than as a silently skipped check at emission time.
RUN npm_pkgs="agents/instances/${AGENT_ROLE}/npm-global-packages.txt"; \
    if [ -f "$npm_pkgs" ]; then \
      pkgs="$(grep -vE '^\s*#|^\s*$' "$npm_pkgs")"; \
      if [ -n "$pkgs" ]; then \
        npm install -g --no-audit --no-fund $pkgs; \
      fi; \
    fi

# Cache-bust: when SOURCE_HASH changes, Docker invalidates this layer and below
ARG SOURCE_HASH=unknown
# #1720: the commit the image was built from (#80's source hash, `-dirty` from a modified
# tree). The label is readable with `docker inspect` without starting the container; the
# variable is what the running agent reports on its heartbeat. Before this, only the
# runtime-api image carried it, and no agent could say which commit it ran.
LABEL org.opencontainers.image.revision="${SOURCE_HASH}"
ENV SQUADOPS_GIT_SHA=${SOURCE_HASH}

# Copy source code (changes frequently, but doesn't invalidate deps layer)
COPY src/ ./src/
COPY adapters/ ./adapters/

# Install package in editable mode (fast - just creates .egg-info)
RUN --mount=type=cache,target=/root/.cache/pip pip install -e .

# #353: stamp the prompt pack as it ships: the fragment hashes the prompt repository
# verifies against at runtime. After the last COPY of src/, so it describes this image.
RUN python -m squadops.prompts.fragment_stamp

# Create required directories
RUN mkdir -p /app/logs

# Expose health check port
EXPOSE 8000

# Health check
# #1691: the running agent's own mark (squadops.agents.readiness), not a module import — an
# import passed while every agent restart-looped on the #352 startup guard.
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD python -m squadops.agents.readiness || exit 1

# Run the agent entry point
CMD ["python", "-m", "squadops.agents.entrypoint"]
