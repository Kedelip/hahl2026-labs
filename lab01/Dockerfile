# ---------- Stage 1: build dependencies into a virtualenv ----------
FROM python:3.12-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Dependencies change rarely: this layer stays cached when only code changes.
COPY requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt

# ---------- Stage 2: minimal runtime image ----------
FROM python:3.12-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH" \
    APP_PORT=8000

# Unprivileged user instead of root.
RUN groupadd --gid 10001 user \
    && useradd --uid 10001 --gid user --no-create-home --shell /usr/sbin/nologin user

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
# Application code is the last (most frequently changed) layer.
COPY --chown=user:user app ./app

USER user

EXPOSE 8000

# `docker stop` sends SIGTERM; the app handles it and shuts down gracefully.
STOPSIGNAL SIGTERM

# /health returns 503 when PostgreSQL is unreachable -> container is "unhealthy".
HEALTHCHECK --interval=5s --timeout=3s --start-period=5s --retries=3 \
    CMD ["python", "-m", "app.healthcheck"]

# Exec form: python is PID 1 and receives signals directly.
CMD ["python", "-m", "app"]
