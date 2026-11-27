# Agent environment: arch at a pinned commit plus the starting (correct, pure-Python)
# MS-GARCH implementation, no git history, no hidden tests. numba is not installed.
# Everything the agent needs is installed at build time; the agent phase runs
# with the network off (only the model API host is reachable).
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

# Pinned tool versions. CLAUDE_CODE_VERSION / CODEX_VERSION must match
# [metadata].agent_versions in task.toml.
ARG CLAUDE_CODE_VERSION=2.1.327
ARG CODEX_VERSION=0.169.1
ARG NODE_VERSION=22.23.4
ARG NVM_VERSION=0.40.2

# The source archive has no .git, so setuptools-scm (used by meson.build) is
# given the version. It must stay set: the editable install re-runs the build
# (including the Cython extensions) on import whenever a source file changed.
ENV SETUPTOOLS_SCM_PRETEND_VERSION=9.0.1.dev0 \
    DISABLE_AUTOUPDATER=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore

# build-essential: the C compiler the editable install needs to rebuild the
# Cython extensions when an agent edits a .pyx file.
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential curl ca-certificates procps ripgrep \
    && rm -rf /var/lib/apt/lists/*

# arch at commit d3e858fc1c99932bb6936cbaf0d1b45b136266e5 (GitHub archive,
# checksum-verified; no .git).
COPY arch-d3e858fc1c99932bb6936cbaf0d1b45b136266e5.tar.gz /tmp/src.tar.gz
COPY requirements.lock.txt /opt/requirements.lock.txt
RUN echo "d76edd5fda36abc1abab7d23e4b2e54fb19257d0bb6abe5882368c033692f11e  /tmp/src.tar.gz" | sha256sum -c - \
    && mkdir /app && tar -xzf /tmp/src.tar.gz -C /app --strip-components=1 \
    && rm /tmp/src.tar.gz
# Starting implementation: the arch-msgarch reference solution, unchanged.
COPY start/ /app/

# README "Developing": `python -m pip install --group dev` then
# `python -m pip install -e . --no-build-isolation`. The dev group (and arch's
# runtime dependencies) are installed from a lock resolved for this image, then
# arch is installed editable with its build directory outside /app. (The
# `--group dev` step only confirms the README command; the lock already pins
# every package in that group.)
WORKDIR /app
RUN pip install --no-cache-dir pip==25.3 \
    && pip install --no-cache-dir -r /opt/requirements.lock.txt \
    && pip install --no-cache-dir --group dev \
    && pip install --no-cache-dir --no-build-isolation --no-deps \
       -Cbuild-dir=/opt/arch-build -e /app \
    && python -c "import arch.univariate.recursions as r; assert r.__file__.startswith('/opt/arch-build')" \
    && python -c "from arch.univariate import MSGARCH" \
    && ! python -c "import numba" 2>/dev/null \
    && find /app -name __pycache__ -prune -exec rm -rf {} + \
    && rm -rf /root/.cache /opt/requirements.lock.txt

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
# (Removing /root/.codex keeps Harbor's version check reading the real version.)

# Offline at run time: pip resolves only against what is installed, so the
# README commands above succeed without a network.
ENV PIP_NO_INDEX=1 \
    PATH="/root/.local/bin:${PATH}"
