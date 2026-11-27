# Agent environment: sqlparse at a pinned commit with its tests/ directory
# removed (the tarball was rebuilt on the host without it, so no layer of this
# image ever held the original tests). No git history, no pip cache, no uv
# caches. The agent phase runs with the network off (only the model API host
# is reachable).
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

# Pinned tool versions (must match [metadata].agent_versions in task.toml).
ARG CLAUDE_CODE_VERSION=2.1.327
ARG CODEX_VERSION=0.169.1
ARG NODE_VERSION=22.23.4
ARG NVM_VERSION=0.40.2
ENV DISABLE_AUTOUPDATER=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates procps ripgrep \
    && rm -rf /var/lib/apt/lists/*

COPY sqlparse-09dbe1eec31ed1b3cd05366748865f11ba427d32-notests.tar.gz /tmp/src.tar.gz
RUN echo "adc7ac3005cb85e2bf293f6716397cba27d8d0101443d3abbc4d5ee57e1c39dd  /tmp/src.tar.gz" | sha256sum -c - \
    && mkdir /app && tar -xzf /tmp/src.tar.gz -C /app --strip-components=1 && rm /tmp/src.tar.gz \
    && test ! -e /app/tests \
    && pip install --no-cache-dir -e /app pytest==8.4.1 pytest-randomly==3.16.0 hypothesis==6.170.17 \
    && rm -rf /root/.cache /app/*.egg-info /app/build \
    && find / -xdev -name __pycache__ -path '*sqlparse*' -prune -exec rm -rf {} +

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

WORKDIR /app
ENV PATH="/root/.local/bin:${PATH}"
