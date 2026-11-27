# Verifier environment: a pristine copy of the same commit plus the hidden tests.
# The agent's /app is uploaded here as an artifact; only its sqlparse/ package
# is graded (see grade.py).
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

COPY sqlparse-09dbe1eec31ed1b3cd05366748865f11ba427d32.tar.gz /tmp/src.tar.gz
RUN echo "79939c629412a69f7328d09486b5cf7c7180fb91a22367dc9f7ba09c0c25b02d  /tmp/src.tar.gz" | sha256sum -c - \
    && mkdir /pristine && tar -xzf /tmp/src.tar.gz -C /pristine --strip-components=1 && rm /tmp/src.tar.gz \
    && pip install --no-cache-dir pytest==8.4.1 && rm -rf /root/.cache

COPY . /tests/
RUN rm -f /tests/sqlparse-*.tar.gz
