# Lab 02 - Monitoring and Load Testing

This project extends the FastAPI and PostgreSQL service from Lab 01 with monitoring and load testing.

## Features

- Custom HTTP metrics using prometheus_client
- Prometheus metrics collection
- Grafana monitoring dashboards
- Request rate, latency and resource usage monitoring
- Load testing with k6

## Running the application

Copy .env.example to .env and configure the passwords.

```bash
docker compose up -d --build
```

## Services

| Service | URL |
|---------|-----|
| FastAPI | http://localhost:8000/api/v1/hello |
| Metrics | http://localhost:8000/metrics |
| Prometheus | http://localhost:9090 |
| Grafana | http://localhost:3000 |

## Load testing

Smoke test - 1 virtual user for 30 seconds.

```bash
k6 run k6/smoke.js
```

Load test - up to 50 virtual users for 3 minutes and 30 seconds.

```bash
k6 run k6/load.js
```

## Stopping the application

```bash
docker compose down
```
