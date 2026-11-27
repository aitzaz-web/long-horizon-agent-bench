# Agent environment: mpmath at a pinned commit, no git history, no hidden
# points. Everything is installed at build time; the agent phase runs with the
# network off (only the model API host is reachable).
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

# Pinned tool versions (must match [metadata].agent_versions in task.toml).
ARG CLAUDE_CODE_VERSION=2.1.327
ARG CODEX_VERSION=0.169.1
ARG NODE_VERSION=22.23.4
ARG NVM_VERSION=0.40.2
ENV DISABLE_AUTOUPDATER=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates procps ripgrep util-linux \
    && rm -rf /var/lib/apt/lists/*

# GitHub's archive of commit 0738cf59a3ff2a503c391256cbadab98c1872d24 (no .git), vendored and checksummed.
COPY mpmath-0738cf59a3ff2a503c391256cbadab98c1872d24.tar.gz /tmp/src.tar.gz
RUN echo "2bdee0c9bf6b6ef967fc12ed9d671e03aa3df3468aff4e0ea07ddea9a0d6ef64  /tmp/src.tar.gz" | sha256sum -c - \
    && mkdir /app && tar -xzf /tmp/src.tar.gz -C /app --strip-components=1 && rm /tmp/src.tar.gz \
    && SETUPTOOLS_SCM_PRETEND_VERSION=1.4.0.dev0 pip install --no-cache-dir -e /app \
       pytest==8.4.1 pytest-timeout==2.4.0 pexpect==4.9.0 ipython==9.19.1 hypothesis==6.170.17 \
    && rm -rf /root/.cache /app/*.egg-info \
    && find /app -name __pycache__ -prune -exec rm -rf {} +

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

# Published points (with 50-digit oracle values), the fixed timing workload and
# a measuring script.
COPY workloads/ /workloads/
WORKDIR /app
ENV PATH="/root/.local/bin:${PATH}"
