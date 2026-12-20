"""Consumer: reads messages from Kafka and imitates work with a delay (`python -m app.consumer`).

Environment:
  KAFKA_GROUP_ID        consumer group (default lab04-consumers)
  CONSUMER_DELAY_MS     processing time of one message in milliseconds (default 100)
  KAFKA_SESSION_TIMEOUT_MS  how long the broker waits for heartbeats before it declares
                            a consumer dead and starts a rebalance (default 10000)
  KAFKA_ASSIGNMENT_STRATEGY range | roundrobin | cooperative-sticky (default range)
"""

import os
import time

from confluent_kafka import Consumer, KafkaError, TopicPartition
from prometheus_client import Counter, Gauge, start_http_server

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

log = setup_logging("consumer")

GROUP_ID = os.getenv("KAFKA_GROUP_ID", "lab04-consumers")
DELAY_SECONDS = float(os.getenv("CONSUMER_DELAY_MS", "100")) / 1000.0
SESSION_TIMEOUT_MS = int(os.getenv("KAFKA_SESSION_TIMEOUT_MS", "10000"))
ASSIGNMENT_STRATEGY = os.getenv("KAFKA_ASSIGNMENT_STRATEGY", "range")

PROCESSED = Counter(
    "consumer_messages_processed_total",
    "Messages processed by this consumer",
    ["topic", "partition"],
)
ERRORS = Counter("consumer_errors_total", "Errors returned by the Kafka client")
ASSIGNED = Gauge("consumer_assigned_partitions", "Number of partitions currently assigned to this consumer")
PARTITION_ASSIGNED = Gauge(
    "consumer_partition_assigned",
    "1 when the partition is assigned to this consumer, 0 otherwise",
    ["topic", "partition"],
)
REBALANCES = Counter("consumer_rebalances_total", "Rebalance callbacks received", ["type"])
MESSAGE_AGE = Gauge(
    "consumer_last_message_age_seconds",
    "Age of the last processed message: time between produce and the end of processing",
)
PROCESSING_DELAY = Gauge("consumer_processing_delay_seconds", "Configured processing time of one message")

_assigned: set[tuple[str, int]] = set()


def _publish_assignment() -> None:
    ASSIGNED.set(len(_assigned))


def on_assign(_consumer: Consumer, partitions: list[TopicPartition]) -> None:
    REBALANCES.labels(type="assign").inc()
    for tp in partitions:
        _assigned.add((tp.topic, tp.partition))
        PARTITION_ASSIGNED.labels(topic=tp.topic, partition=str(tp.partition)).set(1)
    _publish_assignment()
    log.info(
        "Rebalance: assigned %s, now holding %d partition(s) %s",
        sorted(tp.partition for tp in partitions),
        len(_assigned),
        sorted(p for _, p in _assigned),
    )
    if not _assigned:
        log.info("No partitions assigned: this consumer is idle (more consumers than partitions)")


def _drop(partitions: list[TopicPartition], kind: str) -> None:
    REBALANCES.labels(type=kind).inc()
    for tp in partitions:
        _assigned.discard((tp.topic, tp.partition))
        PARTITION_ASSIGNED.labels(topic=tp.topic, partition=str(tp.partition)).set(0)
    _publish_assignment()
    log.info("Rebalance: %s %s", kind, sorted(tp.partition for tp in partitions))


def on_revoke(_consumer: Consumer, partitions: list[TopicPartition]) -> None:
    _drop(partitions, "revoke")


def on_lost(_consumer: Consumer, partitions: list[TopicPartition]) -> None:
    _drop(partitions, "lost")


def main() -> None:
    install_signal_handlers(log)
    start_http_server(METRICS_PORT)
    PROCESSING_DELAY.set(DELAY_SECONDS)
    ASSIGNED.set(0)

    consumer = Consumer(
        {
            "bootstrap.servers": BOOTSTRAP_SERVERS,
            "group.id": GROUP_ID,
            "client.id": INSTANCE,
            # A new group starts from the beginning of the topic.
            "auto.offset.reset": "earliest",
            # Offsets of processed messages are committed in the background every second.
            "enable.auto.commit": True,
            "auto.commit.interval.ms": 1000,
            "session.timeout.ms": SESSION_TIMEOUT_MS,
            "heartbeat.interval.ms": max(1000, SESSION_TIMEOUT_MS // 3),
            "max.poll.interval.ms": 300000,
            "partition.assignment.strategy": ASSIGNMENT_STRATEGY,
            "topic.metadata.refresh.interval.ms": METADATA_REFRESH_MS,
        }
    )
    consumer.subscribe([TOPIC], on_assign=on_assign, on_revoke=on_revoke, on_lost=on_lost)
    log.info(
        "Consumer %s started: topic=%s group=%s delay=%.0f ms (about %.1f msg/s) bootstrap=%s",
        INSTANCE, TOPIC, GROUP_ID, DELAY_SECONDS * 1000, 1 / DELAY_SECONDS if DELAY_SECONDS else float("inf"),
        BOOTSTRAP_SERVERS,
    )

    processed = 0
    last_report = time.monotonic()
    try:
        while not stop_event.is_set():
            msg = consumer.poll(1.0)
            if msg is None:
                continue
            error = msg.error()
            if error is not None:
                if error.code() != KafkaError._PARTITION_EOF:
                    ERRORS.inc()
                    log.warning("Consumer error: %s", error)
                continue

            time.sleep(DELAY_SECONDS)  # imitate work

            processed += 1
            PROCESSED.labels(topic=msg.topic(), partition=str(msg.partition())).inc()
            _, timestamp_ms = msg.timestamp()
            if timestamp_ms and timestamp_ms > 0:
                MESSAGE_AGE.set(max(0.0, time.time() - timestamp_ms / 1000.0))

            now = time.monotonic()
            if now - last_report >= 10:
                log.info("Processed %d messages, partitions %s", processed, sorted(p for _, p in _assigned))
                last_report = now
    finally:
        # Commits final offsets and leaves the group, which triggers an immediate rebalance.
        # After `docker kill` this never runs: the broker notices only after session.timeout.ms.
        consumer.close()
        log.info("Consumer stopped, %d messages processed", processed)


if __name__ == "__main__":
    main()
