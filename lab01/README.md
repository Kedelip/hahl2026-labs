# HAHL2026 - Lab 01: Docker

A small REST service (Python 3.12, FastAPI, PostgreSQL) packaged into Docker in two ways:
a naive single-stage image and an optimized multi-stage image with a non-root user,
a health check and graceful shutdown on SIGTERM.

## Architecture

```
            docker network (lab-net)
 client ──► app (FastAPI, :8000) ──► db (PostgreSQL 16, :5432)
```

- `app` - stateless HTTP service. The health check queries the database, so the container
  is reported as `unhealthy` when PostgreSQL is not reachable and recovers by itself when it is back.
- `db` - PostgreSQL with a named volume. The schema (`notes` table) is created by the service on first use.

## Repository layout

| Path | Purpose |
|------|---------|
| `app/main.py` | FastAPI application and routes |
| `app/db.py` | asyncpg connection pool, queries, health probe |
| `app/__main__.py` | entry point (`python -m app`), SIGTERM handling |
| `app/healthcheck.py` | probe used by Docker `HEALTHCHECK` |
| `Dockerfile.simple` | naive image: full base image, root user, no layer caching |
| `Dockerfile` | multi-stage image: slim base, user `user`, `HEALTHCHECK`, graceful stop |
| `.dockerignore` | files excluded from the build context |
| `docker-compose.yml` | service + PostgreSQL in one network |

## Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/v1/hello` | returns `{"message": "hello"}` |
| GET | `/health` | `200` when the database is reachable, `503` otherwise |
| POST | `/api/v1/notes` | create a note, body `{"text": "..."}` |
| GET | `/api/v1/notes?limit=20` | latest notes |
| GET | `/docs` | Swagger UI |

## Ports

| Service | Container port | Host port |
|---------|----------------|-----------|
| app | 8000 | `APP_PORT` (default 8000) |
| db | 5432 | not published |

## Quick start (Docker Compose)

```bash
cp .env.example .env        # PowerShell: Copy-Item .env.example .env
docker compose up -d --build
docker compose ps           # app and db should be "healthy"
curl http://localhost:8000/api/v1/hello
```

Stop and remove everything (including the database volume):

```bash
docker compose down -v
```

## Building the images manually

```bash
# naive image
docker build -f Dockerfile.simple -t lab01-app:simple .

# multi-stage image
docker build -t lab01-app:multistage .
```

## Running without Compose

```bash
docker network create lab01-net

docker run -d --name lab01-db --network lab01-net \
  -e POSTGRES_USER=app -e POSTGRES_PASSWORD=change-me -e POSTGRES_DB=app \
  postgres:16-alpine

docker run -d --name lab01-app --network lab01-net -p 8000:8000 \
  -e DB_HOST=lab01-db -e DB_USER=app -e DB_PASSWORD=change-me -e DB_NAME=app \
  lab01-app:multistage
```

In PowerShell replace the trailing `\` with a backtick or put each command on one line.

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `APP_PORT` | `8000` | port the service listens on |
| `LOG_LEVEL` | `info` | log level |
| `SHUTDOWN_TIMEOUT` | `5` | seconds to wait for in-flight requests after SIGTERM |
| `DB_HOST` | `localhost` | PostgreSQL host |
| `DB_PORT` | `5432` | PostgreSQL port |
| `DB_USER` / `DB_PASSWORD` / `DB_NAME` | `app` | PostgreSQL credentials and database |
| `DB_TIMEOUT` | `2` | connect / health query timeout, seconds |

## Image comparison

| | `Dockerfile.simple` | `Dockerfile` |
|---|---|---|
| Base image | `python:3.12` | `python:3.12-slim`, two stages |
| User | `root` | `user` (uid 10001) |
| Layer caching | dependencies reinstalled on every code change | dependencies cached in a separate layer |
| Health check | none | `HEALTHCHECK` on `/health` |
| `docker stop` | killed after the grace period (shell is PID 1) | graceful shutdown on SIGTERM |

## Local run without Docker

```bash
python -m venv .venv
source .venv/bin/activate   # PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m app
```
