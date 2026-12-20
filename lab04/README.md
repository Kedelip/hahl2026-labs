# Lab 04 - Kafka, Consumer Lag and Rebalancing

This project demonstrates message production, consumption, consumer scaling and partition rebalancing using Apache Kafka.

## Features

- Apache Kafka in KRaft mode
- Kafka UI
- Python producer and consumer
- Prometheus and Grafana monitoring
- Consumer lag monitoring
- Consumer scaling and failure recovery

## Running the application

Copy .env.example to .env and configure the Grafana password.

```bash
docker compose up -d --build
```

## Services

| Service | URL |
|---------|-----|
| Kafka UI | http://localhost:8080 |
| Grafana | http://localhost:3000 |
| Prometheus | http://localhost:9090 |
| Kafka | localhost:29092 |

## Configuration

| Parameter | Default |
|-----------|---------|
| Topic | lab04-events |
| Partitions | 3 |
| Producer rate | 30 messages/sec |
| Consumer delay | 100 ms |
| Consumer group | lab04-consumers |

## Scaling

Run one producer without consumers.

```bash
docker compose up -d --scale producer=1 --scale consumer=0
```

Run one producer with three consumers.

```bash
docker compose up -d --scale producer=1 --scale consumer=3
```

Run two producers with six consumers.

```bash
docker compose up -d --scale producer=2 --scale consumer=6
```

## Rebalancing

Simulate a consumer failure.

```bash
docker kill lab04-consumer-1
```

Restore the consumer.

```bash
docker start lab04-consumer-1
```

## Stopping the application

```bash
docker compose stop
```
