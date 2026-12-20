# One image for both the producer and the consumer; the command is set in docker-compose.yml.

# ---------- Stage 1: build dependencies into a virtualenv ----------
FROM python:3.12-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt

# ---------- Stage 2: minimal runtime image ----------
FROM python:3.12-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH"

RUN groupadd --gid 10001 user \
    && useradd --uid 10001 --gid user --no-create-home --shell /usr/sbin/nologin user

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
COPY --chown=user:user app ./app

USER user

EXPOSE 8000

STOPSIGNAL SIGTERM

# Exec form: python is PID 1 and receives SIGTERM from `docker stop` directly.
CMD ["python", "-m", "app.consumer"]
