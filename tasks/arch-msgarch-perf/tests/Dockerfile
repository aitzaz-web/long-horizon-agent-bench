# Verifier environment: the starting repository (arch at the pinned commit plus
# the starting MS-GARCH implementation), the same Python packages as the agent
# environment (from the same lock), two virtual environments and the hidden
# tests. /opt/base-venv has the starting implementation installed (compiled);
# /opt/cand-venv receives the agent's package at grading time.
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

ENV SETUPTOOLS_SCM_PRETEND_VERSION=9.0.1.dev0 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY arch-d3e858fc1c99932bb6936cbaf0d1b45b136266e5.tar.gz /tmp/src.tar.gz
COPY requirements.lock.txt /opt/requirements.lock.txt
COPY start/ /tmp/start/
RUN echo "d76edd5fda36abc1abab7d23e4b2e54fb19257d0bb6abe5882368c033692f11e  /tmp/src.tar.gz" | sha256sum -c - \
    && mkdir /pristine && tar -xzf /tmp/src.tar.gz -C /pristine --strip-components=1 \
    && cp -R /tmp/start/. /pristine/ \
    && rm -rf /tmp/src.tar.gz /tmp/start \
    && pip install --no-cache-dir pip==25.3 \
    && pip install --no-cache-dir -r /opt/requirements.lock.txt \
    && python -m venv --system-site-packages /opt/base-venv \
    && python -m venv --system-site-packages /opt/cand-venv \
    && cp -R /pristine /opt/base-src \
    && /opt/base-venv/bin/pip install --no-cache-dir --no-build-isolation --no-deps \
       --no-index /opt/base-src \
    && rm -rf /opt/base-src /root/.cache \
    && cd / && /opt/base-venv/bin/python -c "import arch.univariate.recursions; from arch.univariate import MSGARCH" \
    && ! python -c "import arch" 2>/dev/null \
    && ! python -c "import numba" 2>/dev/null

COPY . /tests/
RUN rm -rf /tests/*.tar.gz /tests/requirements.lock.txt /tests/start \
    && find /tests -name __pycache__ -prune -exec rm -rf {} +
ENV PIP_NO_INDEX=1
