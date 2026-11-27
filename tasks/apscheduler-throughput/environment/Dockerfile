# Agent environment: APScheduler at a pinned master commit (GitHub archive, no
# .git), installed editable with its test dependencies (locked). No external
# services: tests that need them are marked external_service.
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

ARG CLAUDE_CODE_VERSION=2.1.327
ARG CODEX_VERSION=0.169.1
ARG NODE_VERSION=22.23.4
ARG NVM_VERSION=0.40.2

ENV SETUPTOOLS_SCM_PRETEND_VERSION=4.0.0a7.dev0 \
    DISABLE_AUTOUPDATER=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates procps ripgrep \
    && rm -rf /var/lib/apt/lists/*

COPY apscheduler-a37e6c970419a29588818dd91bd2052776849b2b.tar.gz /tmp/src.tar.gz
COPY requirements.lock.txt /tmp/requirements.lock.txt
RUN echo "8d17d602c31e0f92957fb9b6d5ca1221d79f3f03f03fa7bfa3142c48a7c7b65f  /tmp/src.tar.gz" | sha256sum -c - \
    && mkdir /app && tar -xzf /tmp/src.tar.gz -C /app --strip-components=1 \
    && rm /tmp/src.tar.gz \
    && pip install --no-cache-dir pip==25.3 \
    && pip install --no-cache-dir -r /tmp/requirements.lock.txt \
    && pip install --no-cache-dir --no-deps -e /app \
    && rm -rf /root/.cache /tmp/requirements.lock.txt /app/*.egg-info /app/src/*.egg-info \
    && cd / && python -c "import apscheduler; from apscheduler.datastores.sqlalchemy import SQLAlchemyDataStore"

COPY workloads/ /workloads/
WORKDIR /app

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

ENV PIP_NO_INDEX=1 \
    PATH="/root/.local/bin:${PATH}"
