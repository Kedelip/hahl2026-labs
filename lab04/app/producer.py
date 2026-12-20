"""Producer: sends messages to Kafka at a fixed rate (`python -m app.producer`).

Environment:
  PRODUCER_RATE   messages per second (default 30)
  MESSAGE_SIZE    size of the random payload in bytes (default 100)
"""

import json
import os
import time

from confluent_kafka import KafkaError, Message, Producer
from prometheus_client import Counter, Gauge, Histogram, start_http_server

from app.common import (
    BOOTSTRAP_SERVERS,
    INSTANCE,
    METADATA_REFRESH_MS,
    METRICS_PORT,
    TOPIC,
    install_signal_handlers,
    setup_logging,
    stop_event,
)

log = setup_logging("producer")

RATE = float(os.getenv("PRODUCER_RATE", "30"))
MESSAGE_SIZE = int(os.getenv("MESSAGE_SIZE", "100"))

DELIVERED = Counter(
    "producer_messages_delivered_total",
    "Messages acknowledged by the broker",
    ["topic", "partition"],
)
ERRORS = Counter("producer_delivery_errors_total", "Messages that failed to be delivered", ["topic"])
TARGET_RATE = Gauge("producer_target_rate", "Configured production rate, messages per second")
DELIVERY_LATENCY = Histogram(
    "producer_delivery_latency_seconds",
    "Time from produce() to broker acknowledgement",
    buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)


def on_delivery(err: KafkaError | None, msg: Message) -> None:
    if err is not None:
        ERRORS.labels(topic=TOPIC).inc()
        log.warning("Delivery failed: %s", err)
        return
    DELIVERED.labels(topic=msg.topic(), partition=str(msg.partition())).inc()
    latency = msg.latency()
    if latency is not None:
        DELIVERY_LATENCY.observe(latency)


def main() -> None:
    install_signal_handlers(log)
    start_http_server(METRICS_PORT)
    TARGET_RATE.set(RATE)

    producer = Producer(
        {
            "bootstrap.servers": BOOTSTRAP_SERVERS,
            "client.id": INSTANCE,
            "acks": "all",
            "enable.idempotence": True,
            "linger.ms": 5,
            "topic.metadata.refresh.interval.ms": METADATA_REFRESH_MS,
        }
    )
    log.info("Producer %s started: topic=%s rate=%s msg/s bootstrap=%s", INSTANCE, TOPIC, RATE, BOOTSTRAP_SERVERS)

    payload = "x" * MESSAGE_SIZE
    interval = 1.0 / RATE
    next_at = time.monotonic()
    seq = 0
    last_report = time.monotonic()

    while not stop_event.is_set():
        now = time.monotonic()
        if now < next_at:
            # Serve delivery callbacks while waiting for the next slot.
            producer.poll(min(next_at - now, 0.1))
            continue
        if now - next_at > 1.0:
            # Do not burst after a long stall (for example, the broker was down).
            next_at = now

        seq += 1
        value = json.dumps({"producer": INSTANCE, "seq": seq, "created_at": time.time(), "payload": payload})
        try:
            # The key is hashed to choose a partition, so messages spread evenly over all partitions.
            producer.produce(TOPIC, key=f"{INSTANCE}-{seq}", value=value, on_delivery=on_delivery)
        except BufferError:
            # Local queue is full (broker unavailable or too slow): wait and retry this slot.
            ERRORS.labels(topic=TOPIC).inc()
            producer.poll(0.5)
            continue
        next_at += interval

        if now - last_report >= 10:
            log.info("Produced %d messages so far", seq)
            last_report = now

    log.info("Flushing outstanding messages...")
    remaining = producer.flush(5)
    log.info("Producer stopped, %d messages produced, %d not delivered", seq, remaining)


if __name__ == "__main__":
    main()
