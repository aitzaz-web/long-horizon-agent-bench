# Verifier environment: a pristine copy of the same commit (plus the toml-test
# submodule) and the hidden tests. The agent's /app is uploaded here as an
# artifact; only its tomlkit/ package is graded (see grade.py).
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

COPY tomlkit-7bf7284dbd622557d9909f8fee017a4cb169a139.tar.gz /tmp/src.tar.gz
COPY toml-test-08ed8697864548b3cdb4b8decbf496bef47e1c82.tar.gz /tmp/toml-test.tar.gz
RUN echo "18a0cc22c2aa8fa68f1f96f07837bb2fae5a39ee73afa894e2fa1d28f29af49b  /tmp/src.tar.gz" | sha256sum -c - \
    && echo "2293a0b80a673c6dcc5c74eceb930d99f8396d2adf42afd61f26dd4fae6e144d  /tmp/toml-test.tar.gz" | sha256sum -c - \
    && mkdir /pristine && tar -xzf /tmp/src.tar.gz -C /pristine --strip-components=1 \
    && tar -xzf /tmp/toml-test.tar.gz -C /pristine/tests/toml-test --strip-components=1 \
    && rm /tmp/src.tar.gz /tmp/toml-test.tar.gz \
    && pip install --no-cache-dir pytest==7.4.4 && rm -rf /root/.cache

COPY . /tests/
RUN rm -f /tests/*.tar.gz
