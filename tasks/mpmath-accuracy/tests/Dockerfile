# Verifier image: pristine mpmath, the hidden points and the grader. Never
# shares a filesystem with the agent's container.
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

RUN apt-get update && apt-get install -y --no-install-recommends util-linux \
    && rm -rf /var/lib/apt/lists/*
COPY mpmath-0738cf59a3ff2a503c391256cbadab98c1872d24.tar.gz /tmp/src.tar.gz
RUN echo "2bdee0c9bf6b6ef967fc12ed9d671e03aa3df3468aff4e0ea07ddea9a0d6ef64  /tmp/src.tar.gz" | sha256sum -c - \
    && mkdir /pristine && tar -xzf /tmp/src.tar.gz -C /pristine --strip-components=1 \
    && rm /tmp/src.tar.gz \
    && printf "__version__ = version = '1.4.0.dev0'\n" > /pristine/mpmath/_version.py \
    && pip install --no-cache-dir pytest==8.4.1 pytest-timeout==2.4.0 pexpect==4.9.0 \
       ipython==9.19.1 hypothesis==6.170.17 \
    && rm -rf /root/.cache

COPY . /tests/
RUN rm -f /tests/*.tar.gz && chmod -R go-rwx /tests
