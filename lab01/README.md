# Lab 01 - Docker

A simple REST API built with Python, FastAPI and PostgreSQL for the Highload and High-Availability Systems course.

## Features

- Simple and multi-stage Docker builds
- PostgreSQL integration
- Docker health checks
- Graceful shutdown using SIGTERM
- Docker Compose deployment

## Running the application

```bash
docker compose up -d --build
```

## API endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | /api/v1/hello | Returns a greeting |
| GET | /health | Checks database availability |
| GET | /api/v1/notes | Retrieves saved notes |
| POST | /api/v1/notes | Creates a new note |

## Stopping the application

```bash
docker compose down
```
