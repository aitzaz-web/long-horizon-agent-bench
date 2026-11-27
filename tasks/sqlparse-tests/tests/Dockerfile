# Verifier image: a pristine copy of sqlparse, the equivalent rewrite, the
# hidden mutants and the grader. Never shares a filesystem with the agent.
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

RUN apt-get update && apt-get install -y --no-install-recommends util-linux \
    && rm -rf /var/lib/apt/lists/*
COPY sqlparse-09dbe1eec31ed1b3cd05366748865f11ba427d32-notests.tar.gz /tmp/src.tar.gz
RUN echo "adc7ac3005cb85e2bf293f6716397cba27d8d0101443d3abbc4d5ee57e1c39dd  /tmp/src.tar.gz" | sha256sum -c - \
    && mkdir -p /grader/pristine /tmp/x && tar -xzf /tmp/src.tar.gz -C /tmp/x --strip-components=1 \
    && mv /tmp/x/sqlparse /grader/pristine/sqlparse && rm -rf /tmp/x /tmp/src.tar.gz \
    && pip install --no-cache-dir pytest==8.4.1 pytest-randomly==3.16.0 hypothesis==6.170.17 \
    && rm -rf /root/.cache

COPY grader/ /grader/
COPY . /tests/
RUN rm -rf /tests/*.tar.gz /tests/grader && chmod -R go-rwx /grader /tests
