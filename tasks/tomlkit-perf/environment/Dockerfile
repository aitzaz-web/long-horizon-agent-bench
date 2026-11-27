# Agent environment: tomlkit at a pinned commit (plus its toml-test submodule),
# no git history, no hidden tests. Everything the agent needs is installed at
# build time; the agent phase runs with the network off (only the model API
# host is reachable).
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

# Pinned tool versions. CLAUDE_CODE_VERSION / CODEX_VERSION must match
# [metadata].agent_versions in task.toml.
ARG UV_VERSION=0.13.7
ARG RUFF_VERSION=0.17.4
ARG CLAUDE_CODE_VERSION=2.1.327
ARG CODEX_VERSION=0.169.1
ARG NODE_VERSION=22.23.4
ARG NVM_VERSION=0.40.2

# uv: shared locations; the project venv lives outside /app so the agent's
# repo stays small. Offline and frozen at run time (set at the end).
ENV UV_CACHE_DIR=/opt/uv/cache \
    UV_PYTHON_INSTALL_DIR=/opt/uv/python \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    DISABLE_AUTOUPDATER=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates procps ripgrep \
    && rm -rf /var/lib/apt/lists/*

# tomlkit at commit 7bf7284dbd622557d9909f8fee017a4cb169a139 and the toml-test
# submodule at the commit that tomlkit commit pins (GitHub archives contain no
# .git and no submodules, so both are vendored and checksum-verified).
COPY tomlkit-7bf7284dbd622557d9909f8fee017a4cb169a139.tar.gz /tmp/src.tar.gz
COPY toml-test-08ed8697864548b3cdb4b8decbf496bef47e1c82.tar.gz /tmp/toml-test.tar.gz
RUN echo "18a0cc22c2aa8fa68f1f96f07837bb2fae5a39ee73afa894e2fa1d28f29af49b  /tmp/src.tar.gz" | sha256sum -c - \
    && echo "2293a0b80a673c6dcc5c74eceb930d99f8396d2adf42afd61f26dd4fae6e144d  /tmp/toml-test.tar.gz" | sha256sum -c - \
    && mkdir /app && tar -xzf /tmp/src.tar.gz -C /app --strip-components=1 \
    && tar -xzf /tmp/toml-test.tar.gz -C /app/tests/toml-test --strip-components=1 \
    && rm /tmp/src.tar.gz /tmp/toml-test.tar.gz \
    && pip install --no-cache-dir -e /app pytest==7.4.4 PyYAML==6.0.3 mypy==1.19.1 \
       uv==${UV_VERSION} ruff==${RUFF_VERSION} \
    && rm -rf /root/.cache /app/*.egg-info

# AGENTS.md says `uv sync` then `uv run pytest` and `uv run mypy`: sync the
# locked dev group now so those work offline.
WORKDIR /app
RUN uv sync --frozen \
    && find /app -name __pycache__ -prune -exec rm -rf {} + \
    && rm -rf /app/.pytest_cache /app/.mypy_cache

# Agent CLIs, pinned, installed the same way Harbor installs them.
RUN curl -fsSL https://downloads.claude.ai/claude-code-releases/bootstrap.sh | bash -s -- ${CLAUDE_CODE_VERSION} \
    && echo 'export PATH="$HOME/.local/bin:$PATH"' >> /root/.bashrc \
    && /root/.local/bin/claude --version | grep -q "${CLAUDE_CODE_VERSION}"
RUN curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v${NVM_VERSION}/install.sh | bash \
    && . /root/.nvm/nvm.sh \
    && nvm install ${NODE_VERSION} && nvm alias default ${NODE_VERSION} \
    && npm install -g @openai/codex@${CODEX_VERSION} \
    && ln -sf "$(which node)" /usr/local/bin/node && ln -sf "$(which codex)" /usr/local/bin/codex \
    && codex --version | grep -q "${CODEX_VERSION}" \
    && npm cache clean --force \
    && rm -rf /root/.codex
# (The version check above leaves /root/.codex/tmp in this layer; at run time
# codex then warns on stderr, which Harbor's version check reads as the
# version and reinstalls. Removing it keeps the pinned copy in use.)

# The benchmark documents and their generator (see instruction.md).
COPY workloads/ /workloads/

ENV UV_OFFLINE=1 \
    UV_FROZEN=1 \
    PATH="/root/.local/bin:${PATH}"
