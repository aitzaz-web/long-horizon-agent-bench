# Verifier: a pristine copy of the same commit and the same locked packages.
# The agent's /app is uploaded here; only src/apscheduler/ is graded.
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_ROOT_USER_ACTION=ignore
COPY apscheduler-a37e6c970419a29588818dd91bd2052776849b2b.tar.gz /tmp/src.tar.gz
COPY requirements.lock.txt /tmp/requirements.lock.txt
RUN echo "8d17d602c31e0f92957fb9b6d5ca1221d79f3f03f03fa7bfa3142c48a7c7b65f  /tmp/src.tar.gz" | sha256sum -c - \
    && mkdir /pristine && tar -xzf /tmp/src.tar.gz -C /pristine --strip-components=1 \
    && pip install --no-cache-dir pip==25.3 \
    && pip install --no-cache-dir -r /tmp/requirements.lock.txt \
    && rm -rf /tmp/src.tar.gz /tmp/requirements.lock.txt /root/.cache \
    && ! python -c "import apscheduler" 2>/dev/null

COPY . /tests/
RUN rm -f /tests/*.tar.gz /tests/requirements.lock.txt \
    && find /tests -name __pycache__ -prune -exec rm -rf {} +
