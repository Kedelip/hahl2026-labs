# Lab 03 - Vertical and Horizontal Scaling

This project extends the FastAPI service from Lab 02 with Nginx load balancing, resource limitations and scaling experiments.

## Features

- Vertical scaling with CPU and memory limits
- Horizontal scaling with multiple application instances
- Nginx round-robin load balancing
- Prometheus and Grafana monitoring
- Load testing and fault tolerance experiments using k6

## Running the application

Copy .env.example to .env and configure the passwords.

```bash
docker compose up -d --build
```

## Services

| Service | URL |
|---------|-----|
| Application | http://localhost:8080/api/v1/hello |
| Prometheus | http://localhost:9090 |
| Grafana | http://localhost:3000 |

## Horizontal scaling

```bash
docker compose up -d --scale app=8
```

## Load testing

High-load test at 1600 RPS.

```bash
docker compose --profile k6 run --rm k6 run -e PRE_VUS=1000 /scripts/high_load.js
```

Ten-minute load test for failure and recovery experiments.

```bash
docker compose --profile k6 run --rm k6 run -e PRE_VUS=1000 /scripts/long_10m.js
```

## Stopping the application

```bash
docker compose down
```
