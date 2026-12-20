"""Shared helpers: settings from environment, logging, graceful shutdown flag."""

import logging
import os
import signal
import socket
import threading

BOOTSTRAP_SERVERS = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:29092")
TOPIC = os.getenv("KAFKA_TOPIC", "lab04-events")
METRICS_PORT = int(os.getenv("METRICS_PORT", "8000"))
# Container hostname: unique per replica, used as Kafka client.id.
INSTANCE = os.getenv("HOSTNAME") or socket.gethostname()

# How often clients refresh topic metadata. Kept short so that partitions added
# to the topic are noticed within seconds instead of the default 5 minutes.
METADATA_REFRESH_MS = int(os.getenv("KAFKA_METADATA_REFRESH_MS", "10000"))

stop_event = threading.Event()


def setup_logging(name: str) -> logging.Logger:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    return logging.getLogger(name)


def install_signal_handlers(log: logging.Logger) -> None:
    """SIGTERM (docker stop) and SIGINT (Ctrl+C) request a graceful shutdown."""

    def handler(signum: int, _frame) -> None:
        log.info("Received %s, shutting down gracefully", signal.Signals(signum).name)
        stop_event.set()

    signal.signal(signal.SIGTERM, handler)
    signal.signal(signal.SIGINT, handler)
