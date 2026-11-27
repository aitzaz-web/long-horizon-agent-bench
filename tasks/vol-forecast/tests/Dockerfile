# Verifier for vol-forecast: the same Python packages and arch build as the
# agent image, the hidden part of each series and the stored baseline
# forecasts. /tests is readable only by root; the forecaster runs as nobody.
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

ENV SETUPTOOLS_SCM_PRETEND_VERSION=9.0.1.dev0 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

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
    && rm -rf /tmp/arch /tmp/src.tar.gz /tmp/requirements.lock.txt /root/.cache

COPY . /tests/
RUN mkdir -p /opt/lhb && cp /tests/runner.py /opt/lhb/runner.py && chmod 755 /opt/lhb \
    && chmod 644 /opt/lhb/runner.py \
    && rm -f /tests/*.tar.gz /tests/requirements.lock.txt \
    && chown -R root:root /tests && chmod -R go-rwx /tests
