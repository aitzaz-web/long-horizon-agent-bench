# Agent environment: sqlparse at a pinned commit, no git history, no hidden tests.
# Everything the agent needs is installed at build time; the agent phase runs
# with the network off (only the model API host is reachable).
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

# Pinned tool versions. CLAUDE_CODE_VERSION / CODEX_VERSION must match
# [metadata].agent_versions in task.toml (harness/run.py passes them to Harbor,
# which then skips its own install because the image already has them).
ARG UV_VERSION=0.13.7
ARG CLAUDE_CODE_VERSION=2.1.327
ARG CODEX_VERSION=0.169.1
ARG NODE_VERSION=22.23.4
ARG NVM_VERSION=0.40.2

# uv: shared, user-independent locations; offline and frozen at run time.
ENV UV_CACHE_DIR=/opt/uv/cache \
    UV_PYTHON_INSTALL_DIR=/opt/uv/python \
    UV_LINK_MODE=copy \
    DISABLE_AUTOUPDATER=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends make curl ca-certificates procps ripgrep \
    && rm -rf /var/lib/apt/lists/*

# Source tarball of commit 09dbe1eec31ed1b3cd05366748865f11ba427d32, vendored so builds never depend on GitHub.
# It is GitHub's archive of that commit and contains no .git directory.
COPY sqlparse-09dbe1eec31ed1b3cd05366748865f11ba427d32.tar.gz /tmp/src.tar.gz
RUN echo "79939c629412a69f7328d09486b5cf7c7180fb91a22367dc9f7ba09c0c25b02d  /tmp/src.tar.gz" | sha256sum -c - \
    && mkdir /app && tar -xzf /tmp/src.tar.gz -C /app --strip-components=1 && rm /tmp/src.tar.gz \
    && pip install --no-cache-dir -e /app pytest==8.4.1 uv==${UV_VERSION} \
    && rm -rf /root/.cache

# The repo's AGENTS.md says to use `uv run --group dev --python 3.1x pytest`
# and `make test` (Python 3.10-3.14). Install those interpreters and sync the
# locked dev environment for each so the uv cache can rebuild any of them
# offline; leave /app/.venv on the image's Python 3.12.
WORKDIR /app
RUN uv python install 3.10 3.11 3.13 3.14 \
    && for v in 3.10 3.11 3.13 3.14 3.12; do uv sync --frozen --python $v || exit 1; done \
    && rm -rf /app/sqlparse/__pycache__ /app/tests/__pycache__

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
# codex then warns "failed to clean up stale arg0 temp dirs: Cross-device link"
# on stderr, which Harbor's version check reads as the version and reinstalls.)

ENV UV_OFFLINE=1 \
    UV_FROZEN=1 \
    PATH="/root/.local/bin:${PATH}"
