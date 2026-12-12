# Mizan: the full dashboard (login, runs, background jobs) in one container.
# Build:  docker build -t mizan .
# Run:    docker run --rm -p 10000:10000 -e MIZAN_PASSWORD='choose-a-long-password' mizan
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Install the package. The built dashboard (src/mizan/web) is committed, so no Node is needed here.
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install .

# The demo project and the recorded runs it starts with.
COPY examples ./examples
COPY demo ./demo

# Run as an unprivileged user. Runs execute the target's Python code, so keep it away from root.
RUN useradd --create-home --uid 10001 mizan \
    && mkdir -p /data \
    && chown -R mizan:mizan /app/examples /data
USER mizan

ENV MIZAN_CONFIG=/app/examples/event_concierge/mizan.yaml \
    MIZAN_SEED_DIR=/app/demo/runs \
    MIZAN_STORE=/data/mizan.db \
    FORWARDED_ALLOW_IPS=* \
    PORT=10000

EXPOSE 10000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os,sys,urllib.request as u; sys.exit(0 if u.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/api/health', timeout=4).status == 200 else 1)"

# `mizan serve` refuses to listen on 0.0.0.0 unless MIZAN_PASSWORD (or MIZAN_READ_ONLY) is set.
CMD ["mizan", "serve", "--host", "0.0.0.0"]
