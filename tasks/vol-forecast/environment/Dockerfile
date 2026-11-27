# Agent environment for vol-forecast: arch at a pinned commit installed (not
# editable) with its bundled datasets deleted, the visible part of each series
# in /app/data, and a starting forecaster (the GARCH(1,1) baseline). The
# hidden part of the series exists only in the verifier image.
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

ARG CLAUDE_CODE_VERSION=2.1.327
ARG CODEX_VERSION=0.169.1
ARG NODE_VERSION=22.23.4
ARG NVM_VERSION=0.40.2

ENV SETUPTOOLS_SCM_PRETEND_VERSION=9.0.1.dev0 \
    DISABLE_AUTOUPDATER=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential curl ca-certificates procps ripgrep \
    && rm -rf /var/lib/apt/lists/*

# arch at commit d3e858fc1c99932bb6936cbaf0d1b45b136266e5, built and installed,
# then every file of arch.data (the source of the series) removed from the
# installed package; the source tree, the pip cache and the build directory
# are deleted in the same layer.
COPY arch-d3e858fc1c99932bb6936cbaf0d1b45b136266e5.tar.gz /tmp/src.tar.gz
COPY requirements.lock.txt /tmp/requirements.lock.txt
RUN echo "d76edd5fda36abc1abab7d23e4b2e54fb19257d0bb6abe5882368c033692f11e  /tmp/src.tar.gz" | sha256sum -c - \
    && mkdir /tmp/arch && tar -xzf /tmp/src.tar.gz -C /tmp/arch --strip-components=1 \
    && rm -rf /tmp/arch/arch/data/*/*.csv.gz \
    && pip install --no-cache-dir pip==25.3 \
    && pip install --no-cache-dir -r /tmp/requirements.lock.txt \
    && pip install --no-cache-dir --no-build-isolation --no-deps /tmp/arch \
    && SITE=$(python -c "import arch, os; print(os.path.dirname(arch.__file__))") \
    && rm -rf "$SITE"/data/*/*.csv.gz \
    && ! find / -xdev -name "*.csv.gz" -path "*arch*" | grep -q . \
    && rm -rf /tmp/arch /tmp/src.tar.gz /tmp/requirements.lock.txt /root/.cache \
    && cd / && python -c "from arch import arch_model; import statsmodels, scipy, pandas"

COPY app/ /app/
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
