# Canonical sandbox environment image: fullstack_fastapi_react (SIP-0102 §4.2)
#
# RENDERED FROM the environment contract in
# src/squadops/sandbox/environment.py — the contract is the source of truth;
# this Dockerfile is one adapter representation, checked in and deterministic,
# never LLM-authored. Keep the toolchain versions in lockstep with the
# contract's required_tools.
#
# The image carries TOOLCHAINS ONLY (python 3.12, node 24, npm). Per-cycle
# dependencies install into the bind-mounted workspace (.sandbox-venv,
# node_modules) so they persist across disposable one-shot containers and are
# never baked as undeclared image state (§4.7).
#
# Build:  ./scripts/dev/build_sandbox_env_image.sh
# Publish pipeline: open decision 4 in the SIP-0102 plan (resolve at 102.2 review).

# #3631: the Node the agent images, the evaluator and the console take, by release and digest
# (tests/unit/architecture/test_one_node.py keeps them equal). It was whatever NodeSource's 20.x
# repository held on the day of the build.
FROM node:24.24.0-bookworm-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8 AS node

FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN --mount=type=bind,from=node,source=/usr/local,target=/node \
    mkdir -p /usr/local/lib/node_modules \
    && (cd /node/bin && cp -a node nodejs npm npx corepack /usr/local/bin/) \
    && (cd /node/lib/node_modules && cp -a npm corepack /usr/local/lib/node_modules/) \
    && node --version && npm --version

WORKDIR /workspace
