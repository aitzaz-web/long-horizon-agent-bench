# Verifier environment: a pristine copy of the same commit, the same Python
# packages as the agent environment (from the same lock), a compiler for the
# editable install of the graded tree, and the hidden tests. The agent's /app
# is uploaded here as an artifact; only its arch/ package is graded
# (see grade.py).
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

ENV SETUPTOOLS_SCM_PRETEND_VERSION=9.0.1.dev0 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY arch-d3e858fc1c99932bb6936cbaf0d1b45b136266e5.tar.gz /tmp/src.tar.gz
COPY requirements.lock.txt /opt/requirements.lock.txt
RUN echo "d76edd5fda36abc1abab7d23e4b2e54fb19257d0bb6abe5882368c033692f11e  /tmp/src.tar.gz" | sha256sum -c - \
    && mkdir /pristine && tar -xzf /tmp/src.tar.gz -C /pristine --strip-components=1 \
    && rm /tmp/src.tar.gz \
    && pip install --no-cache-dir pip==25.3 \
    && pip install --no-cache-dir -r /opt/requirements.lock.txt \
    && rm -rf /root/.cache

COPY . /tests/
RUN rm -f /tests/*.tar.gz /tests/requirements.lock.txt \
    && find /tests -name __pycache__ -prune -exec rm -rf {} +
ENV PIP_NO_INDEX=1
